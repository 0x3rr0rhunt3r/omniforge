"""Error envelope, leakage and status-code contract."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.errors import install_exception_handlers


def _assert_envelope(payload: dict, expected_code: str) -> None:
    assert set(payload) == {"error"}
    error = payload["error"]
    assert error["code"] == expected_code
    assert isinstance(error["message"], str) and error["message"]
    assert "trace_id" in error


def test_unknown_route_returns_the_envelope(client: TestClient) -> None:
    response = client.get("/api/v1/nope")

    assert response.status_code == 404
    _assert_envelope(response.json(), "NOT_FOUND")
    assert response.json()["error"]["trace_id"] == response.headers["x-trace-id"]


def test_wrong_method_returns_the_envelope(client: TestClient) -> None:
    response = client.post("/api/v1/capabilities")

    assert response.status_code == 405
    _assert_envelope(response.json(), "METHOD_NOT_ALLOWED")


@pytest.mark.parametrize("path", ["/api/v1/nope", "/health/nope"])
def test_errors_never_leak_server_internals(client: TestClient, path: str) -> None:
    response = client.get(path)
    body = response.text.lower()

    for forbidden in ("traceback", "c:\\", "app/core", "site-packages", "asyncpg", "password"):
        assert forbidden not in body


def test_unhandled_exception_is_hidden_from_the_client() -> None:
    app = FastAPI()
    install_exception_handlers(app)

    @app.get("/boom")
    async def boom() -> None:
        raise RuntimeError("secret detail from /home/user/.env with password=hunter2")

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/boom")

    assert response.status_code == 500
    _assert_envelope(response.json(), "INTERNAL")
    assert "secret detail" not in response.text
    assert "hunter2" not in response.text


def test_openapi_schema_is_served(client: TestClient) -> None:
    response = client.get("/openapi.json")

    assert response.status_code == 200
    schema = response.json()
    assert "/api/v1/capabilities" in schema["paths"]
    assert "/health/ready" in schema["paths"]
    assert schema["info"]["title"] == "OmniForge API"


def test_docs_are_available(client: TestClient) -> None:
    response = client.get("/docs")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
