"""uploads and job input/plan columns

Revision ID: 0002_uploads
Revises: 0001_baseline
Create Date: 2026-10-20

Phase 2 adds the resumable-upload bookkeeping table and the two job columns the
API needs to show a plan before work starts and to enforce one active job per
input asset.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0002_uploads"
down_revision: str | None = "0001_baseline"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("jobs", sa.Column("input_asset_id", sa.Uuid(as_uuid=True), nullable=True))
    op.add_column("jobs", sa.Column("plan", postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.create_foreign_key(
        "fk_jobs_input_asset",
        "jobs",
        "assets",
        ["input_asset_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index("ix_jobs_input_asset", "jobs", ["input_asset_id"])
    op.create_index(
        "uq_jobs_active_input",
        "jobs",
        ["input_asset_id"],
        unique=True,
        postgresql_where=sa.text(
            "status IN ('queued', 'validating', 'running', 'verifying') "
            "AND input_asset_id IS NOT NULL"
        ),
    )

    op.create_table(
        "uploads",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "session_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("sessions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("original_filename", sa.String(length=255), nullable=False),
        sa.Column("declared_mime", sa.String(length=127), nullable=True),
        sa.Column("declared_size", sa.BigInteger(), nullable=False),
        sa.Column("max_bytes", sa.BigInteger(), nullable=False),
        sa.Column("chunk_size", sa.Integer(), nullable=False),
        sa.Column("parts_total", sa.Integer(), nullable=False),
        sa.Column(
            "received_parts",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("received_bytes", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("status", sa.String(length=16), server_default="initiated", nullable=False),
        sa.Column(
            "asset_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("assets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('initiated', 'uploading', 'completed', 'expired', 'failed')",
            name="ck_uploads_status",
        ),
        sa.CheckConstraint("declared_size >= 0", name="ck_uploads_declared_size_non_negative"),
        sa.CheckConstraint("received_bytes >= 0", name="ck_uploads_received_bytes_non_negative"),
        sa.CheckConstraint("parts_total >= 0", name="ck_uploads_parts_total_non_negative"),
    )
    op.create_index("ix_uploads_session_created", "uploads", ["session_id", "created_at"])
    op.create_index("ix_uploads_expires_at", "uploads", ["expires_at"])
    op.create_index("ix_uploads_status", "uploads", ["status"])


def downgrade() -> None:
    op.drop_index("ix_uploads_status", table_name="uploads")
    op.drop_index("ix_uploads_expires_at", table_name="uploads")
    op.drop_index("ix_uploads_session_created", table_name="uploads")
    op.drop_table("uploads")

    op.drop_index("uq_jobs_active_input", table_name="jobs")
    op.drop_index("ix_jobs_input_asset", table_name="jobs")
    op.drop_constraint("fk_jobs_input_asset", "jobs", type_="foreignkey")
    op.drop_column("jobs", "plan")
    op.drop_column("jobs", "input_asset_id")
