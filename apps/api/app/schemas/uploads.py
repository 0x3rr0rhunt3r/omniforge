"""Upload request/response models."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

UploadStatus = Literal["initiated", "uploading", "completed", "expired", "failed"]


class UploadInitRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(gt=0, description="Declared size; enforced again while receiving")
    declared_mime: str | None = Field(default=None, max_length=127)


class UploadLimits(BaseModel):
    max_bytes: int
    chunk_size: int


class UploadInitResponse(BaseModel):
    upload_id: uuid.UUID
    chunk_size: int
    parts: int
    expires_at: datetime
    limits: UploadLimits


class UploadPartResponse(BaseModel):
    upload_id: uuid.UUID
    index: int
    received_bytes: int
    parts_received: list[int]
    parts_total: int


class UploadStatusResponse(BaseModel):
    upload_id: uuid.UUID
    status: UploadStatus
    filename: str
    chunk_size: int
    parts_total: int
    parts_received: list[int]
    received_bytes: int
    expires_at: datetime
    asset_id: uuid.UUID | None = None


class AssetSummary(BaseModel):
    id: uuid.UUID
    role: Literal["input", "output"]
    original_filename: str
    detected_mime: str
    size_bytes: int
    sha256: str | None = None
    probe: dict[str, Any] | None = None
    created_at: datetime
    expires_at: datetime | None = None


class UploadCompleteResponse(BaseModel):
    asset: AssetSummary
    detected_format: str
    mime: str
