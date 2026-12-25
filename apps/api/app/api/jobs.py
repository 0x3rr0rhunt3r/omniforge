"""Conversion job endpoints.

A job is accepted only after the capability document has produced a plan, so
the response already contains the losslessness class and every warning. Queue
failures never lose the job: it stays ``queued`` and the response says the
queue was unavailable.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import time
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timedelta

import anyio
from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import FileResponse, Response, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import serializers
from app.api.deps import (
    SessionContext,
    get_capabilities,
    get_db,
    get_queue,
    get_storage,
    require_csrf,
    require_session,
)
from app.core.capabilities import CapabilityDocument
from app.core.errors import AppError, QueueUnavailable
from app.core.logging import get_logger
from app.db import repo
from app.db import session as db_session
from app.db.models import Asset, Job
from app.domain.filenames import content_disposition
from app.domain.plans import build_plan
from app.domain.state import ACTIVE_STATUSES, is_retryable
from app.queue.base import JobQueue
from app.schemas.jobs import (
    JobCreateRequest,
    JobEventResponse,
    JobEventsResponse,
    JobListResponse,
    JobResponse,
)
from app.storage.local import LocalStorage

logger = get_logger(__name__)

router = APIRouter(prefix="/jobs", tags=["jobs"])

_DAY = timedelta(days=1)
_SSE_MAX_SECONDS = 300


def _encode_cursor(job: Job) -> str:
    payload = f"{job.created_at.isoformat()}|{job.id}"
    return base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii").rstrip("=")


def _decode_cursor(raw: str) -> tuple[datetime, uuid.UUID]:
    try:
        padded = raw + "=" * (-len(raw) % 4)
        decoded = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        timestamp, _, job_id = decoded.partition("|")
        return datetime.fromisoformat(timestamp), uuid.UUID(job_id)
    except (ValueError, binascii.Error, UnicodeDecodeError) as exc:
        raise AppError(
            "VALIDATION_ERROR", "Invalid pagination cursor.", status_code=422, field="cursor"
        ) from exc


async def _job_bundle(database: AsyncSession, job: Job) -> tuple[Asset | None, Asset | None]:
    input_asset = (
        await repo.get_asset(database, job.session_id, job.input_asset_id)
        if job.input_asset_id
        else None
    )
    output_asset = await repo.output_asset_for_job(database, job.id)
    return input_asset, output_asset


async def _load_job(
    database: AsyncSession,
    context: SessionContext,
    job_id: uuid.UUID,
    *,
    for_update: bool = False,
) -> Job:
    job = await repo.get_job(database, context.session.id, job_id, for_update=for_update)
    if job is None:
        raise AppError("NOT_FOUND", "Job not found.", status_code=404)
    return job


async def _enqueue(queue: JobQueue, job_id: uuid.UUID) -> list[str]:
    try:
        await queue.enqueue_convert(job_id)
    except QueueUnavailable:
        logger.warning("job_queue_unavailable", extra={"job_id": str(job_id)})
        return [
            "The job queue is unreachable. The job is saved and can be retried once "
            "the queue is back."
        ]
    return []


@router.post(
    "",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Create a conversion job",
)
async def create_job(
    payload: JobCreateRequest,
    context: SessionContext = Depends(require_csrf),
    database: AsyncSession = Depends(get_db),
    document: CapabilityDocument = Depends(get_capabilities),
    queue: JobQueue = Depends(get_queue),
) -> JobResponse:
    session_row = context.session
    limits = document.limits

    daily = await repo.count_jobs_since(database, session_row.id, repo.utcnow() - _DAY)
    if daily >= limits.session_jobs_per_day:
        raise AppError(
            "RATE_LIMITED",
            "The daily job limit for this session has been reached.",
            status_code=429,
            headers={"Retry-After": "3600"},
        )
    active = await repo.count_active_jobs(database, session_row.id)
    if active >= limits.concurrent_jobs_per_session:
        raise AppError(
            "RATE_LIMITED",
            "Too many jobs are already queued or running for this session.",
            status_code=429,
            headers={"Retry-After": "15"},
        )
    if await repo.count_queued(database) >= limits.global_queue_depth:
        raise AppError(
            "RATE_LIMITED",
            "The queue is full. Retry shortly.",
            status_code=429,
            headers={"Retry-After": "30"},
        )

    asset = await repo.get_asset(database, session_row.id, payload.input_asset_id)
    if asset is None or asset.role != "input":
        raise AppError(
            "NOT_FOUND", "Input file not found.", status_code=404, field="input_asset_id"
        )

    existing = await repo.active_job_for_asset(database, asset.id)
    if existing is not None:
        raise AppError(
            "CONFLICT",
            "A job for this file is already queued or running.",
            status_code=409,
            field="input_asset_id",
        )

    probe = asset.probe_json or {}
    source_format = probe.get("format_id")
    if not isinstance(source_format, str) or not source_format:
        raise AppError(
            "CONFLICT",
            "This file has no detected format. Upload it again.",
            status_code=409,
            field="input_asset_id",
        )

    plan = build_plan(
        document,
        source=source_format,
        target=payload.target_format,
        preset_id=payload.preset,
        preserve_metadata=payload.options.preserve_metadata,
        probe=probe,
    )

    now = repo.utcnow()
    job = Job(
        id=uuid.uuid4(),
        session_id=session_row.id,
        kind="convert",
        category=plan.category,
        status="queued",
        target_format=payload.target_format,
        preset=payload.preset,
        options=payload.options.model_dump(),
        plan=plan.as_dict(),
        input_asset_id=asset.id,
        progress=0,
        attempts=0,
        max_attempts=3,
        created_at=now,
    )
    await repo.create_job(database, job)
    await repo.add_event(
        database,
        job.id,
        level="info",
        code="QUEUED",
        message="Job queued.",
        progress=0,
    )
    await database.commit()

    warnings = await _enqueue(queue, job.id)

    logger.info(
        "job_created",
        extra={
            "job_id": str(job.id),
            "category": plan.category,
            "target": payload.target_format,
            "preset": payload.preset,
        },
    )
    return serializers.job_response(job, input_asset=asset, output_asset=None, warnings=warnings)


@router.get("", response_model=JobListResponse, summary="List jobs for this session")
async def list_jobs(
    status_filter: str | None = Query(default=None, alias="status", max_length=16),
    category: str | None = Query(default=None, max_length=16),
    cursor: str | None = Query(default=None, max_length=512),
    limit: int = Query(default=25, ge=1, le=100),
    context: SessionContext = Depends(require_session),
    database: AsyncSession = Depends(get_db),
) -> JobListResponse:
    decoded = _decode_cursor(cursor) if cursor else None
    jobs = await repo.list_jobs(
        database,
        context.session.id,
        status=status_filter,
        category=category,
        cursor=decoded,
        limit=limit,
    )

    inputs = {
        asset.id: asset
        for asset in await repo.assets_by_ids(
            database, [job.input_asset_id for job in jobs if job.input_asset_id]
        )
    }
    outputs = {
        asset.job_id: asset
        for asset in await repo.outputs_for_jobs(database, [job.id for job in jobs])
        if asset.job_id is not None
    }

    items = [
        serializers.job_response(
            job,
            input_asset=inputs.get(job.input_asset_id) if job.input_asset_id else None,
            output_asset=outputs.get(job.id),
        )
        for job in jobs
    ]
    next_cursor = _encode_cursor(jobs[-1]) if len(jobs) == limit and jobs else None
    return JobListResponse(items=items, next_cursor=next_cursor)


@router.get("/stream", summary="SSE stream of this session's active jobs")
async def stream_jobs(
    request: Request,
    context: SessionContext = Depends(require_session),
) -> StreamingResponse:
    session_id = context.session.id
    engine = db_session.get_engine()

    async def event_source() -> AsyncIterator[str]:
        seen: dict[str, tuple[str, int]] = {}
        started = time.monotonic()
        tick = 0
        async with AsyncSession(engine, expire_on_commit=False) as database:
            while time.monotonic() - started < _SSE_MAX_SECONDS:
                jobs = await repo.active_jobs_for_session(database, session_id)
                emitted = False
                for job in jobs:
                    marker = (job.status, job.progress)
                    if seen.get(str(job.id)) != marker:
                        seen[str(job.id)] = marker
                        payload = {
                            "id": str(job.id),
                            "status": job.status,
                            "progress": job.progress,
                            "error_code": job.error_code,
                        }
                        yield f"event: job\ndata: {json.dumps(payload)}\n\n"
                        emitted = True
                if not emitted and tick % 15 == 0:
                    yield ": keepalive\n\n"
                tick += 1
                await asyncio.sleep(1)
        yield "event: end\ndata: {}\n\n"

    return StreamingResponse(
        event_source(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@router.get("/{job_id}", response_model=JobResponse, summary="Job detail")
async def get_job(
    job_id: uuid.UUID,
    context: SessionContext = Depends(require_session),
    database: AsyncSession = Depends(get_db),
) -> JobResponse:
    job = await _load_job(database, context, job_id)
    input_asset, output_asset = await _job_bundle(database, job)
    return serializers.job_response(job, input_asset=input_asset, output_asset=output_asset)


@router.get("/{job_id}/events", response_model=JobEventsResponse, summary="Job event log")
async def get_job_events(
    job_id: uuid.UUID,
    context: SessionContext = Depends(require_session),
    database: AsyncSession = Depends(get_db),
) -> JobEventsResponse:
    job = await _load_job(database, context, job_id)
    events = await repo.list_events(database, job.id)
    return JobEventsResponse(
        items=[
            JobEventResponse(
                id=event.id,
                ts=event.ts,
                level=event.level,
                code=event.code,
                message=event.message,
                progress=event.progress,
            )
            for event in events
        ]
    )


@router.post("/{job_id}/cancel", response_model=JobResponse, summary="Cancel a job")
async def cancel_job(
    job_id: uuid.UUID,
    context: SessionContext = Depends(require_csrf),
    database: AsyncSession = Depends(get_db),
    document: CapabilityDocument = Depends(get_capabilities),
) -> JobResponse:
    job = await _load_job(database, context, job_id, for_update=True)

    if job.status == "canceled":
        input_asset, output_asset = await _job_bundle(database, job)
        return serializers.job_response(job, input_asset=input_asset, output_asset=output_asset)
    if job.status not in ACTIVE_STATUSES:
        raise AppError(
            "CONFLICT",
            f"A {job.status} job cannot be canceled.",
            status_code=409,
        )

    now = repo.utcnow()
    if job.status == "queued":
        job.status = "canceled"
        job.finished_at = now
        job.expires_at = now + timedelta(seconds=document.limits.output_ttl_seconds)
        await repo.add_event(
            database, job.id, level="info", code="CANCELED", message="Job canceled.", progress=0
        )
        await database.commit()
    else:
        job.cancel_requested_at = now
        await repo.add_event(
            database,
            job.id,
            level="warning",
            code="CANCEL_REQUESTED",
            message="Cancellation requested; the worker will stop between phases.",
            progress=job.progress,
        )
        await database.commit()

    input_asset, output_asset = await _job_bundle(database, job)
    return serializers.job_response(job, input_asset=input_asset, output_asset=output_asset)


@router.post("/{job_id}/retry", response_model=JobResponse, summary="Retry a failed job")
async def retry_job(
    job_id: uuid.UUID,
    context: SessionContext = Depends(require_csrf),
    database: AsyncSession = Depends(get_db),
    queue: JobQueue = Depends(get_queue),
) -> JobResponse:
    job = await _load_job(database, context, job_id, for_update=True)

    if job.status not in {"failed", "queued"}:
        raise AppError(
            "CONFLICT",
            f"A {job.status} job cannot be retried.",
            status_code=409,
        )
    if job.status == "failed" and not is_retryable(job.error_code, job.attempts, job.max_attempts):
        raise AppError(
            "CONFLICT",
            "This failure is not transient. Adjust the request instead of retrying.",
            status_code=409,
        )

    if job.status == "failed":
        job.status = "queued"
        job.progress = 0
        job.error_code = None
        job.error_message = None
        job.finished_at = None
        job.expires_at = None
        job.cancel_requested_at = None
        job.worker_id = None
        await repo.add_event(
            database,
            job.id,
            level="info",
            code="REQUEUED",
            message="Job requeued by the user.",
            progress=0,
        )
        await database.commit()

    warnings = await _enqueue(queue, job.id)
    input_asset, output_asset = await _job_bundle(database, job)
    return serializers.job_response(
        job, input_asset=input_asset, output_asset=output_asset, warnings=warnings
    )


@router.get("/{job_id}/download", summary="Download a finished output")
async def download_job(
    job_id: uuid.UUID,
    context: SessionContext = Depends(require_session),
    database: AsyncSession = Depends(get_db),
    storage: LocalStorage = Depends(get_storage),
) -> FileResponse:
    job = await _load_job(database, context, job_id)
    if job.status != "succeeded":
        raise AppError(
            "CONFLICT",
            "Only a succeeded job has a downloadable output.",
            status_code=409,
        )
    output = await repo.output_asset_for_job(database, job.id)
    if output is None or not storage.exists(output.storage_key):
        raise AppError(
            "GONE",
            "The output is no longer available. Create the job again.",
            status_code=410,
        )

    return FileResponse(
        path=storage.path_for(output.storage_key),
        media_type=output.detected_mime,
        headers={
            "Content-Disposition": content_disposition(output.original_filename),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-store",
        },
    )


@router.delete(
    "/{job_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a finished job and its blobs",
)
async def delete_job(
    job_id: uuid.UUID,
    context: SessionContext = Depends(require_csrf),
    database: AsyncSession = Depends(get_db),
    storage: LocalStorage = Depends(get_storage),
) -> Response:
    job = await _load_job(database, context, job_id, for_update=True)
    if job.status in {"validating", "running", "verifying"}:
        raise AppError(
            "CONFLICT",
            "Cancel the job and wait for it to stop before deleting it.",
            status_code=409,
        )

    assets = await repo.assets_for_job(database, job.id)
    if (
        job.input_asset_id
        and await repo.count_jobs_for_asset(database, job.input_asset_id, exclude_job_id=job.id)
        == 0
    ):
        input_asset = await repo.get_asset(database, context.session.id, job.input_asset_id)
        if input_asset is not None:
            assets.append(input_asset)

    freed = 0
    for asset in assets:
        try:
            await anyio.to_thread.run_sync(storage.delete, asset.storage_key)
        except OSError:  # pragma: no cover - missing blobs are fine
            logger.warning("asset_blob_delete_failed", extra={"asset_id": str(asset.id)})
        await database.delete(asset)
        freed += asset.size_bytes

    await repo.delete_job_row(database, job.id)
    if freed:
        await repo.adjust_usage(database, context.session.id, -freed)
    await database.commit()

    return Response(status_code=status.HTTP_204_NO_CONTENT)


__all__ = ["router"]
