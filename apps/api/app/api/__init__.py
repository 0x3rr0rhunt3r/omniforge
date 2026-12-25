"""API package: routers are registered here, never imported for side effects."""

from app.api.health import router as health_router

__all__ = ["health_router"]
