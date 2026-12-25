"""Worker entry point: arq task, retries, cancellation and housekeeping."""

from __future__ import annotations

import asyncio
import os
import socket
import uuid
from datetime import timedelta
from typing import Any, ClassVar

from arq import cron
from arq.connections import RedisSettings
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.capabilities import CapabilityDocument, load_capabilities
from app.core.config import Settings, get_settings
from app.core.errors import AppError, ConversionFailed, QueueUnavailable
from app.core.logging import configure_logging, get_logger
from app.db import repo
from app.db import session as db_session
from app.db.models import Asset, Job
from app.domain.plans import build_plan
from app.domain.state import ensure_transition, should_auto_retry
from app.media.av_options import AVSettings
from app.media.av_probe import AVProbe, verify_av_output
from app.media.av_runner import run_av_conversion
from app.media.codecs import EXTENSION_BY_FORMAT, MIME_BY_FORMAT
from app.media.image_ops import ImageProbe, verify_output
from app.media.runner import ConversionCancelled, run_conversion
from app.queue.arq_queue import ArqQueue
from app.storage.local import LocalStorage, UnsafeStorageKey

logger = get_logger(__name__)

WORKER_ID = f"{socket.gethostname()}:{os.getpid()}"
_OUTPUT_TTL_SECONDS = 24 * 3600


async def _fail(
    database: AsyncSession,
    job: Job,
    *,
    code: str,
    message: str,
    transient: bool,
    queue: Any,
) -> None:
    job.error_code = code
    job.error_message = message[:500]
    job.worker_id = None

    if transient and should_auto_retry(code, job.attempts, job.max_attempts):
        job.status = "queued"
        job.progress = 0
        await repo.add_event(
            database,
            job.id,
            level="warning",
            code=code,
            message=f"Transient failure ({message}); retrying.",
            progress=0,
        )
        await database.commit()
        logger.warning(
            "job_retrying",
            extra={
                "job_id": str(job.id),
                "category": job.category,
                "code": code,
                "transient": True,
                "attempts": job.attempts,
                "worker_id": WORKER_ID,
            },
        )
        try:
            await queue.enqueue_convert(job.id)
        except QueueUnavailable:  # pragma: no cover - the reconcile cron retries it
            logger.warning(
                "retry_enqueue_failed",
                extra={"job_id": str(job.id), "worker_id": WORKER_ID},
            )
        return

    ensure_transition(job.status, "failed")
    job.status = "failed"
    job.finished_at = repo.utcnow()
    job.expires_at = repo.default_expiry(_OUTPUT_TTL_SECONDS)
    await repo.add_event(
        database, job.id, level="error", code=code, message=message, progress=job.progress
    )
    await database.commit()
    logger.error(
        "job_failed",
        extra={
            "job_id": str(job.id),
            "category": job.category,
            "code": code,
            "transient": transient,
            "attempts": job.attempts,
            "worker_id": WORKER_ID,
        },
    )


async def _cancel(
    database: AsyncSession,
    job: Job,
    *,
    storage: LocalStorage,
    work_key: str | None,
) -> None:
    if work_key:
        try:
            storage.delete(work_key)
        except (OSError, UnsafeStorageKey):  # pragma: no cover - cleanup is best effort
            pass
    ensure_transition(job.status, "canceled")
    job.status = "canceled"
    job.finished_at = repo.utcnow()
    job.expires_at = repo.default_expiry(_OUTPUT_TTL_SECONDS)
    job.worker_id = None
    await repo.add_event(
        database,
        job.id,
        level="info",
        code="CANCELED",
        message="Job canceled.",
        progress=job.progress,
    )
    await database.commit()


async def _cancel_requested(job_id: uuid.UUID) -> bool:
    engine = db_session.get_engine()
    async with AsyncSession(engine, expire_on_commit=False) as database:
        flag = await database.scalar(select(Job.cancel_requested_at).where(Job.id == job_id))
    return flag is not None


async def _watch_cancel(job_id: uuid.UUID, event: asyncio.Event) -> None:
    while not event.is_set():
        await asyncio.sleep(1)
        try:
            if await _cancel_requested(job_id):
                event.set()
                return
        except Exception:  # pragma: no cover - a DB blip must not kill the conversion
            logger.debug("cancel_poll_failed", extra={"job_id": str(job_id)})


async def _watch_progress(
    job_id: uuid.UUID,
    state: dict[str, int],
    *,
    interval: float = 1.0,
) -> None:
    """Persist the latest FFmpeg percentage without blocking the conversion.

    FFmpeg emits progress on stdout; the conversion loop writes the latest value
    into ``state``. A slow database must never back-pressure the media process,
    so this task samples the value and commits at most once per interval.
    """
    last = 20
    while True:
        await asyncio.sleep(interval)
        value = max(20, min(88, int(state.get("value", 20))))
        if value <= last:
            continue
        last = value
        try:
            engine = db_session.get_engine()
            async with AsyncSession(engine, expire_on_commit=False) as database:
                current = await repo.get_job_any_session(database, job_id)
                if current is None or current.status != "running":
                    return
                current.progress = value
                await repo.add_event(
                    database,
                    job_id,
                    level="info",
                    code="PROGRESS",
                    message=f"Conversion {value}% complete.",
                    progress=value,
                )
                await database.commit()
        except asyncio.CancelledError:
            raise
        except Exception:  # pragma: no cover - progress must not fail a healthy job
            logger.debug("progress_write_failed", extra={"job_id": str(job_id)})


def _probe_from_asset(asset: Asset) -> ImageProbe | AVProbe:
    payload = asset.probe_json or {}
    if str(payload.get("category", "")) in {"audio", "video"}:
        return AVProbe.from_dict(payload)
    try:
        return ImageProbe(
            format_id=str(payload["format_id"]),
            mime=str(payload["mime"]),
            width=int(payload["width"]),
            height=int(payload["height"]),
            mode=str(payload["mode"]),
            frames=int(payload.get("frames", 1)),
            animated=bool(payload.get("animated", False)),
            has_alpha=bool(payload.get("has_alpha", False)),
            bit_depth=int(payload.get("bit_depth", 8)),
            has_icc=bool(payload.get("has_icc", False)),
            orientation=payload.get("orientation"),  # type: ignore[arg-type]
        )
    except (KeyError, TypeError, ValueError) as exc:
        raise ConversionFailed("FILE_CORRUPT", "The stored file metadata is incomplete.") from exc


def _output_name(original: str, target: str) -> str:
    stem = original.rsplit(".", 1)[0] if "." in original else original
    return f"{stem[:100] or 'output'}{EXTENSION_BY_FORMAT.get(target, '')}"


async def execute_job(
    *,
    job_id: uuid.UUID,
    document: CapabilityDocument,
    storage: LocalStorage,
    queue: Any,
) -> None:
    """Run one conversion. Kept free of arq so it can be tested directly."""
    engine = db_session.get_engine()
    cancel_event = asyncio.Event()
    watcher: asyncio.Task[None] | None = None
    progress_task: asyncio.Task[None] | None = None
    progress_state = {"value": 20}

    async with AsyncSession(engine, expire_on_commit=False) as database:
        job = await repo.get_job_any_session(database, job_id, for_update=True)
        if job is None or job.status != "queued":
            return

        if job.cancel_requested_at is not None:
            await _cancel(database, job, storage=storage, work_key=None)
            return

        ensure_transition(job.status, "validating")
        job.status = "validating"
        job.started_at = repo.utcnow()
        job.worker_id = WORKER_ID
        job.attempts += 1
        job.progress = 5
        await repo.add_event(
            database,
            job.id,
            level="info",
            code="VALIDATING",
            message="Validating the input and the conversion plan.",
            progress=5,
        )
        await database.commit()

        asset = (
            await repo.get_asset(database, job.session_id, job.input_asset_id)
            if job.input_asset_id
            else None
        )
        if asset is None or asset.role != "input":
            await _fail(
                database,
                job,
                code="FILE_CORRUPT",
                message="The input file is missing.",
                transient=False,
                queue=queue,
            )
            return

        plan_payload = job.plan or {}
        source = plan_payload.get("source")
        target = plan_payload.get("target")
        preset = plan_payload.get("preset")
        if not all(isinstance(value, str) for value in (source, target, preset)):
            await _fail(
                database,
                job,
                code="UNSUPPORTED_CONVERSION",
                message="The stored plan is incomplete.",
                transient=False,
                queue=queue,
            )
            return

        try:
            plan = build_plan(
                document,
                source=str(source),
                target=str(target),
                preset_id=str(preset),
                preserve_metadata=bool(job.options.get("preserve_metadata", False)),
                probe=asset.probe_json,
            )
            save = plan.save
            if save is None:  # pragma: no cover - image plans always carry settings
                raise AppError("INTERNAL", "The conversion plan has no save settings.")
        except AppError as exc:
            await _fail(
                database,
                job,
                code="UNSUPPORTED_CONVERSION",
                message=exc.message,
                transient=False,
                queue=queue,
            )
            return

        try:
            if not storage.exists(asset.storage_key):
                raise ConversionFailed("FILE_CORRUPT", "The input file is missing.")
            source_path = storage.path_for(asset.storage_key)
        except ConversionFailed as exc:
            await _fail(
                database,
                job,
                code=exc.code,
                message=exc.message,
                transient=False,
                queue=queue,
            )
            return
        except (OSError, UnsafeStorageKey):
            await _fail(
                database,
                job,
                code="STORAGE_UNAVAILABLE",
                message="Storage is unavailable.",
                transient=True,
                queue=queue,
            )
            return

        ensure_transition(job.status, "running")
        job.status = "running"
        job.progress = 20
        await repo.add_event(
            database,
            job.id,
            level="info",
            code="RUNNING",
            message=f"Converting to {str(target).upper()}.",
            progress=20,
        )
        await database.commit()

    work_key = f"sessions/{job.session_id.hex}/work/{job.id.hex}-{uuid.uuid4().hex}.bin"
    work_path = storage.path_for(work_key)
    final_key: str | None = None
    try:
        work_path.parent.mkdir(parents=True, exist_ok=True)
        watcher = asyncio.create_task(_watch_cancel(job_id, cancel_event))
        if isinstance(save, AVSettings):
            source_probe = _probe_from_asset(asset)
            if not isinstance(source_probe, AVProbe):
                raise ConversionFailed("FILE_CORRUPT", "The stored media metadata is incomplete.")
            timeout = (
                document.limits.timeouts_seconds.audio
                if plan.category == "audio"
                else document.limits.timeouts_seconds.video
            )
            progress_task = asyncio.create_task(_watch_progress(job_id, progress_state))

            def _record_progress(percent: int) -> None:
                progress_state["value"] = max(progress_state["value"], percent)

            await run_av_conversion(
                src=source_path,
                dst=work_path,
                settings=save,
                duration_seconds=source_probe.duration_seconds,
                timeout_seconds=float(timeout),
                cancel_event=cancel_event,
                grace_seconds=float(get_settings().converter_timeout_grace_seconds),
                on_progress=_record_progress,
            )
        else:
            await run_conversion(
                src=source_path,
                dst=work_path,
                settings=save,
                max_pixels=document.limits.max_image_pixels,
                timeout_seconds=float(document.limits.timeouts_seconds.image),
                cancel_event=cancel_event,
                grace_seconds=float(get_settings().converter_timeout_grace_seconds),
            )
    except ConversionCancelled:
        async with AsyncSession(engine, expire_on_commit=False) as database:
            current = await repo.get_job_any_session(database, job_id, for_update=True)
            if current is not None:
                await _cancel(database, current, storage=storage, work_key=work_key)
        return
    except ConversionFailed as exc:
        storage.delete(work_key)
        async with AsyncSession(engine, expire_on_commit=False) as database:
            current = await repo.get_job_any_session(database, job_id)
            if current is not None:
                await _fail(
                    database,
                    current,
                    code=exc.code,
                    message=exc.message,
                    transient=exc.transient,
                    queue=queue,
                )
        return
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception(
            "conversion_crashed",
            extra={
                "job_id": str(job_id),
                "category": plan.category,
                "target": str(target),
                "code": "INTERNAL",
                "exc_type": type(exc).__name__,
                "worker_id": WORKER_ID,
            },
        )
        storage.delete(work_key)
        async with AsyncSession(engine, expire_on_commit=False) as database:
            current = await repo.get_job_any_session(database, job_id)
            if current is not None:
                await _fail(
                    database,
                    current,
                    code="INTERNAL",
                    message="The conversion stopped unexpectedly.",
                    transient=True,
                    queue=queue,
                )
        return
    finally:
        if watcher is not None:
            watcher.cancel()
            try:
                await watcher
            except asyncio.CancelledError:
                pass
        if progress_task is not None:
            progress_task.cancel()
            try:
                await progress_task
            except asyncio.CancelledError:
                pass

    async with AsyncSession(engine, expire_on_commit=False) as database:
        current = await repo.get_job_any_session(database, job_id)
        if current is None:
            storage.delete(work_key)
            return
        if current.cancel_requested_at is not None:
            await _cancel(database, current, storage=storage, work_key=work_key)
            return

        ensure_transition(current.status, "verifying")
        current.status = "verifying"
        current.progress = 90
        await repo.add_event(
            database,
            current.id,
            level="info",
            code="VERIFYING",
            message="Verifying the output.",
            progress=90,
        )
        await database.commit()

        output_probe: ImageProbe | AVProbe
        try:
            source_probe = _probe_from_asset(asset)
            if isinstance(save, AVSettings):
                if not isinstance(source_probe, AVProbe):
                    raise ConversionFailed(
                        "FILE_CORRUPT", "The stored media metadata is incomplete."
                    )
                output_probe = await asyncio.to_thread(
                    verify_av_output,
                    work_path,
                    source=source_probe,
                    source_path=source_path,
                    target=str(target),
                    target_category=plan.category,
                    copy_streams=plan.mode == "copy",
                    bit_exact_audio=(
                        plan.category == "audio" and plan.losslessness.value == "lossless"
                    ),
                    ffmpeg_path=get_settings().ffmpeg_path,
                )
            else:
                if not isinstance(source_probe, ImageProbe):
                    raise ConversionFailed(
                        "FILE_CORRUPT", "The stored image metadata is incomplete."
                    )
                output_probe = await asyncio.to_thread(
                    verify_output,
                    work_path,
                    source=source_probe,
                    target=str(target),
                    max_pixels=document.limits.max_image_pixels,
                )
            size_bytes = await asyncio.to_thread(lambda: work_path.stat().st_size)
            checksum = await asyncio.to_thread(storage.sha256, work_key)
        except ConversionFailed as exc:
            storage.delete(work_key)
            await _fail(
                database,
                current,
                code=exc.code,
                message=exc.message,
                transient=False,
                queue=queue,
            )
            return
        except (OSError, UnsafeStorageKey):
            storage.delete(work_key)
            await _fail(
                database,
                current,
                code="STORAGE_UNAVAILABLE",
                message="Storage is unavailable.",
                transient=True,
                queue=queue,
            )
            return

        locked = await repo.lock_session(database, current.session_id)
        if locked is None:
            storage.delete(work_key)
            await _fail(
                database,
                current,
                code="INTERNAL",
                message="The session no longer exists.",
                transient=False,
                queue=queue,
            )
            return
        if locked.used_bytes + size_bytes > locked.quota_bytes:
            storage.delete(work_key)
            await _fail(
                database,
                current,
                code="INSUFFICIENT_STORAGE",
                message="The output would exceed the session storage quota.",
                transient=False,
                queue=queue,
            )
            return

        output_id = uuid.uuid4()
        final_key = storage.asset_key(current.session_id, "output", output_id)
        try:
            await asyncio.to_thread(storage.promote, work_key, final_key)
        except (OSError, UnsafeStorageKey):
            storage.delete(work_key)
            await _fail(
                database,
                current,
                code="STORAGE_UNAVAILABLE",
                message="Storage is unavailable.",
                transient=True,
                queue=queue,
            )
            return

        output_asset = Asset(
            id=output_id,
            session_id=current.session_id,
            job_id=current.id,
            role="output",
            storage_key=final_key,
            original_filename=_output_name(asset.original_filename, str(target)),
            detected_mime=MIME_BY_FORMAT.get(str(target), "application/octet-stream"),
            size_bytes=size_bytes,
            sha256=checksum,
            probe_json=output_probe.as_dict(),
            created_at=repo.utcnow(),
            expires_at=repo.default_expiry(document.limits.output_ttl_seconds),
        )
        try:
            await repo.create_asset(database, output_asset)
            await repo.adjust_usage(database, current.session_id, size_bytes)
            ensure_transition(current.status, "succeeded")
            current.status = "succeeded"
            current.progress = 100
            current.finished_at = repo.utcnow()
            current.expires_at = repo.default_expiry(document.limits.output_ttl_seconds)
            current.error_code = None
            current.error_message = None
            await repo.add_event(
                database,
                current.id,
                level="info",
                code="SUCCEEDED",
                message="Conversion finished.",
                progress=100,
            )
            await database.commit()
        except BaseException:
            if final_key:
                storage.delete(final_key)
            raise

        logger.info(
            "job_succeeded",
            extra={
                "job_id": str(current.id),
                "bytes": size_bytes,
                "target": str(target),
                "attempts": current.attempts,
            },
        )


async def convert_image_job(ctx: dict[str, Any], job_id: str) -> None:
    await execute_job(
        job_id=uuid.UUID(job_id),
        document=ctx["capabilities"],
        storage=ctx["storage"],
        queue=ctx["queue"],
    )


async def sweep_expired(ctx: dict[str, Any]) -> None:
    storage: LocalStorage = ctx["storage"]
    engine = db_session.get_engine()
    touched: set[uuid.UUID] = set()

    async with AsyncSession(engine, expire_on_commit=False) as database:
        for upload in await repo.expired_uploads(database):
            try:
                storage.delete_prefix(storage.upload_prefix(upload.session_id, upload.id))
            except (OSError, UnsafeStorageKey):
                logger.warning("upload_parts_cleanup_failed", extra={"upload_id": str(upload.id)})
            upload.status = "expired"
            touched.add(upload.session_id)
        await database.commit()

        for asset in await repo.expired_assets(database):
            try:
                storage.delete(asset.storage_key)
            except (OSError, UnsafeStorageKey):
                continue
            await database.delete(asset)
            touched.add(asset.session_id)
        await database.commit()

        for job in await repo.terminal_jobs_past_ttl(database):
            outputs = [
                asset
                for asset in await repo.assets_for_job(database, job.id)
                if asset.role == "output"
            ]
            for asset in outputs:
                try:
                    storage.delete(asset.storage_key)
                except (OSError, UnsafeStorageKey):
                    continue
                await database.delete(asset)
            job.status = "expired"
            touched.add(job.session_id)
        await database.commit()

        for session_id in touched:
            await repo.recompute_usage(database, session_id)
        await database.commit()

    settings: Settings = ctx.get("settings") or get_settings()
    swept_files = await asyncio.to_thread(
        storage.sweep_stale_files, max_age_seconds=settings.work_file_ttl_seconds
    )

    if touched or swept_files:
        logger.info(
            "sweep_completed",
            extra={
                "sessions": len(touched),
                "swept_files": swept_files,
                "worker_id": WORKER_ID,
            },
        )


async def reconcile_queued(ctx: dict[str, Any]) -> None:
    """Re-enqueue jobs left queued while the broker was down."""
    queue: ArqQueue = ctx["queue"]
    engine = db_session.get_engine()
    async with AsyncSession(engine, expire_on_commit=False) as database:
        stale = await repo.requeue_stale(
            database, older_than=repo.utcnow() - timedelta(seconds=120)
        )
    for job_id in stale:
        try:
            await queue.enqueue_convert(job_id)
        except QueueUnavailable:
            return


async def startup(ctx: dict[str, Any]) -> None:
    settings = get_settings()
    configure_logging(settings)
    db_session.init_engine(settings)
    document = load_capabilities(settings)
    storage = LocalStorage(
        settings.storage_path, min_free_bytes=int(settings.min_free_disk_gib * (1024**3))
    )
    storage.ensure_ready()
    ctx.update(
        {
            "settings": settings,
            "capabilities": document,
            "storage": storage,
            "queue": ArqQueue(settings.redis_url, queue_name=settings.queue_name),
        }
    )
    logger.info("worker_started", extra={"worker_id": WORKER_ID})


async def shutdown(ctx: dict[str, Any]) -> None:
    queue = ctx.get("queue")
    if isinstance(queue, ArqQueue):
        await queue.close()
    await db_session.dispose_engine()
    logger.info("worker_stopped", extra={"worker_id": WORKER_ID})


class WorkerSettings:
    _settings: ClassVar[Settings] = get_settings()
    functions: ClassVar[list[Any]] = [convert_image_job]
    cron_jobs: ClassVar[list[Any]] = [
        cron(sweep_expired, minute={0, 10, 20, 30, 40, 50}, run_at_startup=True),
        cron(reconcile_queued, minute={5, 15, 25, 35, 45, 55}),
    ]
    on_startup = startup
    on_shutdown = shutdown
    max_jobs = _settings.worker_concurrency
    # Video jobs may run for 30 minutes. The converter also enforces its own
    # per-category timeout, so this is the outer safety net.
    job_timeout = 2400
    keep_result = 3600
    queue_name = _settings.queue_name
    redis_settings = RedisSettings.from_dsn(_settings.redis_url)
