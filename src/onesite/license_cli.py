"""Offline signing and device enrollment commands."""

import os
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import typer
from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from onesite_runtime.licensing import (
    DEFAULT_MACHINE_ID_FILE,
    LicenseError,
    LicensePayload,
    LicenseRequest,
    device_code,
    dump_document,
    load_request,
    parse_timestamp,
    read_file,
    sign_license,
)


app = typer.Typer(help="Generate keys, request, and issue offline licenses.", no_args_is_help=True)


def _write_new_file(path: Path, content: bytes, mode: int = 0o644) -> None:
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(content)
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def _named_values(entries: list[str]) -> dict[str, str]:
    result = {}
    for entry in entries:
        name, separator, value = entry.partition("=")
        if not separator or not name or not value:
            raise LicenseError(f"Expected NAME=VALUE, got {entry!r}.")
        if name in result:
            raise LicenseError(f"Duplicate value for {name!r}.")
        result[name] = value
    return result


def _utc_text(timestamp: datetime) -> str:
    return timestamp.isoformat().replace("+00:00", "Z")


def _fail(exc: Exception) -> typer.Exit:
    typer.echo(f"License error: {exc}", err=True)
    return typer.Exit(1)


@app.command()
def keygen(
    private_key: Path = typer.Option(Path("license-signing-private.pem"), "--private-key"),
    public_key: Path = typer.Option(Path("license-signing-public.pem"), "--public-key"),
) -> None:
    """Generate an encrypted Ed25519 private key and its public PEM on the signing machine."""
    try:
        if private_key.resolve() == public_key.resolve():
            raise LicenseError("Private and public key paths must be distinct.")
        for path in (private_key, public_key):
            if path.exists() or path.is_symlink():
                raise LicenseError(f"Refusing to overwrite {path}.")

        password = typer.prompt("Private key password", hide_input=True, confirmation_prompt=True)
        if not password:
            raise LicenseError("The private key password cannot be empty.")
        key = Ed25519PrivateKey.generate()
        private_pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(password.encode("utf-8")),
        )
        public_pem = key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        _write_new_file(private_key, private_pem, mode=0o600)
        try:
            _write_new_file(public_key, public_pem)
        except BaseException:
            private_key.unlink(missing_ok=True)
            raise
    except (OSError, ValueError, UnsupportedAlgorithm) as exc:
        raise _fail(exc) from exc
    typer.echo(f"Private key: {private_key}\nPublic key: {public_key}")


@app.command()
def request(
    product_id: str = typer.Option(..., "--product-id", help="Product ID set in site_config."),
    out: Path = typer.Option(Path("license-request.json"), "--out"),
) -> None:
    """Create a license request on the Linux host that will run the backend."""
    try:
        document = LicenseRequest(
            version=1,
            product_id=product_id,
            device_code=device_code(product_id, DEFAULT_MACHINE_ID_FILE),
        )
        _write_new_file(out, dump_document(document))
    except (OSError, ValueError) as exc:
        raise _fail(exc) from exc
    typer.echo(f"License request: {out}")


@app.command()
def issue(
    request_file: Path = typer.Option(..., "--request"),
    private_key: Path = typer.Option(..., "--private-key"),
    key_id: str = typer.Option(..., "--key-id", help="Public key ID configured in the backend."),
    issued_to: str = typer.Option(..., "--issued-to"),
    expires_at: str = typer.Option(..., "--expires-at", help="ISO 8601 expiry with a timezone."),
    license_id: str | None = typer.Option(None, "--license-id", help="Defaults to a new UUID."),
    limit: list[str] = typer.Option(None, "--limit", help="NAME=INTEGER. Can be repeated."),
    feature: list[str] = typer.Option(None, "--feature", help="NAME=true|false. Can be repeated."),
    out: Path = typer.Option(Path("license.json"), "--out"),
) -> None:
    """Sign a license request on the signing machine."""
    try:
        document = load_request(read_file(request_file, "license request"))
        features = _named_values(feature or [])
        if any(value not in {"true", "false"} for value in features.values()):
            raise LicenseError("Feature values must be true or false.")
        payload = LicensePayload(
            **document.model_dump(),
            key_id=key_id,
            license_id=license_id if license_id is not None else str(uuid4()),
            issued_to=issued_to.strip(),
            issued_at=_utc_text(datetime.now(timezone.utc).replace(microsecond=0)),
            expires_at=_utc_text(parse_timestamp(expires_at)),
            limits={name: int(value) for name, value in _named_values(limit or []).items()},
            features={name: value == "true" for name, value in features.items()},
        )
        pem = read_file(private_key, "private key")
        password = typer.prompt("Private key password", hide_input=True)
        try:
            key = serialization.load_pem_private_key(pem, password.encode("utf-8"))
        except (TypeError, ValueError, UnsupportedAlgorithm) as exc:
            raise LicenseError("Cannot unlock the signing key. Check the encrypted PEM and password.") from exc
        if not isinstance(key, Ed25519PrivateKey):
            raise LicenseError("The signing key must be an Ed25519 private key.")
        _write_new_file(out, dump_document(sign_license(payload, key)))
    except (OSError, ValueError, UnsupportedAlgorithm) as exc:
        raise _fail(exc) from exc
    typer.echo(f"License: {out}")
