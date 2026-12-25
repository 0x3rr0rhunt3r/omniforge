"""Job request/response models."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.uploads import AssetSummary


class JobOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    preserve_metadata: bool = Field(
        default=False,
        description="Copy EXIF/GPS instead of stripping it. Off by default for privacy.",
    )


class JobCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input_asset_id: uuid.UUID
    target_format: str = Field(pattern=r"^[a-z0-9]{1,24}$")
    preset: str = Field(pattern=r"^[a-z0-9_]{1,24}$")
    options: JobOptions = Field(default_factory=JobOptions)


class JobError(BaseModel):
    code: str
    message: str


class JobResult(BaseModel):
    size_delta_pct: float | None = None
    losslessness_achieved: str | None = None
    warnings: list[str] = Field(default_factory=list)


class JobResponse(BaseModel):
    id: uuid.UUID
    kind: str
    category: str
    status: str
    progress: int
    target_format: str | None
    preset: str | None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    expires_at: datetime | None = None
    error: JobError | None = None
    plan: dict[str, Any] | None = None
    input: AssetSummary | None = None
    output: AssetSummary | None = None
    result: JobResult | None = None
    warnings: list[str] = Field(
        default_factory=list,
        description="Non-fatal orchestration notes, e.g. the queue being offline.",
    )


class JobListResponse(BaseModel):
    items: list[JobResponse] = Field(default_factory=list)
    next_cursor: str | None = None


class JobEventResponse(BaseModel):
    id: int
    ts: datetime
    level: str
    code: str | None = None
    message: str
    progress: int | None = None


class JobEventsResponse(BaseModel):
    items: list[JobEventResponse] = Field(default_factory=list)
