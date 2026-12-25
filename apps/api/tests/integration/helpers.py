"""Shared helpers for integration tests (real HTTP + real PostgreSQL)."""

from __future__ import annotations

import functools
import io
import math
import struct
import uuid
import wave
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from PIL import Image


class RecordingQueue:
    """Queue double: records enqueues; can simulate a broker outage."""

    def __init__(self) -> None:
        self.enqueued: list[uuid.UUID] = []
        self.fail = False
        self.closed = False

    async def enqueue_convert(self, job_id: uuid.UUID) -> bool:
        if self.fail:
            from app.core.errors import QueueUnavailable

            raise QueueUnavailable("simulated outage")
        self.enqueued.append(job_id)
        return True

    async def close(self) -> None:
        self.closed = True


def auth_headers(client: TestClient) -> dict[str, str]:
    """Bootstrap (or read) the session and return the CSRF header."""
    response = client.get("/api/v1/session")
    assert response.status_code == 200, response.text
    return {"X-CSRF-Token": response.json()["csrf_token"]}


def csrf_token(client: TestClient) -> str:
    return auth_headers(client)["X-CSRF-Token"]


def png_bytes(
    size: tuple[int, int] = (48, 32),
    *,
    mode: str = "RGBA",
    colour: tuple[int, int, int, int] = (30, 120, 200, 255),
) -> bytes:
    image = Image.new(mode, size, colour)
    if size[0] >= 4 and size[1] >= 4:
        for y in range(size[1]):
            for x in range(size[0]):
                image.putpixel(
                    (x, y),
                    (
                        (x * 7) % 256,
                        (y * 11) % 256,
                        ((x + y) * 5) % 256,
                        colour[3] if mode == "RGBA" else 255,
                    )
                    if mode == "RGBA"
                    else ((x * 7) % 256, (y * 11) % 256, ((x + y) * 5) % 256),
                )
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def wav_bytes(*, seconds: float = 1.0, sample_rate: int = 44_100) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(sample_rate)
        frames = bytearray()
        for index in range(int(sample_rate * seconds)):
            sample = int(12_000 * math.sin(2 * math.pi * 440 * index / sample_rate))
            frames += struct.pack("<h", sample)
        fh.writeframes(bytes(frames))
    return buffer.getvalue()


def jpeg_bytes(size: tuple[int, int] = (40, 24)) -> bytes:
    image = Image.new("RGB", size, (200, 40, 60))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=90)
    return buffer.getvalue()


def init_upload(
    client: TestClient,
    data: bytes,
    *,
    filename: str = "image.png",
    mime: str = "image/png",
    size: int | None = None,
    headers: dict[str, str] | None = None,
) -> Any:
    return client.post(
        "/api/v1/uploads/init",
        json={
            "filename": filename,
            "size_bytes": len(data) if size is None else size,
            "declared_mime": mime,
        },
        headers=headers if headers is not None else auth_headers(client),
    )


def upload_bytes(
    client: TestClient,
    data: bytes,
    *,
    filename: str = "image.png",
    mime: str = "image/png",
) -> Any:
    headers = auth_headers(client)
    init = init_upload(client, data, filename=filename, mime=mime, headers=headers)
    assert init.status_code == 201, init.text
    plan = init.json()
    chunk_size = plan["chunk_size"]
    for index in range(plan["parts"]):
        chunk = data[index * chunk_size : (index + 1) * chunk_size]
        response = client.put(
            f"/api/v1/uploads/{plan['upload_id']}/parts/{index}",
            content=chunk,
            headers=headers,
        )
        assert response.status_code == 200, response.text
    complete = client.post(f"/api/v1/uploads/{plan['upload_id']}/complete", headers=headers)
    assert complete.status_code == 201, complete.text
    return complete.json()


def create_job(
    client: TestClient,
    asset_id: str,
    *,
    target: str = "webp",
    preset: str = "balanced",
    preserve_metadata: bool = False,
) -> Any:
    return client.post(
        "/api/v1/jobs",
        json={
            "input_asset_id": asset_id,
            "target_format": target,
            "preset": preset,
            "options": {"preserve_metadata": preserve_metadata},
        },
        headers=auth_headers(client),
    )


def run_in_app(client: TestClient, function: Callable[..., Awaitable[Any]], **kwargs: Any) -> Any:
    """Run an async worker function on the app's event loop."""
    assert client.portal is not None, "the TestClient context must be entered"
    return client.portal.call(functools.partial(function, **kwargs))


def run_job(client: TestClient, job_id: str) -> None:
    from app.worker.main import execute_job

    state = client.app.state  # type: ignore[attr-defined]
    run_in_app(
        client,
        execute_job,
        job_id=uuid.UUID(job_id),
        document=state.capabilities,
        storage=state.storage,
        queue=state.queue,
    )


def run_sweeper(client: TestClient) -> None:
    from app.worker.main import sweep_expired

    state = client.app.state  # type: ignore[attr-defined]
    run_in_app(client, sweep_expired, ctx={"storage": state.storage})


def run_reconcile(client: TestClient) -> None:
    from app.worker.main import reconcile_queued

    state = client.app.state  # type: ignore[attr-defined]
    run_in_app(client, reconcile_queued, ctx={"queue": state.queue})


def storage_files(root: Path) -> list[Path]:
    if not root.exists():
        return []
    return [path for path in root.rglob("*") if path.is_file()]
