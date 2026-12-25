"""Resumable chunked uploads.

Flow: ``init`` reserves quota and returns the chunking plan, ``PUT`` streams
each part to disk under a UUID-derived key, ``complete`` concatenates, sniffs,
fully decodes, and only then creates an asset row.

Nothing trusts the client: the declared size is enforced, each chunk is counted
while streaming, and the content is parsed with the decoder the capability
document advertises. Rejections delete the bytes they created.
"""

from __future__ import annotations

import functools
import math
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

import anyio
from fastapi import APIRouter, Depends, Request, status
from fastapi import Path as PathParam
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import serializers
from app.api.deps import (
    SessionContext,
    get_app_settings,
    get_capabilities,
    get_db,
    get_storage,
    require_csrf,
    require_session,
)
from app.core.capabilities import CapabilityDocument
from app.core.config import Settings
from app.core.errors import AppError, ConversionFailed, StorageUnavailable
from app.core.logging import get_logger
from app.db import repo
from app.db.models import Asset, Upload
from app.domain.filenames import sanitize_filename
from app.media.av_probe import probe_av
from app.media.image_ops import probe_image
from app.media.sniff import HEADER_BYTES, sniff_bytes
from app.schemas.uploads import (
    UploadCompleteResponse,
    UploadInitRequest,
    UploadInitResponse,
    UploadLimits,
    UploadPartResponse,
    UploadStatusResponse,
)
from app.storage.local import LocalStorage, StorageFull

logger = get_logger(__name__)

router = APIRouter(prefix="/uploads", tags=["uploads"])

_HOUR = timedelta(hours=1)


def _require_uploads_enabled(document: CapabilityDocument) -> int:
    max_bytes = document.max_upload_bytes()
    if max_bytes <= 0:
        raise AppError(
            "FILE_TYPE_REJECTED",
            "This instance does not accept uploads yet.",
            status_code=415,
        )
    return max_bytes


def _expired(upload: Upload) -> bool:
    return upload.expires_at < repo.utcnow()


def _reject_code(exc: ConversionFailed) -> AppError:
    if exc.code == "FILE_TOO_LARGE":
        return AppError(
            "FILE_TOO_LARGE",
            "The media exceeds this instance's duration or pixel limit.",
            status_code=413,
            field="file",
        )
    return AppError(
        "FILE_TYPE_REJECTED",
        "The uploaded file is not valid media in a supported format.",
        status_code=415,
        field="file",
    )


@router.post(
    "/init",
    response_model=UploadInitResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Begin a resumable upload",
)
async def init_upload(
    payload: UploadInitRequest,
    request: Request,
    context: SessionContext = Depends(require_csrf),
    database: AsyncSession = Depends(get_db),
    document: CapabilityDocument = Depends(get_capabilities),
    storage: LocalStorage = Depends(get_storage),
    settings: Settings = Depends(get_app_settings),
) -> UploadInitResponse:
    del request
    session_row = context.session
    max_bytes = _require_uploads_enabled(document)

    if payload.size_bytes > max_bytes:
        raise AppError(
            "FILE_TOO_LARGE",
            f"The declared size exceeds the {max_bytes} byte limit.",
            status_code=413,
            field="size_bytes",
        )

    recent = await repo.count_uploads_since(database, session_row.id, repo.utcnow() - _HOUR)
    if recent >= document.limits.uploads_per_hour:
        raise AppError(
            "RATE_LIMITED",
            "Too many uploads in the last hour. Retry later.",
            status_code=429,
            headers={"Retry-After": "3600"},
        )

    inflight = await repo.sum_inflight_upload_bytes(database, session_row.id)
    if session_row.used_bytes + inflight + payload.size_bytes > session_row.quota_bytes:
        raise AppError(
            "INSUFFICIENT_STORAGE",
            "This upload would exceed the session storage quota.",
            status_code=507,
        )

    try:
        storage.ensure_capacity(payload.size_bytes)
    except StorageFull as exc:
        raise AppError(
            "INSUFFICIENT_STORAGE",
            "The server does not have enough free disk space for this upload.",
            status_code=507,
        ) from exc
    except OSError as exc:
        raise StorageUnavailable("storage capacity check failed") from exc

    chunk_size = document.limits.chunk_size_bytes
    parts = max(1, math.ceil(payload.size_bytes / chunk_size))
    if parts > settings.max_chunks_per_upload:
        raise AppError(
            "FILE_TOO_LARGE",
            "The upload would require too many chunks.",
            status_code=413,
            field="size_bytes",
        )

    upload = Upload(
        id=uuid.uuid4(),
        session_id=session_row.id,
        original_filename=sanitize_filename(payload.filename),
        declared_mime=payload.declared_mime,
        declared_size=payload.size_bytes,
        max_bytes=max_bytes,
        chunk_size=chunk_size,
        parts_total=parts,
        received_parts=[],
        received_bytes=0,
        status="initiated",
        created_at=repo.utcnow(),
        updated_at=repo.utcnow(),
        expires_at=repo.utcnow() + timedelta(seconds=settings.upload_ttl_seconds),
    )
    await repo.create_upload(database, upload)
    await database.commit()

    logger.info(
        "upload_initiated",
        extra={
            "upload_id": str(upload.id),
            "declared_bytes": payload.size_bytes,
            "parts": parts,
        },
    )

    return UploadInitResponse(
        upload_id=upload.id,
        chunk_size=chunk_size,
        parts=parts,
        expires_at=upload.expires_at,
        limits=UploadLimits(max_bytes=max_bytes, chunk_size=chunk_size),
    )


async def _load_upload(
    database: AsyncSession, session_id: uuid.UUID, upload_id: uuid.UUID
) -> Upload:
    upload = await repo.get_upload(database, session_id, upload_id)
    if upload is None:
        raise AppError("NOT_FOUND", "Upload not found.", status_code=404)
    return upload


async def _discard_content(
    database: AsyncSession, storage: LocalStorage, upload: Upload, dest_key: str
) -> None:
    """Delete the assembled blob and every part of a content-rejected upload.

    Content rejections are terminal (the bytes cannot become valid by retrying),
    so holding the parts until the TTL would only waste disk. Transient failures
    keep the parts so that a retry can still succeed.
    """
    storage.delete(dest_key)
    try:
        await anyio.to_thread.run_sync(
            storage.delete_prefix, storage.upload_prefix(upload.session_id, upload.id)
        )
    except OSError:  # pragma: no cover - the sweeper removes leftovers anyway
        logger.warning("upload_parts_cleanup_failed", extra={"upload_id": str(upload.id)})
    upload.status = "failed"
    await database.commit()


@router.put(
    "/{upload_id}/parts/{index}",
    response_model=UploadPartResponse,
    summary="Upload one chunk (idempotent)",
)
async def upload_part(
    request: Request,
    upload_id: uuid.UUID,
    index: int = PathParam(ge=0),
    context: SessionContext = Depends(require_csrf),
    database: AsyncSession = Depends(get_db),
    storage: LocalStorage = Depends(get_storage),
) -> UploadPartResponse:
    upload = await _load_upload(database, context.session.id, upload_id)

    if upload.status == "completed":
        raise AppError("CONFLICT", "This upload is already complete.", status_code=409)
    if upload.status in {"expired", "failed"} or _expired(upload):
        if upload.status != "expired":
            upload.status = "expired"
            await database.commit()
        raise AppError("GONE", "This upload has expired. Start a new one.", status_code=410)

    if index >= upload.parts_total:
        raise AppError(
            "VALIDATION_ERROR",
            f"Part index must be below {upload.parts_total}.",
            status_code=422,
            field="index",
        )

    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            declared_length = int(content_length)
        except ValueError as exc:
            raise AppError("VALIDATION_ERROR", "Invalid Content-Length.", status_code=422) from exc
        if declared_length > upload.chunk_size:
            raise AppError(
                "FILE_TOO_LARGE",
                f"A chunk may not exceed {upload.chunk_size} bytes.",
                status_code=413,
            )

    key = storage.part_key(upload.session_id, upload.id, index)
    writer = storage.open_part(key)
    try:
        async for chunk in request.stream():
            if not chunk:
                continue
            if writer.size + len(chunk) > upload.chunk_size:
                raise AppError(
                    "FILE_TOO_LARGE",
                    f"A chunk may not exceed {upload.chunk_size} bytes.",
                    status_code=413,
                )
            writer.write(chunk)
        if writer.size == 0:
            raise AppError("VALIDATION_ERROR", "A chunk may not be empty.", status_code=422)
        writer.commit()
    except AppError:
        writer.abort()
        raise
    except OSError as exc:
        writer.abort()
        raise StorageUnavailable("writing an upload chunk failed") from exc
    except BaseException:
        writer.abort()
        raise

    parts = storage.received_parts(upload.session_id, upload.id, upload.parts_total)
    received_bytes = sum(storage.part_size(upload.session_id, upload.id, part) for part in parts)
    upload.received_parts = parts
    upload.received_bytes = received_bytes
    if upload.status == "initiated":
        upload.status = "uploading"
    await database.commit()

    return UploadPartResponse(
        upload_id=upload.id,
        index=index,
        received_bytes=received_bytes,
        parts_received=parts,
        parts_total=upload.parts_total,
    )


@router.get(
    "/{upload_id}",
    response_model=UploadStatusResponse,
    summary="Upload status (used for resume)",
)
async def upload_status(
    upload_id: uuid.UUID,
    context: SessionContext = Depends(require_session),
    database: AsyncSession = Depends(get_db),
    storage: LocalStorage = Depends(get_storage),
) -> UploadStatusResponse:
    upload = await _load_upload(database, context.session.id, upload_id)
    if upload.status == "completed":
        parts = upload.received_parts or []
    else:
        parts = storage.received_parts(upload.session_id, upload.id, upload.parts_total)

    return UploadStatusResponse(
        upload_id=upload.id,
        status=upload.status,  # type: ignore[arg-type]
        filename=upload.original_filename,
        chunk_size=upload.chunk_size,
        parts_total=upload.parts_total,
        parts_received=parts,
        received_bytes=upload.received_bytes,
        expires_at=upload.expires_at,
        asset_id=upload.asset_id,
    )


@router.post(
    "/{upload_id}/complete",
    response_model=UploadCompleteResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Assemble and validate the upload",
)
async def complete_upload(
    upload_id: uuid.UUID,
    context: SessionContext = Depends(require_csrf),
    database: AsyncSession = Depends(get_db),
    document: CapabilityDocument = Depends(get_capabilities),
    storage: LocalStorage = Depends(get_storage),
) -> UploadCompleteResponse:
    session_row = context.session
    upload = await _load_upload(database, session_row.id, upload_id)

    if upload.status == "completed" and upload.asset_id is not None:
        existing = await repo.get_asset(database, session_row.id, upload.asset_id)
        if existing is not None:
            probe = existing.probe_json or {}
            return UploadCompleteResponse(
                asset=serializers.asset_summary(existing),
                detected_format=str(probe.get("format_id", "")),
                mime=existing.detected_mime,
            )

    if upload.status in {"expired", "failed"} or _expired(upload):
        upload.status = "expired"
        await database.commit()
        raise AppError("GONE", "This upload has expired. Start a new one.", status_code=410)

    received = storage.received_parts(session_row.id, upload.id, upload.parts_total)
    if len(received) != upload.parts_total:
        missing = next(
            (index for index in range(upload.parts_total) if index not in set(received)),
            None,
        )
        raise AppError(
            "CONFLICT",
            f"The upload is incomplete. Resume at part {missing if missing is not None else 0}.",
            status_code=409,
            field="parts",
        )

    asset_id = uuid.uuid4()
    dest_key = storage.asset_key(session_row.id, "input", asset_id)
    part_keys = [
        storage.part_key(session_row.id, upload.id, index) for index in range(upload.parts_total)
    ]

    try:
        size_bytes, sha256 = await anyio.to_thread.run_sync(
            functools.partial(storage.assemble, part_keys, dest_key, max_bytes=upload.max_bytes)
        )
    except StorageFull as exc:
        storage.delete(dest_key)
        raise AppError(
            "FILE_TOO_LARGE",
            "The assembled upload exceeds the size limit.",
            status_code=413,
        ) from exc
    except OSError as exc:
        storage.delete(dest_key)
        raise StorageUnavailable("assembling the upload failed") from exc

    if size_bytes > upload.declared_size:
        await _discard_content(database, storage, upload, dest_key)
        raise AppError(
            "FILE_TOO_LARGE",
            "The uploaded bytes exceed the declared size.",
            status_code=413,
        )

    path = storage.path_for(dest_key)
    header = await anyio.to_thread.run_sync(_read_header, path)
    sniffed = sniff_bytes(header)
    if sniffed is None:
        await _discard_content(database, storage, upload, dest_key)
        raise AppError(
            "FILE_TYPE_REJECTED",
            "The file content is not a supported image, audio or video format.",
            status_code=415,
            field="file",
        )

    category = document.category_of(sniffed.format_id)
    format_info = document.format_of(sniffed.format_id)
    if (
        category is None
        or format_info is None
        or not category.available
        or not format_info.available
    ):
        await _discard_content(database, storage, upload, dest_key)
        raise AppError(
            "FILE_TYPE_REJECTED",
            "This format is not enabled on this instance.",
            status_code=415,
            field="file",
        )

    category_limit = document.limits.max_upload_bytes.get(category.id)
    if category_limit is not None and size_bytes > category_limit:
        await _discard_content(database, storage, upload, dest_key)
        raise AppError(
            "FILE_TOO_LARGE",
            f"The file exceeds the {category_limit} byte limit for this category.",
            status_code=413,
        )

    media_probe: Any
    try:
        if category.id == "image":
            media_probe = await anyio.to_thread.run_sync(
                functools.partial(
                    probe_image,
                    path,
                    max_pixels=document.limits.max_image_pixels,
                    expected_format=sniffed.format_id,
                    corrupt_code="FILE_TYPE_REJECTED",
                )
            )
        else:
            media_probe = await anyio.to_thread.run_sync(
                functools.partial(
                    probe_av,
                    path,
                    expected_format=sniffed.format_id,
                    max_duration_seconds=(
                        document.limits.max_video_duration_seconds
                        if category.id == "video"
                        else None
                    ),
                    corrupt_code="FILE_TYPE_REJECTED",
                )
            )
    except ConversionFailed as exc:
        await _discard_content(database, storage, upload, dest_key)
        raise _reject_code(exc) from exc
    except OSError as exc:
        storage.delete(dest_key)
        raise StorageUnavailable("probing the upload failed") from exc

    locked = await repo.lock_session(database, session_row.id)
    if locked is None:
        storage.delete(dest_key)
        raise AppError("NOT_FOUND", "Session not found.", status_code=404)
    if locked.used_bytes + size_bytes > locked.quota_bytes:
        storage.delete(dest_key)
        raise AppError(
            "INSUFFICIENT_STORAGE",
            "This upload would exceed the session storage quota.",
            status_code=507,
        )

    asset = Asset(
        id=asset_id,
        session_id=session_row.id,
        job_id=None,
        role="input",
        storage_key=dest_key,
        original_filename=upload.original_filename,
        detected_mime=sniffed.mime,
        size_bytes=size_bytes,
        sha256=sha256,
        probe_json=media_probe.as_dict(),
        created_at=repo.utcnow(),
        expires_at=repo.default_expiry(document.limits.output_ttl_seconds),
    )
    try:
        await repo.create_asset(database, asset)
        await repo.adjust_usage(database, session_row.id, size_bytes)
        await repo.mark_upload_completed(database, upload, asset.id)
        await database.commit()
    except BaseException:
        storage.delete(dest_key)
        raise

    try:
        await anyio.to_thread.run_sync(
            storage.delete_prefix, storage.upload_prefix(session_row.id, upload.id)
        )
    except OSError:  # pragma: no cover - the sweeper removes leftovers anyway
        logger.warning("upload_parts_cleanup_failed", extra={"upload_id": str(upload.id)})

    logger.info(
        "upload_completed",
        extra={
            "upload_id": str(upload.id),
            "asset_id": str(asset.id),
            "bytes": size_bytes,
            "format": sniffed.format_id,
        },
    )

    return UploadCompleteResponse(
        asset=serializers.asset_summary(asset),
        detected_format=sniffed.format_id,
        mime=sniffed.mime,
    )


def _read_header(path: Path) -> bytes:
    with path.open("rb") as handle:
        return handle.read(HEADER_BYTES)
