"""Health endpoint contract."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient


def test_liveness_reports_ok(client: TestClient) -> None:
    response = client.get("/health/live")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["environment"] == "test"
    assert body["version"]
    assert body["uptime_seconds"] >= 0
    assert response.headers["x-trace-id"]


def test_readiness_is_503_when_database_is_required_but_down(
    make_client: Callable[..., TestClient],
) -> None:
    client = make_client(readiness_require_db=True)

    response = client.get("/health/ready")

    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    database = next(check for check in body["checks"] if check["name"] == "database")
    assert database["ok"] is False
    assert database["critical"] is True
    assert response.headers["retry-after"] == "5"


def test_readiness_is_200_when_database_is_optional(
    make_client: Callable[..., TestClient],
) -> None:
    client = make_client(readiness_require_db=False)

    response = client.get("/health/ready")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] in {"ready", "degraded"}
    critical_failures = [c for c in body["checks"] if c["critical"] and not c["ok"]]
    assert critical_failures == []


def test_readiness_reports_storage_and_capabilities(client: TestClient) -> None:
    body = client.get("/health/ready").json()

    names = {check["name"] for check in body["checks"]}
    assert {"database", "storage", "broker", "capabilities", "ffmpeg"} <= names

    storage = next(check for check in body["checks"] if check["name"] == "storage")
    assert storage["ok"] is True

    capabilities = next(check for check in body["checks"] if check["name"] == "capabilities")
    assert capabilities["ok"] is True


@pytest.mark.parametrize("path", ["/health/live", "/health/ready", "/api/v1/capabilities"])
def test_security_headers_are_present(client: TestClient, path: str) -> None:
    response = client.get(path)

    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["x-trace-id"]


def test_trace_id_is_echoed_when_well_formed(client: TestClient) -> None:
    response = client.get("/health/live", headers={"X-Request-Id": "abc-123_XYZ"})

    assert response.headers["x-trace-id"] == "abc-123_XYZ"


def test_trace_id_is_sanitised(client: TestClient) -> None:
    response = client.get("/health/live", headers={"X-Request-Id": "bad id<script>"})

    trace_id = response.headers["x-trace-id"]
    assert "<" not in trace_id
    assert " " not in trace_id


def test_api_responses_are_not_cached(client: TestClient) -> None:
    response = client.get("/api/v1/capabilities")
    assert response.headers["cache-control"] == "public, max-age=300"

    error = client.get("/api/v1/does-not-exist")
    assert error.headers["cache-control"] == "no-store"
    assert "default-src 'none'" in error.headers["content-security-policy"]
