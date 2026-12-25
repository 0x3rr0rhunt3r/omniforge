"""Request middleware: trace ids, timing, security headers, cache policy."""

from __future__ import annotations

import re
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from app.core.config import Settings
from app.core.logging import get_logger
from app.core.rate_limit import AsyncIpRateLimiter, RateLimitRule
from app.core.security import UNSAFE_METHODS, client_address

logger = get_logger("omniforge.request")

_TRACE_ID_ALLOWED = re.compile(r"[^A-Za-z0-9._:-]")

_SECURITY_HEADERS: dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "geolocation=(), microphone=(), camera=(), payment=(), usb=()",
}

_API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
_UPLOAD_PART_PATH = re.compile(r"^/api/v1/uploads/[^/]+/parts/\d+$")


def _rate_limit_rules(request: Request, settings: Settings) -> list[RateLimitRule]:
    if request.method not in UNSAFE_METHODS or not request.url.path.startswith("/api/"):
        return []

    path = request.url.path
    if request.method == "PUT" and _UPLOAD_PART_PATH.match(path):
        return [
            RateLimitRule(
                bucket="upload_part",
                limit=settings.ip_upload_parts_per_minute,
                window_seconds=60,
            )
        ]

    rules = [
        RateLimitRule(
            bucket="write",
            limit=settings.ip_writes_per_minute,
            window_seconds=60,
        )
    ]
    if request.method == "POST" and path == "/api/v1/uploads/init":
        rules.append(
            RateLimitRule(
                bucket="upload_init",
                limit=settings.ip_uploads_per_hour,
                window_seconds=3600,
            )
        )
    elif request.method == "POST" and path == "/api/v1/jobs":
        rules.append(
            RateLimitRule(
                bucket="job_create",
                limit=settings.ip_jobs_per_hour,
                window_seconds=3600,
            )
        )
    return rules


def _sanitise_trace_id(raw: str) -> str:
    cleaned = _TRACE_ID_ALLOWED.sub("", raw).strip()[:64]
    return cleaned or uuid.uuid4().hex


def install_middleware(app: FastAPI) -> None:
    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        trace_id = _sanitise_trace_id(request.headers.get("x-request-id", ""))
        request.state.trace_id = trace_id
        started = time.perf_counter()
        status = 500
        response: Response

        try:
            settings: Settings | None = getattr(app.state, "settings", None)
            limiter: AsyncIpRateLimiter | None = getattr(app.state, "rate_limiter", None)
            if settings is not None and limiter is not None and settings.ip_rate_limiting_enabled:
                rules = _rate_limit_rules(request, settings)
                if rules:
                    ip = client_address(request, settings.trusted_proxy_list) or "unknown"
                    for rule in rules:
                        decision = await limiter.check(key=ip, rule=rule)
                        if not decision.allowed:
                            logger.warning(
                                "rate_limited",
                                extra={
                                    "trace_id": trace_id,
                                    "method": request.method,
                                    "path": request.url.path,
                                    "status": 429,
                                    "code": "RATE_LIMITED",
                                    "bucket": rule.bucket,
                                },
                            )
                            response = JSONResponse(
                                status_code=429,
                                content={
                                    "error": {
                                        "code": "RATE_LIMITED",
                                        "message": (
                                            "Too many requests from this network. Retry shortly."
                                        ),
                                        "field": None,
                                        "trace_id": trace_id,
                                    }
                                },
                                headers={"Retry-After": str(decision.retry_after)},
                            )
                            status = 429
                            break
                    else:
                        response = await call_next(request)
                        status = response.status_code
                else:
                    response = await call_next(request)
                    status = response.status_code
            else:
                response = await call_next(request)
                status = response.status_code
        except Exception:
            logger.warning(
                "request_failed",
                extra={
                    "trace_id": trace_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status": 500,
                },
            )
            raise
        else:
            response.headers["X-Trace-Id"] = trace_id
            for header, value in _SECURITY_HEADERS.items():
                response.headers.setdefault(header, value)

            settings_after: Settings | None = getattr(app.state, "settings", None)
            if settings_after is not None and settings_after.secure_cookies:
                response.headers.setdefault(
                    "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
                )

            if request.url.path.startswith("/api/"):
                response.headers.setdefault("Content-Security-Policy", _API_CSP)
                response.headers.setdefault("Cache-Control", "no-store")

            return response
        finally:
            logger.info(
                "request",
                extra={
                    "trace_id": trace_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status": status,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                },
            )
