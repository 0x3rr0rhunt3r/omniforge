"""API v1 router aggregation."""

from __future__ import annotations

from fastapi import APIRouter

from app.api import capabilities, jobs, session, uploads

api_v1_router = APIRouter()
api_v1_router.include_router(capabilities.router)
api_v1_router.include_router(session.router)
api_v1_router.include_router(uploads.router)
api_v1_router.include_router(jobs.router)
