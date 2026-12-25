"""Capability endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response

from app.api.deps import get_capabilities
from app.core.capabilities import CapabilityDocument
from app.schemas.capabilities import CapabilitiesResponse

router = APIRouter(tags=["capabilities"])


@router.get(
    "/capabilities",
    response_model=CapabilitiesResponse,
    summary="Supported formats, presets, limits and feature flags",
    description=(
        "The single source of truth for the UI. Consumers must disable options that are "
        "returned with available=false rather than failing after an upload."
    ),
)
async def read_capabilities(
    response: Response,
    document: Annotated[CapabilityDocument, Depends(get_capabilities)],
) -> CapabilitiesResponse:
    response.headers["Cache-Control"] = "public, max-age=300"
    return CapabilitiesResponse.from_document(document)
