"""Anonymous session bootstrap.

``GET`` is used deliberately: reading (or creating) the caller's own empty
session is not a state change that another site can exploit, and the response
is unreadable cross-origin. The CSRF token is returned in the body *and* in the
``X-CSRF-Token`` header so the web app also works when the API is on a
different subdomain (where JS cannot read the cookie).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.api.deps import SessionContext, get_capabilities, require_session
from app.core.capabilities import CapabilityDocument
from app.schemas.session import SessionLimits, SessionResponse

router = APIRouter(tags=["session"])


@router.get("/session", response_model=SessionResponse, summary="Session + CSRF token")
async def read_session(
    context: SessionContext = Depends(require_session),
    document: CapabilityDocument = Depends(get_capabilities),
) -> SessionResponse:
    session = context.session
    limits = document.limits
    return SessionResponse(
        csrf_token=context.csrf_token,
        expires_at=context.expires_at,
        quota_bytes=session.quota_bytes,
        used_bytes=session.used_bytes,
        limits=SessionLimits(
            max_upload_bytes=document.max_upload_bytes(),
            session_quota_bytes=limits.session_quota_bytes,
            chunk_size_bytes=limits.chunk_size_bytes,
            concurrent_jobs_per_session=limits.concurrent_jobs_per_session,
            session_jobs_per_day=limits.session_jobs_per_day,
            uploads_per_hour=limits.uploads_per_hour,
        ),
    )
