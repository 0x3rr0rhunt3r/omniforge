"""Job API against real PostgreSQL: policy, lifecycle, download and deletion."""

from __future__ import annotations

import asyncio
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from tests.integration.conftest import capabilities_text
from tests.integration.helpers import (
    auth_headers,
    create_job,
    png_bytes,
    run_job,
    storage_files,
    upload_bytes,
)


def _new_asset(api: TestClient, *, size: tuple[int, int] = (48, 32)) -> str:
    return upload_bytes(api, png_bytes(size))["asset"]["id"]


def _force_state(
    database_url: str,
    job_id: str,
    *,
    status: str,
    code: str | None = None,
    attempts: int = 1,
) -> None:
    async def _run() -> None:
        engine = create_async_engine(database_url)
        try:
            async with engine.begin() as connection:
                await connection.execute(
                    text(
                        "UPDATE jobs SET status = :status, error_code = :code, "
                        "error_message = :message, attempts = :attempts, "
                        "finished_at = now(), expires_at = now() + interval '1 day' "
                        "WHERE id = :id"
                    ),
                    {
                        "status": status,
                        "code": code,
                        "message": "forced for the test" if code else None,
                        "attempts": attempts,
                        "id": uuid.UUID(job_id),
                    },
                )
        finally:
            await engine.dispose()

    asyncio.run(_run())


def test_create_job_returns_the_plan_and_enqueues(api: TestClient) -> None:
    asset_id = _new_asset(api)
    response = create_job(api, asset_id)

    assert response.status_code == 202, response.text
    body = response.json()
    assert body["status"] == "queued"
    assert body["progress"] == 0
    assert body["category"] == "image"
    assert body["target_format"] == "webp"
    assert body["preset"] == "balanced"
    assert body["input"]["id"] == asset_id
    assert body["input"]["role"] == "input"
    assert body["output"] is None
    assert body["result"] is None
    assert body["error"] is None
    assert body["warnings"] == []
    assert body["plan"]["losslessness"] == "lossless"
    assert body["plan"]["save"]["webp_lossless"] is True
    assert body["plan"]["source"] == "png"
    assert body["plan"]["target"] == "webp"

    assert uuid.UUID(body["id"]) in api.queue.enqueued  # type: ignore[attr-defined]


def test_no_internal_paths_leak_in_the_response(api: TestClient) -> None:
    asset_id = _new_asset(api)
    body = create_job(api, asset_id).json()
    serialised = repr(body).lower()
    assert ":\\" not in serialised
    assert "storage" not in serialised
    assert "sessions/" not in serialised


def test_alpha_warning_is_visible_before_processing(api: TestClient) -> None:
    asset_id = _new_asset(api)
    response = create_job(api, asset_id, target="jpeg")
    assert response.status_code == 202
    warnings = response.json()["plan"]["warnings"]
    assert any("Transparency" in warning for warning in warnings)
    assert response.json()["plan"]["losslessness"] == "lossy"


def test_unsupported_targets_are_rejected_without_creating_jobs(
    api: TestClient,
) -> None:
    asset_id = _new_asset(api)

    decode_only = create_job(api, asset_id, target="heic")
    assert decode_only.status_code == 415
    assert decode_only.json()["error"]["field"] == "target_format"

    cross_category = create_job(api, asset_id, target="mp4")
    assert cross_category.status_code == 422

    same_format = create_job(api, asset_id, target="png")
    assert same_format.status_code == 415
    assert same_format.json()["error"]["code"] == "UNSUPPORTED_CONVERSION"

    assert api.get("/api/v1/jobs").json()["items"] == []


def test_unknown_or_foreign_asset_is_not_found(api: TestClient) -> None:
    missing = create_job(api, str(uuid.uuid4()))
    assert missing.status_code == 404
    assert missing.json()["error"]["field"] == "input_asset_id"

    asset_id = _new_asset(api)
    api.cookies.clear()  # a different anonymous session
    foreign = create_job(api, asset_id)
    assert foreign.status_code == 404


def test_duplicate_active_job_for_one_input_is_a_conflict(api: TestClient) -> None:
    asset_id = _new_asset(api)
    assert create_job(api, asset_id).status_code == 202
    duplicate = create_job(api, asset_id, target="jpeg")
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "CONFLICT"


def test_concurrent_job_limit(make_api) -> None:  # type: ignore[no-untyped-def]
    api = make_api(capabilities_text(concurrent_jobs=1))
    assert create_job(api, _new_asset(api)).status_code == 202
    blocked = create_job(api, _new_asset(api))
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "RATE_LIMITED"
    assert blocked.headers["Retry-After"] == "15"


def test_daily_job_limit(make_api) -> None:  # type: ignore[no-untyped-def]
    api = make_api(capabilities_text(session_jobs_per_day=1))
    assert create_job(api, _new_asset(api)).status_code == 202
    blocked = create_job(api, _new_asset(api))
    assert blocked.status_code == 429


def test_queue_outage_keeps_the_job_and_reports_it(api: TestClient) -> None:
    api.queue.fail = True  # type: ignore[attr-defined]
    response = create_job(api, _new_asset(api))
    assert response.status_code == 202
    body = response.json()
    assert body["status"] == "queued"
    assert body["warnings"]
    assert "queue" in body["warnings"][0].lower()
    assert api.queue.enqueued == []  # type: ignore[attr-defined]

    api.queue.fail = False  # type: ignore[attr-defined]
    retried = api.post(f"/api/v1/jobs/{body['id']}/retry", headers=auth_headers(api))
    assert retried.status_code == 200
    assert uuid.UUID(body["id"]) in api.queue.enqueued  # type: ignore[attr-defined]


def test_list_jobs_paginates_and_filters(api: TestClient) -> None:
    for _ in range(3):
        assert create_job(api, _new_asset(api)).status_code == 202

    first = api.get("/api/v1/jobs", params={"limit": 2})
    assert first.status_code == 200
    page = first.json()
    assert len(page["items"]) == 2
    assert page["next_cursor"]

    second = api.get("/api/v1/jobs", params={"limit": 2, "cursor": page["next_cursor"]})
    assert second.status_code == 200
    assert len(second.json()["items"]) == 1
    assert second.json()["next_cursor"] is None

    queued = api.get("/api/v1/jobs", params={"status": "queued"})
    assert len(queued.json()["items"]) == 3
    succeeded = api.get("/api/v1/jobs", params={"status": "succeeded"})
    assert succeeded.json()["items"] == []
    images = api.get("/api/v1/jobs", params={"category": "image"})
    assert len(images.json()["items"]) == 3

    invalid = api.get("/api/v1/jobs", params={"cursor": "not-a-cursor"})
    assert invalid.status_code == 422


def test_job_detail_events_and_isolation(api: TestClient) -> None:
    job = create_job(api, _new_asset(api)).json()

    detail = api.get(f"/api/v1/jobs/{job['id']}")
    assert detail.status_code == 200
    assert detail.json()["status"] == "queued"

    events = api.get(f"/api/v1/jobs/{job['id']}/events")
    assert events.status_code == 200
    codes = [item["code"] for item in events.json()["items"]]
    assert codes == ["QUEUED"]

    api.cookies.clear()
    assert api.get(f"/api/v1/jobs/{job['id']}").status_code == 404
    assert api.get(f"/api/v1/jobs/{job['id']}/events").status_code == 404
    assert api.get(f"/api/v1/jobs/{job['id']}/download").status_code == 404


def test_cancel_a_queued_job_is_idempotent(api: TestClient) -> None:
    job = create_job(api, _new_asset(api)).json()

    first = api.post(f"/api/v1/jobs/{job['id']}/cancel", headers=auth_headers(api))
    assert first.status_code == 200
    assert first.json()["status"] == "canceled"
    assert first.json()["finished_at"] is not None

    second = api.post(f"/api/v1/jobs/{job['id']}/cancel", headers=auth_headers(api))
    assert second.status_code == 200
    assert second.json()["status"] == "canceled"

    retry = api.post(f"/api/v1/jobs/{job['id']}/retry", headers=auth_headers(api))
    assert retry.status_code == 409


def test_cancel_requires_csrf(api: TestClient) -> None:
    job = create_job(api, _new_asset(api)).json()
    response = api.post(
        f"/api/v1/jobs/{job['id']}/cancel",
        headers={"Origin": "http://localhost:3000"},
    )
    assert response.status_code == 403


def test_cancel_after_success_is_a_conflict(api: TestClient) -> None:
    job = create_job(api, _new_asset(api)).json()
    run_job(api, job["id"])
    response = api.post(f"/api/v1/jobs/{job['id']}/cancel", headers=auth_headers(api))
    assert response.status_code == 409
    assert "succeeded" in response.json()["error"]["message"]


def test_retry_policy_distinguishes_transient_from_validation(
    api: TestClient, postgres_url: str
) -> None:
    corrupt = create_job(api, _new_asset(api)).json()
    _force_state(postgres_url, corrupt["id"], status="failed", code="FILE_CORRUPT")
    rejected = api.post(f"/api/v1/jobs/{corrupt['id']}/retry", headers=auth_headers(api))
    assert rejected.status_code == 409
    assert "not transient" in rejected.json()["error"]["message"]

    transient = create_job(api, _new_asset(api)).json()
    _force_state(postgres_url, transient["id"], status="failed", code="INTERNAL", attempts=1)
    accepted = api.post(f"/api/v1/jobs/{transient['id']}/retry", headers=auth_headers(api))
    assert accepted.status_code == 200
    body = accepted.json()
    assert body["status"] == "queued"
    assert body["progress"] == 0
    assert body["error"] is None

    exhausted = create_job(api, _new_asset(api)).json()
    _force_state(postgres_url, exhausted["id"], status="failed", code="INTERNAL", attempts=3)
    blocked = api.post(f"/api/v1/jobs/{exhausted['id']}/retry", headers=auth_headers(api))
    assert blocked.status_code == 409


def test_download_before_success_is_a_conflict(api: TestClient) -> None:
    job = create_job(api, _new_asset(api)).json()
    response = api.get(f"/api/v1/jobs/{job['id']}/download")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "CONFLICT"


def test_success_then_download_with_range_and_delete(api: TestClient) -> None:
    asset_id = _new_asset(api)
    job = create_job(api, asset_id).json()
    run_job(api, job["id"])

    detail = api.get(f"/api/v1/jobs/{job['id']}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["status"] == "succeeded"
    assert body["progress"] == 100
    assert body["finished_at"] is not None
    assert body["output"]["detected_mime"] == "image/webp"
    assert body["output"]["original_filename"].endswith(".webp")
    assert body["result"]["losslessness_achieved"] == "lossless"
    assert body["result"]["size_delta_pct"] is not None

    download = api.get(f"/api/v1/jobs/{job['id']}/download")
    assert download.status_code == 200
    assert download.headers["content-type"] == "image/webp"
    assert download.headers["content-disposition"].startswith("attachment;")
    assert download.content[:4] == b"RIFF"

    partial = api.get(f"/api/v1/jobs/{job['id']}/download", headers={"Range": "bytes=0-3"})
    assert partial.status_code == 206
    assert partial.content == download.content[:4]
    assert partial.headers["content-range"].startswith("bytes 0-3/")

    events = api.get(f"/api/v1/jobs/{job['id']}/events").json()["items"]
    codes = [item["code"] for item in events]
    assert codes == ["QUEUED", "VALIDATING", "RUNNING", "VERIFYING", "SUCCEEDED"]

    before = api.get("/api/v1/session").json()["used_bytes"]
    assert before > 0

    deleted = api.delete(f"/api/v1/jobs/{job['id']}", headers=auth_headers(api))
    assert deleted.status_code == 204
    assert api.get(f"/api/v1/jobs/{job['id']}").status_code == 404
    assert storage_files(api.storage_root) == []  # type: ignore[attr-defined]
    assert api.get("/api/v1/session").json()["used_bytes"] == 0


def test_running_job_cannot_be_deleted(api: TestClient, postgres_url: str) -> None:
    job = create_job(api, _new_asset(api)).json()
    _force_state(postgres_url, job["id"], status="running")
    response = api.delete(f"/api/v1/jobs/{job['id']}", headers=auth_headers(api))
    assert response.status_code == 409
    assert "Cancel the job" in response.json()["error"]["message"]


def test_queued_job_can_be_deleted_and_leaves_no_active_job(api: TestClient) -> None:
    job = create_job(api, _new_asset(api)).json()
    response = api.delete(f"/api/v1/jobs/{job['id']}", headers=auth_headers(api))
    assert response.status_code == 204
    assert api.get(f"/api/v1/jobs/{job['id']}").status_code == 404
    assert api.get("/api/v1/jobs").json()["items"] == []
    assert storage_files(api.storage_root) == []  # type: ignore[attr-defined]


def test_input_is_retained_while_another_job_references_it(api: TestClient) -> None:
    asset_id = _new_asset(api)
    first = create_job(api, asset_id).json()
    run_job(api, first["id"])

    second = create_job(api, asset_id, target="jpeg")
    assert second.status_code == 202
    assert second.json()["plan"]["losslessness"] == "lossy"

    deleted = api.delete(f"/api/v1/jobs/{first['id']}", headers=auth_headers(api))
    assert deleted.status_code == 204

    files = storage_files(api.storage_root)  # type: ignore[attr-defined]
    assert len(files) == 1
    assert files[0].parent.name == "input"

    run_job(api, second.json()["id"])
    detail = api.get(f"/api/v1/jobs/{second.json()['id']}").json()
    assert detail["status"] == "succeeded"
    assert detail["output"]["detected_mime"] == "image/jpeg"


def test_pre_canceled_job_is_canceled_without_converting(
    api: TestClient, postgres_url: str
) -> None:
    job = create_job(api, _new_asset(api)).json()

    async def _request_cancel() -> None:
        engine = create_async_engine(postgres_url)
        try:
            async with engine.begin() as connection:
                await connection.execute(
                    text("UPDATE jobs SET cancel_requested_at = now() WHERE id = :id"),
                    {"id": uuid.UUID(job["id"])},
                )
        finally:
            await engine.dispose()

    asyncio.run(_request_cancel())
    run_job(api, job["id"])

    detail = api.get(f"/api/v1/jobs/{job['id']}").json()
    assert detail["status"] == "canceled"
    assert detail["output"] is None
    codes = [item["code"] for item in api.get(f"/api/v1/jobs/{job['id']}/events").json()["items"]]
    assert "CANCELED" in codes


def test_sse_streams_active_jobs(api: TestClient) -> None:
    job = create_job(api, _new_asset(api)).json()

    lines: list[str] = []
    with api.stream("GET", "/api/v1/jobs/stream") as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        for line in response.iter_lines():
            lines.append(line)
            if line.startswith("data:") and job["id"] in line:
                break

    assert "event: job" in lines
    payload = next(line for line in lines if line.startswith("data:"))
    assert job["id"] in payload
    assert '"status": "queued"' in payload


@pytest.mark.parametrize("target", ["jpeg", "webp", "avif", "tiff", "gif", "bmp"])
def test_every_image_target_end_to_end(api: TestClient, target: str) -> None:
    asset_id = _new_asset(api, size=(64, 40))
    job = create_job(api, asset_id, target=target)
    assert job.status_code == 202, job.text
    run_job(api, job.json()["id"])

    detail = api.get(f"/api/v1/jobs/{job.json()['id']}").json()
    assert detail["status"] == "succeeded", detail.get("error")
    assert detail["output"]["detected_mime"] == f"image/{'jpeg' if target == 'jpeg' else target}"
    assert detail["output"]["size_bytes"] > 0
