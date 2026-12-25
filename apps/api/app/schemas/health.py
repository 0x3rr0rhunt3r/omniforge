"""Health response models (re-exported for OpenAPI clarity)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from app.core.readiness import CheckResult, ReadinessReport

__all__ = ["CheckResult", "LivenessResponse", "ReadinessReport"]


class LivenessResponse(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    environment: str
    uptime_seconds: float
