"""Upload API against real PostgreSQL."""

from __future__ import annotations

import asyncio
import hashlib
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from tests.integration.conftest import capabilities_text
from tests.integration.helpers import (
    auth_headers,
    init_upload,
    png_bytes,
    storage_files,
    upload_bytes,
)


def _expire_upload(database_url: str, upload_id: str) -> None:
    async def _run() -> None:
        engine = create_async_engine(database_url)
        try:
            async with engine.begin() as connection:
                await connection.execute(
                    text(
                        "UPDATE uploads SET expires_at = now() - interval '1 hour' WHERE id = :id"
                    ),
                    {"id": uuid.UUID(upload_id)},
                )
        finally:
            await engine.dispose()

    asyncio.run(_run())


def test_session_bootstrap_sets_secure_cookies(api: TestClient) -> None:
    response = api.get("/api/v1/session")

    assert response.status_code == 200
    body = response.json()
    assert body["csrf_token"]
    assert response.headers["X-CSRF-Token"] == body["csrf_token"]
    assert body["quota_bytes"] > 0
    assert "of_session" in response.cookies
    assert "of_csrf" in response.cookies

    cookies = response.headers.get_list("set-cookie")
    session_cookie = next(value for value in cookies if value.startswith("of_session="))
    assert "httponly" in session_cookie.lower()
    assert "samesite=lax" in session_cookie.lower().replace(" ", "")
    csrf_cookie = next(value for value in cookies if value.startswith("of_csrf="))
    assert "httponly" not in csrf_cookie.lower()


def test_first_mutation_may_bootstrap_without_a_csrf_header(api: TestClient) -> None:
    response = init_upload(api, png_bytes(), headers={})
    assert response.status_code == 201


def test_missing_csrf_header_is_rejected(api: TestClient) -> None:
    api.get("/api/v1/session")
    response = api.post(
        "/api/v1/uploads/init",
        json={"filename": "a.png", "size_bytes": 10},
        headers={"Origin": "http://localhost:3000"},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"


def test_foreign_origin_is_rejected_before_the_token_check(api: TestClient) -> None:
    headers = auth_headers(api)
    headers["Origin"] = "https://evil.example"
    response = api.post(
        "/api/v1/uploads/init",
        json={"filename": "a.png", "size_bytes": 10},
        headers=headers,
    )
    assert response.status_code == 403


def test_upload_round_trip_detects_content_not_extension(api: TestClient) -> None:
    data = png_bytes()
    completed = upload_bytes(api, data, filename="holiday.jpg", mime="image/jpeg")

    asset = completed["asset"]
    assert completed["detected_format"] == "png"
    assert completed["mime"] == "image/png"
    assert asset["detected_mime"] == "image/png"
    assert asset["original_filename"] == "holiday.jpg"
    assert asset["size_bytes"] == len(data)
    assert asset["sha256"] == hashlib.sha256(data).hexdigest()
    assert asset["probe"]["width"] == 48

    files = storage_files(api.storage_root)  # type: ignore[attr-defined]
    assert len(files) == 1
    assert files[0].suffix == ""
    assert files[0].parent.name == "input"
    assert files[0].parent.parent.name  # session directory


def test_non_image_content_is_rejected_and_deleted(api: TestClient) -> None:
    payload = b"this is definitely not an image" * 4
    headers = auth_headers(api)
    init = init_upload(api, payload, filename="notes.png", headers=headers)
    assert init.status_code == 201
    plan = init.json()

    response = api.put(
        f"/api/v1/uploads/{plan['upload_id']}/parts/0",
        content=payload,
        headers=headers,
    )
    assert response.status_code == 200

    completed = api.post(f"/api/v1/uploads/{plan['upload_id']}/complete", headers=headers)
    assert completed.status_code == 415
    assert completed.json()["error"]["code"] == "FILE_TYPE_REJECTED"
    assert storage_files(api.storage_root) == []  # type: ignore[attr-defined]


def test_truncated_image_is_rejected(api: TestClient) -> None:
    data = png_bytes()
    truncated = data[: len(data) // 2]
    headers = auth_headers(api)
    init = init_upload(api, truncated, filename="half.png", headers=headers)
    plan = init.json()
    api.put(
        f"/api/v1/uploads/{plan['upload_id']}/parts/0",
        content=truncated,
        headers=headers,
    )
    response = api.post(f"/api/v1/uploads/{plan['upload_id']}/complete", headers=headers)
    assert response.status_code == 415
    assert storage_files(api.storage_root) == []  # type: ignore[attr-defined]


def test_declared_size_over_the_limit_is_rejected(api: TestClient) -> None:
    response = init_upload(api, png_bytes(), size=2_147_483_649)
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "FILE_TOO_LARGE"


def test_chunk_larger_than_the_chunk_size_is_rejected(api: TestClient) -> None:
    headers = auth_headers(api)
    init = init_upload(api, png_bytes(), headers=headers)
    plan = init.json()
    oversized = b"x" * (plan["chunk_size"] + 1)

    response = api.put(
        f"/api/v1/uploads/{plan['upload_id']}/parts/0",
        content=oversized,
        headers=headers,
    )
    assert response.status_code == 413


def test_resume_reports_received_parts(make_api, tmp_path) -> None:  # type: ignore[no-untyped-def]
    api = make_api(capabilities_text(chunk_size=256))
    data = png_bytes((400, 300))
    headers = auth_headers(api)
    init = init_upload(api, data, filename="big.png", headers=headers)
    assert init.status_code == 201
    plan = init.json()
    assert plan["parts"] > 2

    upload_id = plan["upload_id"]
    chunk = plan["chunk_size"]
    first = api.put(
        f"/api/v1/uploads/{upload_id}/parts/0",
        content=data[:chunk],
        headers=headers,
    )
    assert first.status_code == 200
    assert first.json()["parts_received"] == [0]

    status = api.get(f"/api/v1/uploads/{upload_id}")
    assert status.status_code == 200
    assert status.json()["parts_received"] == [0]
    assert status.json()["received_bytes"] == len(data[:chunk])

    incomplete = api.post(f"/api/v1/uploads/{upload_id}/complete", headers=headers)
    assert incomplete.status_code == 409
    assert "part 1" in incomplete.json()["error"]["message"]

    for index in range(1, plan["parts"]):
        response = api.put(
            f"/api/v1/uploads/{upload_id}/parts/{index}",
            content=data[index * chunk : (index + 1) * chunk],
            headers=headers,
        )
        assert response.status_code == 200

    completed = api.post(f"/api/v1/uploads/{upload_id}/complete", headers=headers)
    assert completed.status_code == 201
    assert completed.json()["asset"]["size_bytes"] == len(data)


def test_part_upload_is_idempotent(api: TestClient) -> None:
    headers = auth_headers(api)
    init = init_upload(api, png_bytes(), headers=headers)
    plan = init.json()
    url = f"/api/v1/uploads/{plan['upload_id']}/parts/0"
    payload = png_bytes()

    first = api.put(url, content=payload, headers=headers)
    second = api.put(url, content=payload, headers=headers)
    assert first.status_code == second.status_code == 200
    assert first.json()["received_bytes"] == second.json()["received_bytes"]


def test_traversal_filename_is_only_a_display_value(api: TestClient) -> None:
    completed = upload_bytes(api, png_bytes(), filename="../../etc/passwd")
    assert completed["asset"]["original_filename"] == "passwd"
    files = storage_files(api.storage_root)  # type: ignore[attr-defined]
    assert len(files) == 1
    assert "passwd" not in files[0].name


def test_uploads_are_scoped_to_the_session(api: TestClient) -> None:
    headers = auth_headers(api)
    init = init_upload(api, png_bytes(), headers=headers)
    upload_id = init.json()["upload_id"]

    api.cookies.clear()  # a different anonymous session
    response = api.get(f"/api/v1/uploads/{upload_id}")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "NOT_FOUND"


def test_expired_upload_cannot_be_continued(api: TestClient, postgres_url: str) -> None:
    headers = auth_headers(api)
    init = init_upload(api, png_bytes(), headers=headers)
    plan = init.json()
    _expire_upload(postgres_url, plan["upload_id"])

    response = api.put(
        f"/api/v1/uploads/{plan['upload_id']}/parts/0",
        content=png_bytes(),
        headers=headers,
    )
    assert response.status_code == 410
    assert response.json()["error"]["code"] == "GONE"


def test_upload_rate_limit(make_api) -> None:  # type: ignore[no-untyped-def]
    api = make_api(capabilities_text(uploads_per_hour=1))
    assert init_upload(api, png_bytes()).status_code == 201
    second = init_upload(api, png_bytes())
    assert second.status_code == 429
    assert second.json()["error"]["code"] == "RATE_LIMITED"


def test_session_quota_is_enforced_before_transfer(make_api) -> None:  # type: ignore[no-untyped-def]
    api = make_api(capabilities_text(quota=100))
    response = init_upload(api, png_bytes(), size=500)
    assert response.status_code == 507
    assert response.json()["error"]["code"] == "INSUFFICIENT_STORAGE"


def test_completed_upload_is_idempotent(api: TestClient) -> None:
    data = png_bytes()
    headers = auth_headers(api)
    init = init_upload(api, data, headers=headers)
    plan = init.json()
    api.put(f"/api/v1/uploads/{plan['upload_id']}/parts/0", content=data, headers=headers)
    first = api.post(f"/api/v1/uploads/{plan['upload_id']}/complete", headers=headers)
    assert first.status_code == 201

    second = api.post(f"/api/v1/uploads/{plan['upload_id']}/complete", headers=headers)
    assert second.status_code == 201
    assert second.json()["asset"]["id"] == first.json()["asset"]["id"]
    assert len(storage_files(api.storage_root)) == 1  # type: ignore[attr-defined]


@pytest.mark.parametrize(
    "filename",
    ["\u5199\u771f.png", "with space.png", 'quote"name.png', "a" * 240 + ".png"],
)
def test_awkward_but_legal_names_are_accepted(api: TestClient, filename: str) -> None:
    completed = upload_bytes(api, png_bytes(), filename=filename)
    stored = completed["asset"]["original_filename"]
    assert len(stored) <= 120
    assert "\x00" not in stored


def test_overlong_filename_is_rejected_before_storage(api: TestClient) -> None:
    response = init_upload(api, png_bytes(), filename="a" * 300 + ".png")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert storage_files(api.storage_root) == []  # type: ignore[attr-defined]
