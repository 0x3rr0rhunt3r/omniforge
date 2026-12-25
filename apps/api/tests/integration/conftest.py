"""Integration fixtures: real PostgreSQL (pgserver), real HTTP, real files.

These tests are skipped when the optional ``pgserver`` wheel is not installed.
They exercise the actual Alembic migrations and SQL; nothing is faked except the
arq/Valkey transport (see ``RecordingQueue``), because no Valkey binary is
available on this host.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
import uuid
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import Settings
from app.main import create_app
from tests.integration.helpers import RecordingQueue

API_DIR = Path(__file__).resolve().parents[2]
CAPABILITIES_PATH = API_DIR / "capabilities.yaml"

pytestmark = pytest.mark.integration


def capabilities_text(
    *,
    chunk_size: int | None = None,
    quota: int | None = None,
    uploads_per_hour: int | None = None,
    max_image_pixels: int | None = None,
    max_upload_bytes: int | None = None,
    session_jobs_per_day: int | None = None,
    concurrent_jobs: int | None = None,
    image_timeout: int | None = None,
) -> str:
    content = CAPABILITIES_PATH.read_text(encoding="utf-8")
    if chunk_size is not None:
        content = content.replace("chunk_size_bytes: 8388608", f"chunk_size_bytes: {chunk_size}")
    if quota is not None:
        content = content.replace(
            "session_quota_bytes: 5368709120", f"session_quota_bytes: {quota}"
        )
    if uploads_per_hour is not None:
        content = content.replace("uploads_per_hour: 20", f"uploads_per_hour: {uploads_per_hour}")
    if max_image_pixels is not None:
        content = content.replace(
            "max_image_pixels: 100000000", f"max_image_pixels: {max_image_pixels}"
        )
    if max_upload_bytes is not None:
        content = content.replace(
            "image: 52428800          # 50 MiB",
            f"image: {max_upload_bytes}",
            1,
        )
    if session_jobs_per_day is not None:
        content = content.replace(
            "session_jobs_per_day: 50", f"session_jobs_per_day: {session_jobs_per_day}"
        )
    if concurrent_jobs is not None:
        content = content.replace(
            "concurrent_jobs_per_session: 3",
            f"concurrent_jobs_per_session: {concurrent_jobs}",
        )
    if image_timeout is not None:
        content = content.replace("    image: 60", f"    image: {image_timeout}", 1)
    return content


def _truncate(database_url: str) -> None:
    async def _run() -> None:
        engine = create_async_engine(database_url)
        try:
            async with engine.begin() as connection:
                await connection.execute(
                    text(
                        "TRUNCATE sessions, assets, jobs, job_events, uploads "
                        "RESTART IDENTITY CASCADE"
                    )
                )
        finally:
            await engine.dispose()

    asyncio.run(_run())


@pytest.fixture(scope="session")
def postgres_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    pgserver = pytest.importorskip(
        "pgserver", reason="pgserver is required for real-database integration tests"
    )
    data = tmp_path_factory.mktemp("pgdata")
    server = pgserver.get_server(data, cleanup_mode="stop")
    url = server.get_uri().replace("postgresql://", "postgresql+asyncpg://")
    environment = dict(
        os.environ,
        OMNIFORGE_DATABASE_URL=url,
        OMNIFORGE_ENVIRONMENT="test",
    )
    completed = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=API_DIR,
        env=environment,
        capture_output=True,
        text=True,
        timeout=180,
    )
    if completed.returncode != 0:
        server.cleanup()
        pytest.fail(f"alembic upgrade failed:\n{completed.stdout}\n{completed.stderr}")
    try:
        yield url
    finally:
        server.cleanup()


@pytest.fixture(autouse=True)
def clean_database(postgres_url: str) -> Iterator[None]:
    _truncate(postgres_url)
    yield
    _truncate(postgres_url)


@pytest.fixture()
def make_api(postgres_url: str, tmp_path: Path) -> Iterator[Callable[..., TestClient]]:
    with ExitStack() as stack:

        def _make(capabilities: str | None = None, **overrides: Any) -> TestClient:
            capabilities_path: str | None = None
            if capabilities is not None:
                path = tmp_path / f"capabilities-{uuid.uuid4().hex}.yaml"
                path.write_text(capabilities, encoding="utf-8")
                capabilities_path = str(path)

            values: dict[str, Any] = {
                "environment": "test",
                "log_level": "WARNING",
                "log_format": "json",
                "database_url": postgres_url,
                "readiness_require_db": False,
                "redis_url": "redis://127.0.0.1:1/0",
                "storage_root": str(tmp_path / f"storage-{uuid.uuid4().hex}"),
                "capabilities_path": capabilities_path,
                "allowed_origins": ["http://localhost:3000"],
            }
            values.update(overrides)
            settings = Settings(**values)
            client = stack.enter_context(TestClient(create_app(settings)))
            queue = RecordingQueue()
            client.app.state.queue = queue  # type: ignore[attr-defined]
            client.queue = queue  # type: ignore[attr-defined]
            client.storage_root = Path(settings.storage_root)  # type: ignore[attr-defined]
            return client

        yield _make


@pytest.fixture()
def api(make_api: Callable[..., TestClient]) -> TestClient:
    return make_api()
