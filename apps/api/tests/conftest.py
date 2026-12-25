"""Shared test fixtures.

Tests never touch a real database or a real Redis instance: the database and
broker point at port 1 so failures are immediate and deterministic.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app

FAST_FAIL_DATABASE_URL = "postgresql+asyncpg://omniforge:omniforge@127.0.0.1:1/omniforge"
FAST_FAIL_REDIS_URL = "redis://127.0.0.1:1/0"


@pytest.fixture()
def make_client(tmp_path: Path) -> Iterator[Callable[..., TestClient]]:
    clients: list[TestClient] = []

    def _make(**overrides: object) -> TestClient:
        base: dict[str, object] = {
            "environment": "test",
            "log_level": "WARNING",
            "log_format": "json",
            "database_url": FAST_FAIL_DATABASE_URL,
            "readiness_require_db": False,
            "redis_url": FAST_FAIL_REDIS_URL,
            "storage_root": str(tmp_path / "storage"),
            "cors_origins": "http://localhost:3000",
        }
        base.update(overrides)
        app = create_app(Settings(**base))  # type: ignore[arg-type]
        client = TestClient(app)
        client.__enter__()
        clients.append(client)
        return client

    yield _make

    for client in clients:
        client.__exit__(None, None, None)


@pytest.fixture()
def client(make_client: Callable[..., TestClient]) -> TestClient:
    return make_client()
