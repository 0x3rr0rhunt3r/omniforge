"""Database queries used by the API, the worker and the sweeper.

All session-scoped reads filter by ``session_id`` in SQL: ownership is never
checked after the fact in Python. Callers own the transaction; nothing here
commits.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Asset, BrowserSession, Job, JobEvent, Upload
from app.domain import state as job_state


def utcnow() -> datetime:
    return datetime.now(UTC)


# --------------------------------------------------------------------- sessions


async def create_session(
    db: AsyncSession, *, quota_bytes: int, ip_hash: str | None
) -> BrowserSession:
    session = BrowserSession(quota_bytes=quota_bytes, used_bytes=0, ip_hash=ip_hash)
    db.add(session)
    await db.flush()
    return session


async def get_session(db: AsyncSession, session_id: uuid.UUID) -> BrowserSession | None:
    return await db.get(BrowserSession, session_id)


async def lock_session(db: AsyncSession, session_id: uuid.UUID) -> BrowserSession | None:
    result = await db.execute(
        select(BrowserSession).where(BrowserSession.id == session_id).with_for_update()
    )
    return result.scalar_one_or_none()


async def touch_session(db: AsyncSession, session_id: uuid.UUID) -> None:
    await db.execute(
        update(BrowserSession).where(BrowserSession.id == session_id).values(last_seen_at=utcnow())
    )


async def adjust_usage(db: AsyncSession, session_id: uuid.UUID, delta: int) -> None:
    if delta == 0:
        return
    await db.execute(
        update(BrowserSession)
        .where(BrowserSession.id == session_id)
        .values(used_bytes=func.greatest(0, BrowserSession.used_bytes + delta))
    )


async def recompute_usage(db: AsyncSession, session_id: uuid.UUID) -> int:
    total = await db.scalar(
        select(func.coalesce(func.sum(Asset.size_bytes), 0)).where(Asset.session_id == session_id)
    )
    value = int(total or 0)
    await db.execute(
        update(BrowserSession).where(BrowserSession.id == session_id).values(used_bytes=value)
    )
    return value


# ---------------------------------------------------------------------- uploads


async def create_upload(db: AsyncSession, upload: Upload) -> Upload:
    db.add(upload)
    await db.flush()
    return upload


async def get_upload(
    db: AsyncSession,
    session_id: uuid.UUID,
    upload_id: uuid.UUID,
    *,
    for_update: bool = False,
) -> Upload | None:
    statement = select(Upload).where(Upload.id == upload_id, Upload.session_id == session_id)
    if for_update:
        statement = statement.with_for_update()
    return (await db.execute(statement)).scalar_one_or_none()


async def count_uploads_since(db: AsyncSession, session_id: uuid.UUID, since: datetime) -> int:
    total = await db.scalar(
        select(func.count(Upload.id)).where(
            Upload.session_id == session_id, Upload.created_at >= since
        )
    )
    return int(total or 0)


async def sum_inflight_upload_bytes(db: AsyncSession, session_id: uuid.UUID) -> int:
    total = await db.scalar(
        select(func.coalesce(func.sum(Upload.declared_size), 0)).where(
            Upload.session_id == session_id,
            Upload.status.in_(("initiated", "uploading")),
        )
    )
    return int(total or 0)


async def mark_upload_completed(db: AsyncSession, upload: Upload, asset_id: uuid.UUID) -> None:
    upload.status = "completed"
    upload.asset_id = asset_id
    await db.flush()


async def touch_upload(db: AsyncSession, upload_id: uuid.UUID) -> None:
    await db.execute(update(Upload).where(Upload.id == upload_id).values(updated_at=utcnow()))


async def expired_uploads(db: AsyncSession, limit: int = 200) -> list[Upload]:
    statement = (
        select(Upload)
        .where(
            Upload.expires_at < utcnow(),
            Upload.status.in_(("initiated", "uploading", "failed")),
        )
        .order_by(Upload.expires_at)
        .limit(limit)
    )
    return list((await db.execute(statement)).scalars())


# ----------------------------------------------------------------------- assets


async def create_asset(db: AsyncSession, asset: Asset) -> Asset:
    db.add(asset)
    await db.flush()
    return asset


async def get_asset(
    db: AsyncSession,
    session_id: uuid.UUID,
    asset_id: uuid.UUID,
    *,
    for_update: bool = False,
) -> Asset | None:
    statement = select(Asset).where(Asset.id == asset_id, Asset.session_id == session_id)
    if for_update:
        statement = statement.with_for_update()
    return (await db.execute(statement)).scalar_one_or_none()


async def assets_for_job(db: AsyncSession, job_id: uuid.UUID) -> list[Asset]:
    statement = select(Asset).where(Asset.job_id == job_id).order_by(Asset.created_at)
    return list((await db.execute(statement)).scalars())


async def assets_by_ids(db: AsyncSession, asset_ids: list[uuid.UUID]) -> list[Asset]:
    if not asset_ids:
        return []
    statement = select(Asset).where(Asset.id.in_(asset_ids))
    return list((await db.execute(statement)).scalars())


async def outputs_for_jobs(db: AsyncSession, job_ids: list[uuid.UUID]) -> list[Asset]:
    if not job_ids:
        return []
    statement = select(Asset).where(Asset.job_id.in_(job_ids), Asset.role == "output")
    return list((await db.execute(statement)).scalars())


async def count_jobs_for_asset(
    db: AsyncSession, asset_id: uuid.UUID, *, exclude_job_id: uuid.UUID | None = None
) -> int:
    statement = select(func.count(Job.id)).where(Job.input_asset_id == asset_id)
    if exclude_job_id is not None:
        statement = statement.where(Job.id != exclude_job_id)
    return int((await db.scalar(statement)) or 0)


async def active_job_for_asset(db: AsyncSession, asset_id: uuid.UUID) -> uuid.UUID | None:
    statement = (
        select(Job.id)
        .where(
            Job.input_asset_id == asset_id,
            Job.status.in_(job_state.ACTIVE_STATUSES),
        )
        .limit(1)
    )
    return (await db.execute(statement)).scalar_one_or_none()


async def output_asset_for_job(db: AsyncSession, job_id: uuid.UUID) -> Asset | None:
    statement = (
        select(Asset)
        .where(Asset.job_id == job_id, Asset.role == "output")
        .order_by(Asset.created_at.desc())
        .limit(1)
    )
    return (await db.execute(statement)).scalar_one_or_none()


async def expired_assets(db: AsyncSession, limit: int = 200) -> list[Asset]:
    """Assets past their TTL that are not referenced by an active job."""
    active_input = (
        select(Job.id)
        .where(Job.input_asset_id == Asset.id, Job.status.in_(job_state.ACTIVE_STATUSES))
        .exists()
    )
    finished_job = (
        select(Job.id)
        .where(Job.id == Asset.job_id, Job.status.in_(job_state.TERMINAL_STATUSES))
        .exists()
    )
    statement = (
        select(Asset)
        .where(
            Asset.expires_at.is_not(None),
            Asset.expires_at < utcnow(),
            ~active_input,
            or_(Asset.job_id.is_(None), finished_job),
        )
        .order_by(Asset.expires_at)
        .limit(limit)
    )
    return list((await db.execute(statement)).scalars())


# ------------------------------------------------------------------------- jobs


async def create_job(db: AsyncSession, job: Job) -> Job:
    db.add(job)
    await db.flush()
    return job


async def get_job(
    db: AsyncSession, session_id: uuid.UUID, job_id: uuid.UUID, *, for_update: bool = False
) -> Job | None:
    statement = select(Job).where(Job.id == job_id, Job.session_id == session_id)
    if for_update:
        statement = statement.with_for_update()
    return (await db.execute(statement)).scalar_one_or_none()


async def get_job_any_session(
    db: AsyncSession, job_id: uuid.UUID, *, for_update: bool = False
) -> Job | None:
    """Worker-only lookup: the worker acts on behalf of the queued job."""
    statement = select(Job).where(Job.id == job_id)
    if for_update:
        statement = statement.with_for_update(skip_locked=True)
    return (await db.execute(statement)).scalar_one_or_none()


async def list_jobs(
    db: AsyncSession,
    session_id: uuid.UUID,
    *,
    status: str | None,
    category: str | None,
    cursor: tuple[datetime, uuid.UUID] | None,
    limit: int,
) -> list[Job]:
    statement = select(Job).where(Job.session_id == session_id)
    if status:
        statement = statement.where(Job.status == status)
    if category:
        statement = statement.where(Job.category == category)
    if cursor is not None:
        created_at, job_id = cursor
        statement = statement.where(
            or_(
                Job.created_at < created_at,
                (Job.created_at == created_at) & (Job.id < job_id),
            )
        )
    statement = statement.order_by(Job.created_at.desc(), Job.id.desc()).limit(limit)
    return list((await db.execute(statement)).scalars())


async def count_active_jobs(db: AsyncSession, session_id: uuid.UUID) -> int:
    total = await db.scalar(
        select(func.count(Job.id)).where(
            Job.session_id == session_id, Job.status.in_(job_state.ACTIVE_STATUSES)
        )
    )
    return int(total or 0)


async def count_jobs_since(db: AsyncSession, session_id: uuid.UUID, since: datetime) -> int:
    total = await db.scalar(
        select(func.count(Job.id)).where(Job.session_id == session_id, Job.created_at >= since)
    )
    return int(total or 0)


async def count_queued(db: AsyncSession) -> int:
    total = await db.scalar(select(func.count(Job.id)).where(Job.status == "queued"))
    return int(total or 0)


async def active_jobs_for_session(db: AsyncSession, session_id: uuid.UUID) -> list[Job]:
    statement = (
        select(Job)
        .where(Job.session_id == session_id, Job.status.in_(job_state.ACTIVE_STATUSES))
        .order_by(Job.created_at)
    )
    return list((await db.execute(statement)).scalars())


async def add_event(
    db: AsyncSession,
    job_id: uuid.UUID,
    *,
    level: str,
    message: str,
    code: str | None = None,
    progress: int | None = None,
) -> None:
    db.add(
        JobEvent(
            job_id=job_id,
            level=level,
            message=message[:500],
            code=code,
            progress=progress,
        )
    )
    await db.flush()


async def list_events(db: AsyncSession, job_id: uuid.UUID, limit: int = 200) -> list[JobEvent]:
    statement = select(JobEvent).where(JobEvent.job_id == job_id).order_by(JobEvent.id).limit(limit)
    return list((await db.execute(statement)).scalars())


async def delete_job_row(db: AsyncSession, job_id: uuid.UUID) -> None:
    await db.execute(delete(Job).where(Job.id == job_id))


async def requeue_stale(
    db: AsyncSession, *, older_than: datetime, limit: int = 100
) -> list[uuid.UUID]:
    """Return queued jobs that were created before ``older_than`` and are not in arq.

    arq job ids are deterministic (``convert:<uuid>``), so re-enqueuing is
    idempotent. The caller checks the queue before enqueueing.
    """
    statement = (
        select(Job.id)
        .where(Job.status == "queued", Job.created_at < older_than)
        .order_by(Job.created_at)
        .limit(limit)
    )
    return [row for row in (await db.execute(statement)).scalars()]


async def terminal_jobs_past_ttl(db: AsyncSession, limit: int = 100) -> list[Job]:
    statement = (
        select(Job)
        .where(
            Job.expires_at.is_not(None),
            Job.expires_at < utcnow(),
            Job.status.in_(job_state.TERMINAL_STATUSES),
        )
        .order_by(Job.expires_at)
        .limit(limit)
    )
    return list((await db.execute(statement)).scalars())


async def update_job_fields(db: AsyncSession, job_id: uuid.UUID, **values: Any) -> None:
    await db.execute(update(Job).where(Job.id == job_id).values(**values))


def default_expiry(ttl_seconds: int) -> datetime:
    return utcnow() + timedelta(seconds=ttl_seconds)
