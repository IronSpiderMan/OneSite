import json
import os
import stat
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from textwrap import dedent

from typer.testing import CliRunner

from onesite import license_cli
from onesite.codegen.render import create_template_environment
from onesite.main import app


def test_offline_license_workflow(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("LICENSE_PRODUCT_ID", raising=False)
    machine_id = tmp_path / "machine-id"
    original_machine_id = "0123456789abcdef0123456789abcdef"
    machine_id.write_text(original_machine_id + "\n")
    monkeypatch.setattr(license_cli, "DEFAULT_MACHINE_ID_FILE", machine_id)
    runner = CliRunner()

    def command(*args, **kwargs):
        result = runner.invoke(app, ["license", *args], **kwargs)
        assert result.exit_code == 0, result.output or repr(result.exception)
        return result

    command("keygen", input="test-password\ntest-password\n")
    private_key = tmp_path / "license-signing-private.pem"
    private_pem = private_key.read_bytes()
    assert private_pem.startswith(b"-----BEGIN ENCRYPTED PRIVATE KEY-----")
    if os.name == "posix":
        assert stat.S_IMODE(private_key.stat().st_mode) == 0o600
    collision = runner.invoke(app, ["license", "keygen"])
    assert collision.exit_code != 0
    assert private_key.read_bytes() == private_pem

    command("request", "--product-id", "org.example.licensed")
    request_text = Path("license-request.json").read_text()
    assert original_machine_id not in request_text
    assert len(json.loads(request_text)["device_code"]) == 64

    expires_at = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    command(
        "issue", "--request", "license-request.json", "--private-key", private_key.name,
        "--key-id", "primary", "--issued-to", "客户甲", "--expires-at", expires_at,
        "--limit", "device.max_count=100", "--limit", "connector.max_count=20",
        "--limit", "data.max_bytes=9007199254740993", "--limit", "export.max_files=0",
        "--feature", "report_export=true", "--feature", "remote.diagnostics=false",
        input="test-password\n",
    )
    license_file = tmp_path / "license.json"
    deployment_product_id = "org.example.deployment"
    deployment_license = tmp_path / "deployment-license.json"
    command(
        "request", "--product-id", deployment_product_id, "--out", "deployment-request.json",
    )
    command(
        "issue", "--request", "deployment-request.json", "--private-key", private_key.name,
        "--key-id", "primary", "--issued-to", "Customer B", "--expires-at", expires_at,
        "--out", str(deployment_license), input="test-password\n",
    )

    Path("site_config.py").write_text(dedent("""\
        from pathlib import Path
        from onesite.config import SiteConfig, LicenseConfig

        config = SiteConfig(license=LicenseConfig(
            product_id="org.example.licensed",
            public_keys={"primary": Path(__file__).with_name("license-signing-public.pem").read_text()},
            limit_labels={
                "export.max_files": {"en": "Export limit", "zh": "导出上限"},
                "connector.max_count": {"en": "", "zh": " "},
            },
            feature_labels={"remote.diagnostics": {"en": "Remote diagnostics", "zh": "远程诊断"}},
        ))
    """))
    model_dir = Path("app/models")
    model_dir.mkdir(parents=True)
    (model_dir / "device.py").write_text(dedent("""\
        from sqlmodel import Field, SQLModel
        from app.core.licensing import require_limit

        class Device(SQLModel, table=True):
            id: int | None = Field(default=None, primary_key=True)

            def on_before_create(self) -> None:
                require_limit("device.max_count")
    """))
    synced = subprocess.run(
        [sys.executable, "-c", "from onesite.main import app; app()", "sync"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=35,
    )
    assert synced.returncode == 0, synced.stdout + synced.stderr

    frontend = tmp_path / "generated/frontend/src"
    routes = (frontend / "Routes.tsx").read_text(encoding="utf-8")
    assert "id: 'builtin.license'," in routes
    assert "path: siteLicensePagePath," in routes
    assert "requiredRoles: ['admin', 'developer']" in routes
    layout = (frontend / "components/Layout.tsx").read_text(encoding="utf-8")
    assert "canReadSiteLicense(userRole, token)" in layout
    assert "path: siteLicensePagePath" in layout
    settings = (frontend / "pages/Settings.tsx").read_text(encoding="utf-8")
    assert "LicenseDetailsCard" not in settings
    license_page = (frontend / "SiteLicense.tsx").read_text(encoding="utf-8")
    assert "siteLicensePagePath = '/system/license'" in license_page
    assert "to={siteLicensePagePath}" in license_page

    for language, limit_label, feature_label in (
        ("en", "Export limit", "Remote diagnostics"),
        ("zh", "导出上限", "远程诊断"),
    ):
        locale = json.loads((frontend / f"locales/{language}.json").read_text(encoding="utf-8"))
        assert locale["license"]["limit_labels"] == {"export.max_files": limit_label}
        assert locale["license"]["feature_labels"] == {"remote.diagnostics": feature_label}

    backend = tmp_path / "generated/backend"
    script = dedent("""\
        from pathlib import Path
        import json
        import os
        from datetime import datetime, timedelta
        from threading import Event
        from time import monotonic, sleep

        from fastapi.testclient import TestClient
        from starlette.websockets import WebSocketDisconnect
        from app import main
        from app.core import license_format, licensing
        from app.core.config import settings
        from app.core.licensing import feature_enabled, require_limit
        from app.core.ws import manager

        assert settings.LICENSE_PRODUCT_ID == "org.example.licensed"
        app = main.app
        business_stopped = Event()
        destroy_resources = main.destroy_resources

        async def observe_teardown(application):
            await destroy_resources(application)
            business_stopped.set()

        main.destroy_resources = observe_teardown

        class FutureDateTime(datetime):
            @classmethod
            def now(cls, tz):
                return datetime.now(tz) + timedelta(days=2)

        license_file = Path(os.environ["LICENSE_FILE"])
        original_license = license_file.read_bytes()
        machine_id = Path(os.environ["LICENSE_MACHINE_ID_FILE"])
        original_machine_id = machine_id.read_text()

        def fails_startup_with(reason):
            try:
                with TestClient(app):
                    raise AssertionError("Invalid license started the app")
            except ValueError as exc:
                assert reason in str(exc), str(exc)
            assert not Path("app.db").exists()

        license_file.unlink()
        fails_startup_with("Cannot read license file")
        license_file.write_bytes(original_license)
        machine_id.write_text("a" * 32)
        fails_startup_with("different machine")
        machine_id.write_text(original_machine_id)

        tampered = json.loads(original_license)
        tampered["payload"]["limits"]["device.max_count"] = 200
        license_file.write_text(json.dumps(tampered))
        fails_startup_with("signature is invalid")
        license_file.write_bytes(original_license)
        license_format.datetime = FutureDateTime
        fails_startup_with("License has expired")
        license_format.datetime = datetime

        with TestClient(app) as client:
            assert client.get("/api/v1/openapi.json").status_code == 200
            status = client.get("/api/v1/license/status")
            assert status.status_code == 200, status.text
            assert status.json() == {"status": "active"}
            assert status.headers["cache-control"] == "no-store"
            assert client.get("/api/v1/license/details").status_code == 401
            assert require_limit("device.max_count") == 100
            assert require_limit("connector.max_count") == 20
            assert feature_enabled("report_export")
            assert not feature_enabled("missing")

            login = client.post("/api/v1/login/access-token", data={
                "username": settings.FIRST_SUPERUSER,
                "password": settings.FIRST_SUPERUSER_PASSWORD,
            })
            assert login.status_code == 200, login.text
            developer_headers = {"Authorization": "Bearer " + login.json()["access_token"]}
            details = client.get("/api/v1/license/details", headers=developer_headers)
            assert details.status_code == 200, details.text
            assert details.headers["cache-control"] == "no-store"
            payload = json.loads(original_license)["payload"]
            assert details.json() == {
                "issued_to": payload["issued_to"],
                "expires_at": payload["expires_at"].replace("+00:00", "Z"),
                "remaining_days": 1,
                "limits": {
                    "device.max_count": "100",
                    "connector.max_count": "20",
                    "data.max_bytes": "9007199254740993",
                    "export.max_files": "0",
                },
                "features": {"report_export": True, "remote.diagnostics": False},
            }

            for role, expected in (("admin", 200), ("user", 403)):
                email = role + "@example.test"
                password = "a-test-password"
                created = client.post("/api/v1/users/", headers=developer_headers, json={
                    "email": email, "password": password, "role": role,
                })
                assert created.status_code == 200, created.text
                user_login = client.post("/api/v1/login/access-token", data={
                    "username": email, "password": password,
                })
                assert user_login.status_code == 200, user_login.text
                headers = {"Authorization": "Bearer " + user_login.json()["access_token"]}
                response = client.get("/api/v1/license/details", headers=headers)
                assert response.status_code == expected, response.text

            with client.websocket_connect("/api/v1/ws?token=" + login.json()["access_token"]) as ws:
                deadline = monotonic() + 5
                while not manager.active_connections:
                    assert monotonic() < deadline
                    sleep(0.05)
                license_file.unlink()
                deadline = monotonic() + 5
                while True:
                    response = client.get("/api/v1/license/status")
                    if response.status_code == 503:
                        break
                    assert monotonic() < deadline
                    sleep(0.05)
                assert response.json()["code"] == "LICENSE_UNAVAILABLE"
                assert response.headers["cache-control"] == "no-store"
                assert client.get("/api/v1/license/details", headers=developer_headers).status_code == 503
                try:
                    ws.receive_text()
                    raise AssertionError("Invalid license kept the websocket open")
                except WebSocketDisconnect as exc:
                    assert exc.code == 1008
                assert not manager.active_connections
                assert business_stopped.wait(timeout=3)

        license_file.write_bytes(original_license)
        with TestClient(app) as client:
            assert client.get("/api/v1/openapi.json").status_code == 200
            licensing.datetime = FutureDateTime
            assert client.get("/api/v1/openapi.json").status_code == 503
    """)
    backend_env = {
        **os.environ,
        "LICENSE_FILE": str(license_file),
        "LICENSE_MACHINE_ID_FILE": str(machine_id),
    }
    checked = subprocess.run(
        [sys.executable, "-c", script],
        cwd=backend,
        env=backend_env,
        capture_output=True,
        text=True,
        timeout=35,
    )
    assert checked.returncode == 0, checked.stdout + checked.stderr

    override_script = dedent("""\
        from pathlib import Path
        import sys

        import pytest
        from fastapi.testclient import TestClient

        from app.core.config import settings
        from app.core.license_format import LicenseError
        from app.main import app

        with pytest.raises(LicenseError, match="License product does not match this project"):
            with TestClient(app):
                pass

        Path(settings.LICENSE_FILE).write_bytes(Path(sys.argv[1]).read_bytes())
        with TestClient(app) as client:
            response = client.get("/api/v1/license/status")
            assert response.status_code == 200, response.text
            assert response.json() == {"status": "active"}
    """)
    overridden = subprocess.run(
        [sys.executable, "-c", override_script, str(deployment_license)],
        cwd=backend,
        env={**backend_env, "LICENSE_PRODUCT_ID": deployment_product_id},
        capture_output=True,
        text=True,
        timeout=35,
    )
    assert overridden.returncode == 0, overridden.stdout + overridden.stderr


def test_compose_mounts_host_identity_and_license_only_when_enabled():
    template = create_template_environment().get_template("docker-compose.yml.j2")
    config = {"allowed_origins": []}
    unlicensed_compose = template.render(config=config)
    assert "machine-id" not in unlicensed_compose
    assert "LICENSE_PRODUCT_ID" not in unlicensed_compose

    config["license"] = {"enabled": True, "product_id": "org.example.licensed"}
    compose = template.render(config=config)
    assert "source: /etc/machine-id\n        target: /run/onesite/machine-id\n        read_only: true" in compose
    assert "source: ./license\n        target: /run/onesite/license\n        read_only: true" in compose
    assert "LICENSE_FILE=/run/onesite/license/license.json" in compose
    assert "LICENSE_PRODUCT_ID=${LICENSE_PRODUCT_ID:-org.example.licensed}" in compose
    assert "API_URL=/api/v1" in compose
