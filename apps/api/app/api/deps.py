"""Shared FastAPI dependencies."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import cast

from fastapi import Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.capabilities import CapabilityDocument
from app.core.config import Settings
from app.core.errors import AppError
from app.core.security import (
    UNSAFE_METHODS,
    client_address,
    enforce_origin,
    hash_ip,
    new_csrf_token,
    tokens_equal,
)
from app.db import repo
from app.db import session as db_session
from app.db.models import BrowserSession
from app.queue.base import JobQueue
from app.storage.local import LocalStorage


def get_app_settings(request: Request) -> Settings:
    settings = getattr(request.app.state, "settings", None)
    if settings is None:  # pragma: no cover - impossible after create_app
        raise AppError("INTERNAL", "Application settings are not initialised.", status_code=500)
    return cast(Settings, settings)


def get_capabilities(request: Request) -> CapabilityDocument:
    document = getattr(request.app.state, "capabilities", None)
    if document is None:
        raise AppError(
            "SERVICE_UNAVAILABLE",
            "Capabilities are still loading. Retry shortly.",
            status_code=503,
        )
    return cast(CapabilityDocument, document)


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    engine = db_session.get_engine()
    async with AsyncSession(engine, expire_on_commit=False) as database:
        try:
            yield database
        except BaseException:
            await database.rollback()
            raise


def get_storage(request: Request) -> LocalStorage:
    storage = getattr(request.app.state, "storage", None)
    if storage is None:  # pragma: no cover - impossible after create_app
        raise AppError("SERVICE_UNAVAILABLE", "Storage is not initialised.", status_code=503)
    return cast(LocalStorage, storage)


def get_queue(request: Request) -> JobQueue:
    queue = getattr(request.app.state, "queue", None)
    if queue is None:  # pragma: no cover - impossible after create_app
        raise AppError("SERVICE_UNAVAILABLE", "The queue is not initialised.", status_code=503)
    return cast(JobQueue, queue)


@dataclass(frozen=True)
class SessionContext:
    session: BrowserSession
    csrf_token: str
    expires_at: datetime
    is_new: bool


def _parse_uuid(raw: str | None) -> uuid.UUID | None:
    if not raw:
        return None
    try:
        return uuid.UUID(raw)
    except (ValueError, AttributeError):
        return None


async def require_session(
    request: Request,
    response: Response,
    database: AsyncSession = Depends(get_db),
    settings: Settings = Depends(get_app_settings),
    document: CapabilityDocument = Depends(get_capabilities),
) -> SessionContext:
    """Load or create the anonymous session and refresh both cookies."""
    session_id = _parse_uuid(request.cookies.get(settings.session_cookie_name))
    session = await repo.get_session(database, session_id) if session_id else None

    cutoff = repo.utcnow() - timedelta(seconds=settings.session_ttl_seconds)
    if session is not None and session.last_seen_at < cutoff:
        # A cookie can outlive the server-side session; start a fresh one.
        session = None

    is_new = session is None
    if session is None:
        address = client_address(request, settings.trusted_proxy_list)
        ip_hash = (
            hash_ip(address, settings.ip_hash_salt) if address and settings.ip_hash_salt else None
        )
        session = await repo.create_session(
            database,
            quota_bytes=document.limits.session_quota_bytes,
            ip_hash=ip_hash,
        )
    else:
        await repo.touch_session(database, session.id)
    await database.commit()

    token = request.cookies.get(settings.csrf_cookie_name)
    if not token or len(token) > 128:
        token = new_csrf_token()

    expires_at = repo.utcnow() + timedelta(seconds=settings.session_ttl_seconds)
    max_age = settings.session_ttl_seconds
    response.set_cookie(
        key=settings.session_cookie_name,
        value=str(session.id),
        max_age=max_age,
        httponly=True,
        secure=settings.secure_cookies,
        samesite="lax",
        path="/",
    )
    response.set_cookie(
        key=settings.csrf_cookie_name,
        value=token,
        max_age=max_age,
        httponly=False,
        secure=settings.secure_cookies,
        samesite="lax",
        path="/",
    )
    # Also exposed as a header so the web app works when it is served from a
    # different subdomain (cookies are then not readable from JS).
    response.headers[settings.csrf_header_name] = token

    return SessionContext(session=session, csrf_token=token, expires_at=expires_at, is_new=is_new)


async def require_csrf(
    request: Request,
    context: SessionContext = Depends(require_session),
    settings: Settings = Depends(get_app_settings),
) -> SessionContext:
    """Enforce origin + double-submit CSRF for state-changing methods."""
    if request.method not in UNSAFE_METHODS:
        return context

    enforce_origin(request, settings.allowed_origins)

    # The first request that creates a session is allowed without a token: it
    # can only create the caller's own, empty session. Everything after that
    # must present the token that was issued with it.
    if context.is_new:
        return context

    sent = request.headers.get(settings.csrf_header_name)
    stored = request.cookies.get(settings.csrf_cookie_name)
    if not tokens_equal(sent, stored):
        raise AppError(
            "FORBIDDEN",
            "CSRF token missing or invalid. Reload the page and retry.",
            status_code=403,
        )
    return context
