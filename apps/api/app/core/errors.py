"""Error envelope and exception handlers.

Every error response has the same shape::

    {"error": {"code": "...", "message": "...", "field": "...", "trace_id": "..."}}

Raw exception text, stack traces, filesystem paths and process output are never
returned to clients. They are logged server-side under the same trace id.
"""

from __future__ import annotations

import uuid
from http import HTTPStatus

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.logging import get_logger

logger = get_logger(__name__)

# Closed set of client-facing error codes. The UI maps these to recovery advice.
CODES: dict[int, str] = {
    400: "BAD_REQUEST",
    401: "UNAUTHORIZED",
    403: "FORBIDDEN",
    404: "NOT_FOUND",
    405: "METHOD_NOT_ALLOWED",
    409: "CONFLICT",
    410: "GONE",
    413: "FILE_TOO_LARGE",
    415: "FILE_TYPE_REJECTED",
    422: "VALIDATION_ERROR",
    429: "RATE_LIMITED",
    500: "INTERNAL",
    503: "SERVICE_UNAVAILABLE",
    507: "INSUFFICIENT_STORAGE",
}


class StorageUnavailable(Exception):
    """The storage backend cannot serve a request (I/O error, missing root)."""


class QueueUnavailable(Exception):
    """The job broker cannot be reached. Jobs must not be silently dropped."""


class ConversionFailed(Exception):
    """A converter reported a failure. ``code`` is a stable job error code."""

    def __init__(self, code: str, message: str, *, transient: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.transient = transient


class ErrorDetail(BaseModel):
    code: str = Field(description="Stable machine-readable error code")
    message: str = Field(description="Safe, human-readable explanation")
    field: str | None = Field(default=None, description="Offending field, when applicable")
    trace_id: str | None = Field(default=None, description="Correlates with server logs")


class ErrorResponse(BaseModel):
    error: ErrorDetail


class AppError(Exception):
    """Domain error that is safe to surface to a client."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 400,
        field: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.field = field
        self.headers = headers or {}


def _trace_id(request: Request) -> str:
    """Return the request trace id, creating one if middleware is not installed."""
    existing = getattr(request.state, "trace_id", None)
    if existing:
        return str(existing)
    generated = uuid.uuid4().hex
    request.state.trace_id = generated
    return generated


def _envelope(
    request: Request,
    *,
    code: str,
    message: str,
    status_code: int,
    field: str | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body = ErrorResponse(
        error=ErrorDetail(code=code, message=message, field=field, trace_id=_trace_id(request))
    )
    return JSONResponse(
        status_code=status_code,
        content=body.model_dump(exclude_none=True),
        headers=headers,
    )


def install_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:
        logger.warning(
            "app_error",
            extra={
                "trace_id": _trace_id(request),
                "code": exc.code,
                "status": exc.status_code,
                "path": request.url.path,
            },
        )
        return _envelope(
            request,
            code=exc.code,
            message=exc.message,
            status_code=exc.status_code,
            field=exc.field,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        first = exc.errors()[0] if exc.errors() else {}
        location = first.get("loc", ())
        field = ".".join(str(part) for part in location if part not in {"body", "query", "path"})
        message = first.get("msg", "Request validation failed.")
        return _envelope(
            request,
            code="VALIDATION_ERROR",
            message=str(message),
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            field=field or None,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = CODES.get(exc.status_code, "HTTP_ERROR")
        message = exc.detail if isinstance(exc.detail, str) and exc.detail else "Request failed."
        return _envelope(
            request,
            code=code,
            message=message,
            status_code=exc.status_code,
            headers=dict(exc.headers or {}),
        )

    @app.exception_handler(StorageUnavailable)
    async def _storage_unavailable(request: Request, exc: StorageUnavailable) -> JSONResponse:
        logger.error(
            "storage_unavailable",
            extra={
                "trace_id": _trace_id(request),
                "code": "SERVICE_UNAVAILABLE",
                "status": 503,
                "path": request.url.path,
            },
        )
        return _envelope(
            request,
            code="SERVICE_UNAVAILABLE",
            message="File storage is temporarily unavailable. Retry shortly.",
            status_code=HTTPStatus.SERVICE_UNAVAILABLE,
            headers={"Retry-After": "5"},
        )

    @app.exception_handler(QueueUnavailable)
    async def _queue_unavailable(request: Request, exc: QueueUnavailable) -> JSONResponse:
        logger.error(
            "queue_unavailable",
            extra={
                "trace_id": _trace_id(request),
                "code": "SERVICE_UNAVAILABLE",
                "status": 503,
                "path": request.url.path,
            },
        )
        return _envelope(
            request,
            code="SERVICE_UNAVAILABLE",
            message="The job queue is temporarily unavailable. Retry shortly.",
            status_code=HTTPStatus.SERVICE_UNAVAILABLE,
            headers={"Retry-After": "10"},
        )

    @app.exception_handler(IntegrityError)
    async def _integrity_error(request: Request, exc: IntegrityError) -> JSONResponse:
        logger.warning(
            "integrity_error",
            extra={
                "trace_id": _trace_id(request),
                "code": "CONFLICT",
                "status": 409,
                "path": request.url.path,
            },
        )
        return _envelope(
            request,
            code="CONFLICT",
            message="The request conflicts with the current state. Reload and retry.",
            status_code=HTTPStatus.CONFLICT,
        )

    @app.exception_handler(SQLAlchemyError)
    async def _database_error(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        logger.error(
            "database_unavailable",
            extra={
                "trace_id": _trace_id(request),
                "code": "SERVICE_UNAVAILABLE",
                "status": 503,
                "path": request.url.path,
                "check": type(exc).__name__,
            },
        )
        return _envelope(
            request,
            code="SERVICE_UNAVAILABLE",
            message="The database is temporarily unavailable. Retry shortly.",
            status_code=HTTPStatus.SERVICE_UNAVAILABLE,
            headers={"Retry-After": "5"},
        )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        logger.exception(
            "unhandled_exception",
            extra={
                "trace_id": _trace_id(request),
                "method": request.method,
                "path": request.url.path,
                "status": 500,
                "code": "INTERNAL",
                "exc_type": type(exc).__name__,
            },
        )
        return _envelope(
            request,
            code="INTERNAL",
            message="An unexpected error occurred. Quote the trace id when reporting this.",
            status_code=HTTPStatus.INTERNAL_SERVER_ERROR,
        )
