"""Anonymous session response."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class SessionLimits(BaseModel):
    max_upload_bytes: int
    session_quota_bytes: int
    chunk_size_bytes: int
    concurrent_jobs_per_session: int
    session_jobs_per_day: int
    uploads_per_hour: int


class SessionResponse(BaseModel):
    csrf_token: str
    expires_at: datetime
    quota_bytes: int
    used_bytes: int
    limits: SessionLimits
