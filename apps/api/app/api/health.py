"""Health endpoints (unversioned, stable for orchestrators)."""

from __future__ import annotations

import time
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response

from app.api.deps import get_app_settings, get_capabilities
from app.core.capabilities import CapabilityDocument
from app.core.config import Settings
from app.core.readiness import run_readiness
from app.schemas.health import LivenessResponse, ReadinessReport

router = APIRouter(tags=["health"])


@router.get(
    "/health/live",
    response_model=LivenessResponse,
    summary="Liveness probe",
    description="Process is up and serving requests. Does not check dependencies.",
)
async def liveness(request: Request) -> LivenessResponse:
    started_at = getattr(request.app.state, "started_at", None) or time.monotonic()
    settings = get_app_settings(request)
    return LivenessResponse(
        version=getattr(request.app.state, "version", "0.0.0"),
        environment=settings.environment,
        uptime_seconds=round(time.monotonic() - started_at, 3),
    )


@router.get(
    "/health/ready",
    response_model=ReadinessReport,
    summary="Readiness probe",
    description=(
        "Reports every dependency individually. Critical failures return HTTP 503; "
        "missing optional tooling returns HTTP 200 with status=degraded."
    ),
    responses={503: {"model": ReadinessReport, "description": "A critical dependency is down"}},
)
async def readiness(
    request: Request,
    response: Response,
    document: Annotated[CapabilityDocument, Depends(get_capabilities)],
    settings: Annotated[Settings, Depends(get_app_settings)],
) -> ReadinessReport:
    report = await run_readiness(document, settings)
    if report.status == "not_ready":
        response.status_code = 503
        response.headers["Retry-After"] = "5"
    return report
