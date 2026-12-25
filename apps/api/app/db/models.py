"""Core tables: anonymous sessions, assets, jobs, job events.

Phase 1 creates the schema only — no upload or conversion endpoints exist yet.
Column types intentionally match the design in PLAN.md §7.1 so that the first
migration is the real baseline rather than a throwaway.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    SmallInteger,
    String,
    Text,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

JOB_KINDS = ("convert", "download", "archive", "probe")
JOB_CATEGORIES = ("image", "video", "audio", "document", "archive")
JOB_STATUSES = (
    "queued",
    "validating",
    "running",
    "verifying",
    "succeeded",
    "failed",
    "canceled",
    "expired",
)

UPLOAD_STATUSES = ("initiated", "uploading", "completed", "expired", "failed")


class BrowserSession(Base):
    """Anonymous, cookie-backed session. No accounts in the MVP."""

    __tablename__ = "sessions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    ip_hash: Mapped[str | None] = mapped_column(String(64))
    quota_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=5_368_709_120)
    used_bytes: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )

    __table_args__ = (
        CheckConstraint("used_bytes >= 0", name="ck_sessions_used_bytes_non_negative"),
    )


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False
    )
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    category: Mapped[str] = mapped_column(String(16), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")

    target_format: Mapped[str | None] = mapped_column(String(24))
    preset: Mapped[str | None] = mapped_column(String(24))
    options: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)

    #: Immutable plan shown to the user before work starts (PLAN.md §8.1).
    plan: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    input_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("assets.id", ondelete="SET NULL")
    )

    progress: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, default=3)

    worker_id: Mapped[str | None] = mapped_column(String(64))
    error_code: Mapped[str | None] = mapped_column(String(48))
    error_message: Mapped[str | None] = mapped_column(String(500))
    source_url: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint(f"kind IN {JOB_KINDS}", name="ck_jobs_kind"),
        CheckConstraint(f"category IN {JOB_CATEGORIES}", name="ck_jobs_category"),
        CheckConstraint(f"status IN {JOB_STATUSES}", name="ck_jobs_status"),
        CheckConstraint("progress >= 0 AND progress <= 100", name="ck_jobs_progress_range"),
        Index("ix_jobs_session_created", "session_id", "created_at"),
        Index("ix_jobs_status", "status"),
        Index("ix_jobs_expires_at", "expires_at"),
        Index("ix_jobs_input_asset", "input_asset_id"),
        Index(
            "uq_jobs_active_input",
            "input_asset_id",
            unique=True,
            postgresql_where=text(
                "status IN ('queued', 'validating', 'running', 'verifying') "
                "AND input_asset_id IS NOT NULL"
            ),
        ),
    )


class Asset(Base):
    __tablename__ = "assets"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False
    )
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("jobs.id", ondelete="CASCADE")
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)

    storage_key: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    detected_mime: Mapped[str] = mapped_column(String(127), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str | None] = mapped_column(String(64))
    probe_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("role IN ('input', 'output')", name="ck_assets_role"),
        CheckConstraint("size_bytes >= 0", name="ck_assets_size_non_negative"),
        Index("ix_assets_session", "session_id"),
        Index("ix_assets_job", "job_id"),
        Index("ix_assets_expires_at", "expires_at"),
    )


class JobEvent(Base):
    __tablename__ = "job_events"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=False), primary_key=True)
    job_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    ts: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    level: Mapped[str] = mapped_column(String(8), nullable=False, default="info")
    code: Mapped[str | None] = mapped_column(String(48))
    message: Mapped[str] = mapped_column(String(500), nullable=False)
    progress: Mapped[int | None] = mapped_column(SmallInteger)

    __table_args__ = (
        CheckConstraint(
            "level IN ('debug', 'info', 'warning', 'error')", name="ck_job_events_level"
        ),
        Index("ix_job_events_job_id", "job_id", "id"),
    )


class Upload(Base):
    """Resumable chunked upload session (PLAN.md §8).

    The upload row exists before any content is known. Detection happens at
    ``complete``; until then the declared name/size are untrusted hints. Parts
    live on disk under the upload's UUID prefix and are removed once the
    assembled asset has been validated.
    """

    __tablename__ = "uploads"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False
    )
    original_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    declared_mime: Mapped[str | None] = mapped_column(String(127))
    declared_size: Mapped[int] = mapped_column(BigInteger, nullable=False)
    max_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    chunk_size: Mapped[int] = mapped_column(Integer, nullable=False)
    parts_total: Mapped[int] = mapped_column(Integer, nullable=False)

    received_parts: Mapped[list[int]] = mapped_column(
        JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb")
    )
    received_bytes: Mapped[int] = mapped_column(
        BigInteger, nullable=False, default=0, server_default="0"
    )
    status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="initiated", server_default="initiated"
    )
    asset_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("assets.id", ondelete="SET NULL")
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    __table_args__ = (
        CheckConstraint(f"status IN {UPLOAD_STATUSES}", name="ck_uploads_status"),
        CheckConstraint("declared_size >= 0", name="ck_uploads_declared_size_non_negative"),
        CheckConstraint("received_bytes >= 0", name="ck_uploads_received_bytes_non_negative"),
        CheckConstraint("parts_total >= 0", name="ck_uploads_parts_total_non_negative"),
        Index("ix_uploads_session_created", "session_id", "created_at"),
        Index("ix_uploads_expires_at", "expires_at"),
        Index("ix_uploads_status", "status"),
    )
