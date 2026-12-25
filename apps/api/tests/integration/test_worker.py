"""Worker behaviour with fakes only at the process boundary.

Conversions run through the real subprocess in most tests. Where a specific
failure mode is needed (timeout, wrong output), ``run_conversion`` is replaced
with a fake so the state machine is exercised deterministically.
"""

from __future__ import annotations

import asyncio
import subprocess
import uuid
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import get_settings
from app.core.errors import ConversionFailed
from app.media.sniff import sniff_bytes
from app.media.tools import resolve_binary
from app.worker import main as worker_main
from tests.integration.conftest import capabilities_text
from tests.integration.helpers import (
    auth_headers,
    create_job,
    init_upload,
    png_bytes,
    run_job,
    run_reconcile,
    run_sweeper,
    storage_files,
    upload_bytes,
    wav_bytes,
)

FAKE_SIGNATURE_KEYS = {
    "src",
    "dst",
    "settings",
    "max_pixels",
    "timeout_seconds",
    "cancel_event",
    "grace_seconds",
}


def _sql(database_url: str, statement: str, **parameters: object) -> None:
    asyncio.run(_sql_async(database_url, statement, **parameters))


async def _sql_async(database_url: str, statement: str, **parameters: object) -> None:
    engine = create_async_engine(database_url)
    try:
        async with engine.begin() as connection:
            await connection.execute(text(statement), parameters)
    finally:
        await engine.dispose()


def _job(api: TestClient, target: str = "webp") -> dict[str, object]:
    asset_id = upload_bytes(api, png_bytes())["asset"]["id"]
    response = create_job(api, asset_id, target=target)
    assert response.status_code == 202, response.text
    return response.json()


def _events(api: TestClient, job_id: object) -> list[str]:
    items = api.get(f"/api/v1/jobs/{job_id}/events").json()["items"]
    return [item["code"] for item in items]


def test_worker_runs_the_real_subprocess(api: TestClient) -> None:
    job = _job(api)
    run_job(api, str(job["id"]))

    detail = api.get(f"/api/v1/jobs/{job['id']}").json()
    assert detail["status"] == "succeeded"
    assert _events(api, job["id"]) == [
        "QUEUED",
        "VALIDATING",
        "RUNNING",
        "VERIFYING",
        "SUCCEEDED",
    ]
    files = storage_files(api.storage_root)  # type: ignore[attr-defined]
    assert len(files) == 2
    roles = {path.parent.name for path in files}
    assert roles == {"input", "output"}
    assert all(path.suffix == "" for path in files)


def _av_enabled(api: TestClient) -> bool:
    document = api.app.state.capabilities  # type: ignore[attr-defined]
    return any(
        category.id in {"audio", "video"} and category.available for category in document.categories
    )


def _mp4_bytes(tmp_path: Path) -> bytes:
    settings = get_settings()
    ffmpeg = resolve_binary(settings.ffmpeg_path)
    if ffmpeg is None:
        pytest.skip("FFmpeg is not available")
    wav = tmp_path / "fixture.wav"
    wav.write_bytes(wav_bytes())
    frame = tmp_path / "fixture.png"
    Image.new("RGB", (160, 120), (20, 80, 160)).save(frame)
    output = tmp_path / "fixture.mp4"
    completed = subprocess.run(  # noqa: S603 - fixed test fixture argv
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-loop",
            "1",
            "-framerate",
            "10",
            "-i",
            str(frame),
            "-i",
            str(wav),
            "-t",
            "1",
            "-shortest",
            "-c:v",
            "mpeg4",
            "-q:v",
            "5",
            "-c:a",
            "aac",
            "-b:a",
            "96k",
            str(output),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        pytest.skip(f"MP4 fixture could not be generated: {completed.stderr[-300:]}")
    return output.read_bytes()


def test_worker_converts_audio_end_to_end(api: TestClient) -> None:
    if not _av_enabled(api):
        pytest.skip("audio/video is disabled")
    completed = upload_bytes(api, wav_bytes(), filename="tone.wav", mime="audio/wav")
    assert completed["asset"]["probe"]["category"] == "audio"
    job = create_job(api, completed["asset"]["id"], target="flac", preset="balanced")
    assert job.status_code == 202, job.text
    run_job(api, str(job.json()["id"]))

    detail = api.get(f"/api/v1/jobs/{job.json()['id']}").json()
    assert detail["status"] == "succeeded", detail
    assert detail["output"]["probe"]["category"] == "audio"
    assert detail["output"]["probe"]["has_audio"] is True
    download = api.get(f"/api/v1/jobs/{job.json()['id']}/download")
    assert download.status_code == 200
    assert sniff_bytes(download.content) is not None
    assert sniff_bytes(download.content).format_id == "flac"  # type: ignore[union-attr]


def test_worker_remuxes_video_end_to_end(api: TestClient, tmp_path: Path) -> None:
    if not _av_enabled(api):
        pytest.skip("audio/video is disabled")
    data = _mp4_bytes(tmp_path)
    completed = upload_bytes(api, data, filename="fixture.mp4", mime="video/mp4")
    assert completed["asset"]["probe"]["category"] == "video"
    job = create_job(api, completed["asset"]["id"], target="mkv", preset="original")
    assert job.status_code == 202, job.text
    run_job(api, str(job.json()["id"]))

    detail = api.get(f"/api/v1/jobs/{job.json()['id']}").json()
    assert detail["status"] == "succeeded", detail
    assert detail["output"]["probe"]["category"] == "video"
    download = api.get(f"/api/v1/jobs/{job.json()['id']}/download")
    assert download.status_code == 200
    assert sniff_bytes(download.content) is not None
    assert sniff_bytes(download.content).format_id == "mkv"  # type: ignore[union-attr]


def test_worker_is_a_noop_for_a_job_that_is_not_queued(api: TestClient, postgres_url: str) -> None:
    job = _job(api)
    _sql(
        postgres_url,
        "UPDATE jobs SET status = 'succeeded' WHERE id = :id",
        id=uuid.UUID(str(job["id"])),
    )

    before = _events(api, job["id"])
    run_job(api, str(job["id"]))
    assert _events(api, job["id"]) == before
    assert api.get(f"/api/v1/jobs/{job['id']}").json()["status"] == "succeeded"


def test_corrupt_blob_fails_permanently_without_retry(api: TestClient) -> None:
    job = _job(api)
    blob = next(
        path
        for path in storage_files(api.storage_root)  # type: ignore[attr-defined]
        if path.parent.name == "input"
    )
    blob.write_bytes(b"\x89PNG\r\n\x1a\n" + b"garbage" * 64)

    run_job(api, str(job["id"]))

    detail = api.get(f"/api/v1/jobs/{job['id']}").json()
    assert detail["status"] == "failed"
    assert detail["error"]["code"] == "FILE_CORRUPT"
    assert detail["output"] is None
    assert _events(api, job["id"])[-1] == "FILE_CORRUPT"
    assert api.queue.enqueued.count(uuid.UUID(str(job["id"]))) == 1  # type: ignore[attr-defined]


def test_missing_blob_fails_with_a_safe_error(api: TestClient) -> None:
    job = _job(api)
    for path in storage_files(api.storage_root):  # type: ignore[attr-defined]
        if path.parent.name == "input":
            path.unlink()

    run_job(api, str(job["id"]))
    detail = api.get(f"/api/v1/jobs/{job['id']}").json()
    assert detail["status"] == "failed"
    assert detail["error"]["code"] == "FILE_CORRUPT"
    assert "sessions" not in detail["error"]["message"].lower()


def test_transient_failure_requeues_then_succeeds(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = _job(api)
    real = worker_main.run_conversion
    calls = {"count": 0}

    async def flaky(**kwargs: object) -> None:
        assert set(kwargs) == FAKE_SIGNATURE_KEYS
        calls["count"] += 1
        raise ConversionFailed("PROCESSING_TIMEOUT", "the converter timed out", transient=True)

    monkeypatch.setattr(worker_main, "run_conversion", flaky)
    run_job(api, str(job["id"]))

    after_first = api.get(f"/api/v1/jobs/{job['id']}").json()
    assert after_first["status"] == "queued"
    assert after_first["progress"] == 0
    assert after_first["error"]["code"] == "PROCESSING_TIMEOUT"
    assert _events(api, job["id"])[-1] == "PROCESSING_TIMEOUT"
    assert api.queue.enqueued.count(uuid.UUID(str(job["id"]))) == 2  # type: ignore[attr-defined]

    monkeypatch.setattr(worker_main, "run_conversion", real)
    run_job(api, str(job["id"]))

    final = api.get(f"/api/v1/jobs/{job['id']}").json()
    assert calls["count"] == 1
    assert final["status"] == "succeeded"
    assert final["error"] is None
    assert final["output"]["detected_mime"] == "image/webp"


def test_transient_failure_stops_after_the_budget(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = _job(api)

    async def always_flaky(**kwargs: object) -> None:
        raise ConversionFailed("WORKER_CRASHED", "the converter exited", transient=True)

    monkeypatch.setattr(worker_main, "run_conversion", always_flaky)
    for _ in range(3):
        run_job(api, str(job["id"]))

    detail = api.get(f"/api/v1/jobs/{job['id']}").json()
    assert detail["status"] == "failed"
    assert detail["error"]["code"] == "WORKER_CRASHED"


def test_wrong_output_container_fails_permanently(
    api: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = _job(api, target="webp")

    async def writes_jpeg(**kwargs: object) -> None:
        Image.new("RGB", (24, 16), (200, 10, 10)).save(Path(str(kwargs["dst"])), format="JPEG")

    monkeypatch.setattr(worker_main, "run_conversion", writes_jpeg)
    run_job(api, str(job["id"]))

    detail = api.get(f"/api/v1/jobs/{job['id']}").json()
    assert detail["status"] == "failed"
    assert detail["error"]["code"] == "OUTPUT_MISMATCH"
    assert detail["output"] is None
    leftovers = [
        path
        for path in storage_files(api.storage_root)  # type: ignore[attr-defined]
        if path.parent.name == "work"
    ]
    assert leftovers == []


def test_cancel_requested_during_conversion_discards_the_work_file(
    api: TestClient, postgres_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    job = _job(api)

    async def cancel_midway(**kwargs: object) -> None:
        Image.new("RGB", (24, 16), (10, 20, 30)).save(Path(str(kwargs["dst"])), format="PNG")
        await _sql_async(
            postgres_url,
            "UPDATE jobs SET cancel_requested_at = now() WHERE id = :id",
            id=uuid.UUID(str(job["id"])),
        )

    monkeypatch.setattr(worker_main, "run_conversion", cancel_midway)
    run_job(api, str(job["id"]))

    detail = api.get(f"/api/v1/jobs/{job['id']}").json()
    assert detail["status"] == "canceled"
    assert detail["output"] is None
    assert "CANCELED" in _events(api, job["id"])
    work = [
        path
        for path in storage_files(api.storage_root)  # type: ignore[attr-defined]
        if path.parent.name == "work"
    ]
    assert work == []


def test_sweeper_removes_expired_uploads_assets_and_outputs(
    api: TestClient, postgres_url: str
) -> None:
    # Incomplete upload with one part on disk.
    headers = auth_headers(api)
    init = init_upload(api, png_bytes(), headers=headers)
    plan = init.json()
    api.put(
        f"/api/v1/uploads/{plan['upload_id']}/parts/0",
        content=png_bytes(),
        headers=headers,
    )

    # Completed conversion with an input and an output.
    job = _job(api)
    run_job(api, str(job["id"]))
    assert len(storage_files(api.storage_root)) == 3  # type: ignore[attr-defined]

    _sql(
        postgres_url,
        "UPDATE uploads SET expires_at = now() - interval '1 hour' WHERE id = :id",
        id=uuid.UUID(plan["upload_id"]),
    )
    _sql(
        postgres_url,
        "UPDATE assets SET expires_at = now() - interval '1 hour'",
    )
    _sql(
        postgres_url,
        "UPDATE jobs SET expires_at = now() - interval '1 hour' WHERE id = :id",
        id=uuid.UUID(str(job["id"])),
    )

    run_sweeper(api)

    status = api.get(f"/api/v1/uploads/{plan['upload_id']}")
    assert status.status_code == 200
    assert status.json()["status"] == "expired"

    assert api.get(f"/api/v1/jobs/{job['id']}").json()["status"] == "expired"
    assert storage_files(api.storage_root) == []  # type: ignore[attr-defined]
    assert api.get("/api/v1/session").json()["used_bytes"] == 0
    assert api.get(f"/api/v1/jobs/{job['id']}/download").status_code == 409


def test_sweeper_releases_usage_for_expired_inputs(api: TestClient, postgres_url: str) -> None:
    upload_bytes(api, png_bytes())
    assert api.get("/api/v1/session").json()["used_bytes"] > 0

    _sql(postgres_url, "UPDATE assets SET expires_at = now() - interval '1 hour'")
    run_sweeper(api)

    assert api.get("/api/v1/session").json()["used_bytes"] == 0
    assert api.get("/api/v1/jobs").json()["items"] == []
    assert storage_files(api.storage_root) == []  # type: ignore[attr-defined]


def test_reconcile_reenqueues_only_stale_queued_jobs(api: TestClient, postgres_url: str) -> None:
    stale = _job(api)
    fresh = _job(api)
    _sql(
        postgres_url,
        "UPDATE jobs SET created_at = now() - interval '10 minutes' WHERE id = :id",
        id=uuid.UUID(str(stale["id"])),
    )

    before = list(api.queue.enqueued)  # type: ignore[attr-defined]
    run_reconcile(api)
    added = list(api.queue.enqueued)[len(before) :]  # type: ignore[attr-defined]

    assert uuid.UUID(str(stale["id"])) in added
    assert uuid.UUID(str(fresh["id"])) not in added


def test_reconcile_survives_a_broker_outage(api: TestClient, postgres_url: str) -> None:
    job = _job(api)
    _sql(
        postgres_url,
        "UPDATE jobs SET created_at = now() - interval '10 minutes' WHERE id = :id",
        id=uuid.UUID(str(job["id"])),
    )

    api.queue.fail = True  # type: ignore[attr-defined]
    run_reconcile(api)  # must not raise
    assert api.get(f"/api/v1/jobs/{job['id']}").json()["status"] == "queued"


def test_conversion_timeout_marks_the_job_transient(
    api: TestClient,
    make_api: Callable[..., TestClient],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    slow = make_api(capabilities_text(image_timeout=1))
    job = _job(slow)

    async def slow_conversion(**kwargs: object) -> None:
        # The real runner enforces the timeout; this asserts the configured
        # value reaches the process boundary.
        assert kwargs["timeout_seconds"] == 1.0
        raise ConversionFailed("PROCESSING_TIMEOUT", "timed out", transient=True)

    monkeypatch.setattr(worker_main, "run_conversion", slow_conversion)
    run_job(slow, str(job["id"]))

    detail = slow.get(f"/api/v1/jobs/{job['id']}").json()
    assert detail["status"] == "queued"
    assert detail["error"]["code"] == "PROCESSING_TIMEOUT"
