"""Enforce an offline license in a generated backend."""

from __future__ import annotations

import asyncio
import logging
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from datetime import datetime, timedelta, timezone
from math import ceil
from pathlib import Path

from pydantic import BaseModel
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .license_format import (
    LicenseError,
    LicensePayload,
    device_code,
    parse_timestamp,
    read_file,
    verify_license,
)


logger = logging.getLogger(__name__)
_CHECK_INTERVAL_SECONDS = 1
_ONE_DAY = timedelta(days=1)


class _LicenseState:
    def __init__(self) -> None:
        self.payload: LicensePayload | None = None
        self.invalidated = asyncio.Event()

    def activate(self, payload: LicensePayload) -> None:
        self.issued_at = parse_timestamp(payload.issued_at)
        self.expires_at = parse_timestamp(payload.expires_at)
        self.invalidated = asyncio.Event()
        self.payload = payload

    def invalidate(self) -> None:
        self.payload = None
        self.invalidated.set()

    def current(self, now: datetime | None = None) -> LicensePayload:
        if self.payload is None:
            raise LicenseError("No active license.")
        if not self.issued_at <= (now or datetime.now(timezone.utc)) < self.expires_at:
            raise LicenseError("License is outside its validity period.")
        return self.payload


_license = _LicenseState()


class LicenseDetails(BaseModel):
    issued_to: str
    expires_at: datetime
    remaining_days: int
    # Preserve signed integers larger than JavaScript's exact numeric range.
    limits: dict[str, str]
    features: dict[str, bool]


def get_license_details() -> LicenseDetails:
    """Project the active license onto the fields shown to administrators."""
    now = datetime.now(timezone.utc)
    payload = _license.current(now)
    expires_at = _license.expires_at
    return LicenseDetails(
        issued_to=payload.issued_to,
        expires_at=expires_at,
        remaining_days=ceil((expires_at - now) / _ONE_DAY),
        limits={name: str(value) for name, value in payload.limits.items()},
        features=payload.features,
    )


def license_unavailable_response() -> JSONResponse:
    return JSONResponse(
        {"detail": "Service license unavailable.", "code": "LICENSE_UNAVAILABLE"},
        status_code=503,
        headers={"Cache-Control": "no-store"},
    )


def require_limit(name: str) -> int:
    """Read a required signed limit. The caller defines and enforces its usage."""
    try:
        return _license.current().limits[name]
    except KeyError:
        raise LicenseError(f"Active license does not define limit {name!r}.") from None


def feature_enabled(name: str) -> bool:
    """Read a signed feature flag. Absent flags are disabled."""
    return _license.current().features.get(name, False)


def _check_files(license_file: Path, original: bytes, machine_id_file: Path, payload: LicensePayload) -> None:
    if read_file(license_file, "license file") != original:
        raise LicenseError("License file changed. Restart the backend to load the replacement.")
    if device_code(payload.product_id, machine_id_file) != payload.device_code:
        raise LicenseError("Local machine-id changed.")


async def _watch(
    stop: asyncio.Event,
    license_file: Path,
    original: bytes,
    machine_id_file: Path,
    payload: LicensePayload,
) -> None:
    while not stop.is_set():
        _license.current()
        await asyncio.to_thread(_check_files, license_file, original, machine_id_file, payload)
        try:
            await asyncio.wait_for(stop.wait(), timeout=_CHECK_INTERVAL_SECONDS)
        except asyncio.TimeoutError:
            continue


@asynccontextmanager
async def licensed_lifespan(
    business_lifespan: AbstractAsyncContextManager[None],
    *,
    license_file: Path,
    machine_id_file: Path,
    product_id: str,
    public_keys: dict[str, str],
):
    original = read_file(license_file, "license file")
    payload = verify_license(
        original,
        product_id=product_id,
        expected_device=device_code(product_id, machine_id_file),
        public_keys=public_keys,
    )
    _license.activate(payload)

    ready = asyncio.Event()
    stop = asyncio.Event()

    async def run_business() -> None:
        try:
            async with business_lifespan:
                ready.set()
                try:
                    await _watch(stop, license_file, original, machine_id_file, payload)
                except LicenseError as exc:
                    _license.invalidate()
                    logger.error("Service license invalidated: %s", exc)
        finally:
            _license.invalidate()

    # This task owns the business context so startup and cleanup run in the
    # same task whether the app shuts down or loses its license.
    business = asyncio.create_task(run_business())
    startup = asyncio.create_task(ready.wait())
    try:
        done, _ = await asyncio.wait((business, startup), return_when=asyncio.FIRST_COMPLETED)
        if business in done:
            await business
            raise LicenseError("License was lost during startup.")
        yield
    finally:
        stop.set()
        startup.cancel()
        await asyncio.gather(startup, return_exceptions=True)
        try:
            if not ready.is_set() and not business.done():
                business.cancel()
                await asyncio.gather(business, return_exceptions=True)
            else:
                await business
        finally:
            _license.invalidate()


class LicenseMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in {"http", "websocket"}:
            await self.app(scope, receive, send)
            return

        try:
            _license.current()
        except LicenseError:
            if scope["type"] == "websocket":
                await send({"type": "websocket.close", "code": 1008})
            else:
                response = license_unavailable_response()
                await response(scope, receive, send)
            return

        if scope["type"] == "http":
            await self.app(scope, receive, send)
            return

        connection = asyncio.create_task(self.app(scope, receive, send))
        invalidated = asyncio.create_task(_license.invalidated.wait())
        try:
            done, _ = await asyncio.wait((connection, invalidated), return_when=asyncio.FIRST_COMPLETED)
            if connection in done:
                await connection
            else:
                connection.cancel()
                await asyncio.gather(connection, return_exceptions=True)
                await send({"type": "websocket.close", "code": 1008})
        finally:
            connection.cancel()
            invalidated.cancel()
            await asyncio.gather(connection, invalidated, return_exceptions=True)
