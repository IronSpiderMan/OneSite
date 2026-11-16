"""Offline license format shared by the CLI and standalone generated backends."""

from __future__ import annotations

import base64
import hmac
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Literal

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from pydantic import BaseModel, ConfigDict, Field, model_validator


DEFAULT_MACHINE_ID_FILE = Path("/etc/machine-id")
Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")]
DeviceCode = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Limit = Annotated[int, Field(ge=0)]
_MAX_FILE_SIZE = 64 * 1024


class LicenseError(ValueError):
    """An invalid or unavailable license, request, or device identity."""


def parse_timestamp(value: str) -> datetime:
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    try:
        timestamp = datetime.fromisoformat(value)
        if timestamp.utcoffset() is not None:
            return timestamp.astimezone(timezone.utc)
    except (ValueError, OverflowError):
        pass
    raise LicenseError("License timestamps must be ISO 8601 with a timezone.")


class LicenseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    version: Literal[1]
    product_id: Identifier
    device_code: DeviceCode


class LicensePayload(LicenseRequest):
    key_id: Identifier
    license_id: Identifier
    issued_to: Annotated[str, Field(min_length=1, max_length=512)]
    issued_at: str
    expires_at: str
    limits: dict[Identifier, Limit]
    features: dict[Identifier, bool]

    @model_validator(mode="after")
    def validate_period(self) -> LicensePayload:
        if parse_timestamp(self.expires_at) <= parse_timestamp(self.issued_at):
            raise ValueError("License expiry must be after its issue time.")
        return self


class SignedLicense(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    payload: dict
    signature: str


def read_file(path: Path, label: str) -> bytes:
    try:
        if not path.is_file():
            raise LicenseError(f"Cannot read {label} at {path}: expected a regular file.")
        with path.open("rb") as file:
            content = file.read(_MAX_FILE_SIZE + 1)
    except OSError as exc:
        raise LicenseError(f"Cannot read {label} at {path}: {exc.strerror}") from exc
    if len(content) > _MAX_FILE_SIZE:
        raise LicenseError(f"{label} at {path} exceeds {_MAX_FILE_SIZE} bytes.")
    return content


def _unique_keys(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise LicenseError("Duplicate JSON field in license data.")
        result[key] = value
    return result


def _load_json(content: bytes) -> object:
    try:
        return json.loads(content.decode("utf-8"), object_pairs_hook=_unique_keys)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise LicenseError("Invalid license JSON.") from exc


def load_request(content: bytes) -> LicenseRequest:
    return LicenseRequest.model_validate(_load_json(content))


def dump_document(document: LicenseRequest | SignedLicense) -> bytes:
    content = (document.model_dump_json(indent=2) + "\n").encode("utf-8")
    if len(content) > _MAX_FILE_SIZE:
        raise LicenseError(f"License document exceeds {_MAX_FILE_SIZE} bytes.")
    return content


def device_code(product_id: str, machine_id_file: Path = DEFAULT_MACHINE_ID_FILE) -> str:
    machine_id = read_file(machine_id_file, "machine-id").strip()
    if not re.fullmatch(rb"[0-9a-fA-F]{32}", machine_id) or machine_id == b"0" * 32:
        raise LicenseError(f"Invalid machine-id at {machine_id_file}.")
    message = b"onesite-license-device-v1\0" + product_id.encode("utf-8")
    return hmac.digest(bytes.fromhex(machine_id.decode("ascii")), message, "sha256").hex()


def load_public_key(pem: str) -> Ed25519PublicKey:
    try:
        key = load_pem_public_key(pem.encode("ascii"))
    except (ValueError, UnsupportedAlgorithm) as exc:
        raise LicenseError("Expected an Ed25519 public key in PEM format.") from exc
    if not isinstance(key, Ed25519PublicKey):
        raise LicenseError("Expected an Ed25519 public key in PEM format.")
    return key


def _signed_bytes(payload: dict) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False).encode("ascii")


def sign_license(payload: LicensePayload, key: Ed25519PrivateKey) -> SignedLicense:
    data = payload.model_dump()
    signature = base64.urlsafe_b64encode(key.sign(_signed_bytes(data))).decode("ascii").rstrip("=")
    return SignedLicense(payload=data, signature=signature)


def verify_license(
    content: bytes, *, product_id: str, expected_device: str, public_keys: dict[str, str]
) -> LicensePayload:
    try:
        document = SignedLicense.model_validate(_load_json(content))
        key_id = document.payload.get("key_id")
        if not isinstance(key_id, str) or key_id not in public_keys:
            raise LicenseError("License signing key is not trusted.")
        if not re.fullmatch(r"[A-Za-z0-9_-]{86}", document.signature):
            raise LicenseError("Invalid Ed25519 signature encoding.")
        signature = base64.b64decode(document.signature + "==", altchars=b"-_", validate=True)
        load_public_key(public_keys[key_id]).verify(signature, _signed_bytes(document.payload))
        payload = LicensePayload.model_validate(document.payload)
    except InvalidSignature as exc:
        raise LicenseError("License signature is invalid.") from exc
    except LicenseError:
        raise
    except (ValueError, RecursionError) as exc:
        raise LicenseError("License format is invalid.") from exc

    if payload.product_id != product_id:
        raise LicenseError("License product does not match this project.")
    if not hmac.compare_digest(payload.device_code, expected_device):
        raise LicenseError("License is bound to a different machine.")
    now = datetime.now(timezone.utc)
    if now < parse_timestamp(payload.issued_at):
        raise LicenseError("License is not yet valid. Check the server clock.")
    if now >= parse_timestamp(payload.expires_at):
        raise LicenseError("License has expired.")
    return payload
