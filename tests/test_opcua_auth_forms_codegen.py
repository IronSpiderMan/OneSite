import json
import textwrap

from onesite.generator import generate_code


def test_universal_opcua_auth_enum_uses_protocol_specific_choices(tmp_path, monkeypatch):
    source = tmp_path / "app/models"
    source.mkdir(parents=True)
    (tmp_path / "site_config.py").write_text(
        'from onesite.config import SiteConfig\nconfig = SiteConfig(style="industrial")\n'
    )
    (source / "connections.py").write_text(textwrap.dedent('''
        from enum import Enum
        from onesite.config import OneSiteConfig
        from sqlmodel import Field, SQLModel

        class Protocol(str, Enum):
            MQTT = "mqtt"
            OPCUA = "opcua"
            OPC_ALIAS = "opc_alias"
            MODBUS = "modbus"

        class AuthMode(str, Enum):
            NONE = "none"
            PASSWORD = "password"
            TOKEN = "token"
            TLS = "tls"

        class LegacyAuthMode(str, Enum):
            ANONYMOUS = "anonymous"
            USERNAME = "username"

        capability = {
            "kind": "universal",
            "selector_field": "protocol",
            "shared_fields": ["endpoint", "login_mode"],
            "branches": {
                "mqtt": {"kind": "mqtt_broker"},
                "opc": {
                    "kind": "opcua_server",
                    "when": {"protocol": ["opcua", "opc_alias"]},
                    "field_map": {"auth_type": "login_mode"},
                },
            },
        }

        class PageProfile(SQLModel, table=True):
            __onesite__ = OneSiteConfig(page_edit=True, capabilities=[capability])
            id: int | None = Field(default=None, primary_key=True)
            protocol: Protocol = Protocol.OPCUA
            endpoint: str
            username: str | None = None
            password: str | None = None
            login_mode: AuthMode = AuthMode.NONE

        class ListProfile(SQLModel, table=True):
            __onesite__ = OneSiteConfig(edit_mode="inplace_edit", capabilities=[capability])
            id: int | None = Field(default=None, primary_key=True)
            protocol: Protocol = Protocol.OPCUA
            endpoint: str
            username: str | None = None
            password: str | None = None
            login_mode: AuthMode = AuthMode.NONE

        class LegacyProfile(SQLModel, table=True):
            __onesite__ = OneSiteConfig(page_edit=True, capabilities=[capability])
            id: int | None = Field(default=None, primary_key=True)
            protocol: Protocol = Protocol.OPCUA
            endpoint: str
            username: str | None = None
            password: str | None = None
            login_mode: LegacyAuthMode = LegacyAuthMode.ANONYMOUS
    '''))
    monkeypatch.chdir(tmp_path)
    generate_code()

    frontend = tmp_path / "generated/frontend/src"
    page = frontend / "pages/page_profile"
    create = (page / "create.tsx").read_text()
    detail = (page / "detail.tsx").read_text()
    listing = (frontend / "pages/list_profile/index.tsx").read_text()
    legacy = (frontend / "pages/legacy_profile/create.tsx").read_text()
    base_options = '["none", "password", "token", "tls"]'
    for view, context in ((create, "rootValue"), (detail, "editRootValue"), (listing, "rootValue")):
        assert 'values: ["opc_alias", "opcua"]' in view
        assert 'opcuaAuthTypeField: "login_mode"' in view
        assert 'opcuaAuthTypeField: null' in view
        assert f"capabilityEnumOptions('login_mode', {context}[capabilitySelectorField], {base_options})" in view
        assert f"capabilityEnumValue('login_mode', {context}[capabilitySelectorField], value)" in view
        assert f"capabilityEnumLabel('login_mode', {context}[capabilitySelectorField], enumVal)" in view
        assert "const mode = payload[authTypeField];" in view
        assert "!opcuaAuthTypes.includes(mode)" in view
    assert listing.count("capabilityEnumOptions('login_mode', rootValue[capabilitySelectorField]") == 2
    assert "capabilityEnumLabel('login_mode', currentItem.protocol, currentItem.login_mode)" in detail
    assert "capabilityEnumLabel('login_mode', item.protocol, item.login_mode)" in listing
    assert 'opcuaAuthTypeField: "login_mode"' not in legacy
    assert '["anonymous", "username"]' in legacy
    for language, label in (("en", "Anonymous"), ("zh", "匿名")):
        locale = json.loads((frontend / f"locales/{language}.json").read_text())
        assert locale["capabilities"]["opcua_anonymous"] == label
