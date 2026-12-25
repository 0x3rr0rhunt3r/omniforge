"""Readiness probing.

Each dependency is probed in isolation and reported explicitly. A failing
*critical* dependency makes the service ``not_ready`` (HTTP 503); a failing
*optional* dependency yields ``degraded`` (HTTP 200) so the UI can explain the
missing capability instead of pretending everything is fine.
"""

from __future__ import annotations

import asyncio
import shutil
import time
import uuid
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, Field
from sqlalchemy import text

from app import __version__
from app.core.capabilities import CapabilityDocument
from app.core.config import Settings
from app.db import session as db_session
from app.media.tools import missing_av_tools

ReadinessStatus = Literal["ready", "degraded", "not_ready"]


class CheckResult(BaseModel):
    name: str
    ok: bool
    critical: bool
    detail: str | None = None
    hint: str | None = None


class ReadinessReport(BaseModel):
    status: ReadinessStatus
    version: str
    environment: str
    duration_ms: float
    checks: list[CheckResult] = Field(default_factory=list)


async def _check_database(*, critical: bool) -> CheckResult:
    try:
        engine = db_session.get_engine()
        async with asyncio.timeout(3):
            async with engine.connect() as connection:
                await connection.execute(text("SELECT 1"))
    except TimeoutError:
        return CheckResult(
            name="database",
            ok=False,
            critical=critical,
            detail="timeout",
            hint="PostgreSQL did not answer within 3s. Is it running?",
        )
    except Exception as exc:
        return CheckResult(
            name="database",
            ok=False,
            critical=critical,
            detail=type(exc).__name__,
            hint=(
                "Start PostgreSQL (docker compose up -d postgres) and verify "
                "OMNIFORGE_DATABASE_URL."
            ),
        )
    return CheckResult(name="database", ok=True, critical=critical)


def _probe_storage(path: Path) -> float:
    path.mkdir(parents=True, exist_ok=True)
    probe = path / f".ready-{uuid.uuid4().hex}.tmp"
    try:
        probe.write_bytes(b"omniforge")
        if probe.read_bytes() != b"omniforge":
            raise OSError("storage probe returned different bytes")
    finally:
        probe.unlink(missing_ok=True)
    return shutil.disk_usage(path).free / (1024**3)


async def _check_storage(settings: Settings) -> list[CheckResult]:
    try:
        free_gib = await asyncio.wait_for(
            asyncio.to_thread(_probe_storage, settings.storage_path), timeout=5
        )
    except Exception as exc:
        return [
            CheckResult(
                name="storage",
                ok=False,
                critical=True,
                detail=type(exc).__name__,
                hint="OMNIFORGE_STORAGE_ROOT must be a writable directory.",
            )
        ]

    results = [CheckResult(name="storage", ok=True, critical=True)]
    enough_space = free_gib >= settings.min_free_disk_gib
    results.append(
        CheckResult(
            name="disk_space",
            ok=enough_space,
            critical=False,
            detail=f"{free_gib:.1f} GiB free",
            hint=None
            if enough_space
            else f"Free space is below OMNIFORGE_MIN_FREE_DISK_GIB ({settings.min_free_disk_gib}).",
        )
    )
    return results


def _check_ffmpeg(settings: Settings, *, critical: bool) -> CheckResult:
    missing = missing_av_tools(settings)
    return CheckResult(
        name="ffmpeg",
        ok=not missing,
        # Phase 3 advertises audio/video only when this check passes, so a
        # missing toolchain is critical whenever those categories are enabled.
        critical=critical,
        detail="missing: " + ", ".join(missing) if missing else "ffmpeg and ffprobe found",
        hint=(
            "Install FFmpeg or set OMNIFORGE_FFMPEG_PATH/OMNIFORGE_FFPROBE_PATH."
            if missing
            else None
        ),
    )


async def _check_broker(redis_url: str) -> CheckResult:
    parsed = urlparse(redis_url)
    if parsed.scheme not in {"redis", "rediss", "valkey"}:
        return CheckResult(
            name="broker",
            ok=False,
            critical=False,
            detail="unsupported scheme",
            hint="OMNIFORGE_REDIS_URL must start with redis:// or rediss://.",
        )
    host = parsed.hostname or "localhost"
    port = parsed.port or 6379
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), timeout=2)
        writer.close()
        await writer.wait_closed()
        del reader
    except Exception as exc:
        return CheckResult(
            name="broker",
            ok=False,
            critical=False,
            detail=type(exc).__name__,
            hint=(
                "Start Valkey (docker compose up -d valkey). Accepted jobs stay queued and "
                "the sweeper/reconciler retries them once the broker is reachable."
            ),
        )
    return CheckResult(name="broker", ok=True, critical=False)


def _check_capabilities(document: CapabilityDocument) -> CheckResult:
    stats = document.stats()
    ok = bool(document.version) and stats.conversions_available > 0
    return CheckResult(
        name="capabilities",
        ok=ok,
        critical=True,
        detail=f"v{document.version}, {stats.conversions_available} available conversions",
        hint=None if ok else "capabilities.yaml is empty or exposes no usable conversion.",
    )


async def run_readiness(document: CapabilityDocument, settings: Settings) -> ReadinessReport:
    started = time.perf_counter()

    db_critical = settings.readiness_require_db
    av_enabled = any(
        category.id in {"audio", "video"} and category.available for category in document.categories
    )
    results = await asyncio.gather(
        _check_database(critical=db_critical),
        _check_storage(settings),
        _check_broker(settings.redis_url),
        asyncio.to_thread(_check_capabilities, document),
        asyncio.to_thread(_check_ffmpeg, settings, critical=av_enabled),
    )

    checks: list[CheckResult] = []
    for result in results:
        if isinstance(result, list):
            checks.extend(result)
        else:
            checks.append(result)

    critical_failures = [check for check in checks if check.critical and not check.ok]
    optional_failures = [check for check in checks if not check.critical and not check.ok]

    if critical_failures:
        status: ReadinessStatus = "not_ready"
    elif optional_failures:
        status = "degraded"
    else:
        status = "ready"

    return ReadinessReport(
        status=status,
        version=__version__,
        environment=settings.environment,
        duration_ms=round((time.perf_counter() - started) * 1000, 2),
        checks=checks,
    )
