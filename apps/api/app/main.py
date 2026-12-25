"""Application factory and lifespan."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api import health_router
from app.api.v1 import api_v1_router
from app.core.capabilities import CapabilityDocument, load_capabilities
from app.core.config import Settings, get_settings
from app.core.errors import install_exception_handlers
from app.core.logging import configure_logging, get_logger
from app.core.middleware import install_middleware
from app.core.rate_limit import HybridIpRateLimiter
from app.db import session as db_session
from app.queue.arq_queue import ArqQueue
from app.storage.local import LocalStorage

logger = get_logger("omniforge.app")

TAGS_METADATA = [
    {"name": "health", "description": "Liveness and dependency readiness."},
    {
        "name": "capabilities",
        "description": "Formats, presets, limits and feature flags — the UI contract.",
    },
    {"name": "session", "description": "Anonymous session and CSRF bootstrap."},
    {"name": "uploads", "description": "Resumable, validated chunked uploads."},
    {
        "name": "jobs",
        "description": "Image, audio and video jobs, progress, download and deletion.",
    },
]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings: Settings = app.state.settings

    if settings.is_prod and "omniforge_dev_only" in settings.database_url:
        raise RuntimeError(
            "Refusing to start in production with the default development database password. "
            "Set a strong OMNIFORGE_DATABASE_URL / POSTGRES_PASSWORD."
        )
    if settings.is_prod and any(
        "localhost" in origin or "127.0.0.1" in origin for origin in settings.allowed_origins
    ):
        logger.warning("prod_cors_contains_loopback")

    # Fail fast: an invalid capability document must not serve traffic.
    document: CapabilityDocument = load_capabilities(settings)
    app.state.capabilities = document
    app.state.started_at = time.monotonic()

    # Storage is created lazily; readiness reports whether it is writable.
    try:
        settings.storage_path.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.warning(
            "storage_init_failed",
            extra={"check": "storage", "code": type(exc).__name__},
        )

    storage = None
    try:
        storage = LocalStorage(
            settings.storage_path,
            min_free_bytes=int(settings.min_free_disk_gib * (1024**3)),
        )
    except OSError as exc:
        logger.error("storage_unavailable", extra={"check": "storage", "code": type(exc).__name__})
    app.state.storage = storage
    app.state.queue = ArqQueue(settings.redis_url, queue_name=settings.queue_name)

    db_session.init_engine(settings)

    stats = document.stats()
    logger.info(
        "app_started",
        extra={
            "version": __version__,
            "environment": settings.environment,
            "category": f"{stats.conversions_available} conversions available",
        },
    )

    try:
        yield
    finally:
        await app.state.rate_limiter.close()
        await app.state.queue.close()
        await db_session.dispose_engine()
        logger.info("app_stopped", extra={"version": __version__})


def create_app(settings: Settings | None = None) -> FastAPI:
    app_settings = settings or get_settings()
    configure_logging(app_settings)

    app = FastAPI(
        title="OmniForge API",
        version=__version__,
        summary="Universal media and file toolkit",
        description=(
            "Phase 3 exposes anonymous sessions, resumable uploads, capability-driven "
            "image, audio and video conversion jobs and downloads. Documents, archives "
            "and the downloader remain disabled."
        ),
        lifespan=lifespan,
        openapi_tags=TAGS_METADATA,
        docs_url="/docs" if app_settings.docs_enabled else None,
        redoc_url=None,
        openapi_url="/openapi.json" if app_settings.docs_enabled else None,
    )
    app.state.settings = app_settings
    app.state.version = __version__
    app.state.rate_limiter = HybridIpRateLimiter(
        backend=app_settings.effective_rate_limit_backend,
        redis_url=app_settings.redis_url,
        key_prefix=f"{app_settings.queue_name}:rl",
        cooldown_seconds=app_settings.rate_limit_redis_cooldown_seconds,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=app_settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "X-CSRF-Token", "X-Request-Id", "If-None-Match"],
        expose_headers=["X-Trace-Id", "X-CSRF-Token"],
        max_age=600,
    )

    install_middleware(app)
    install_exception_handlers(app)

    app.include_router(health_router)
    app.include_router(api_v1_router, prefix="/api/v1")

    return app


app = create_app()
