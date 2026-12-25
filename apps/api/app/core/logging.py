"""Structured logging.

JSON in deployed environments (machine-parseable, one line per event) and a
compact console format for local development. Extra fields are attached with
``logger.info("...", extra={...})``.

Security note: filenames are omitted by default. ``OMNIFORGE_LOG_FILENAMES``
must be an explicit, deliberate choice by the operator.
"""

from __future__ import annotations

import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Any

from app.core.config import Settings

_URL_CREDS = re.compile(r"(://)([^/\s:@]+):([^/\s@]+)@")
_ABS_PATH = re.compile(r"(?:[A-Za-z]:\\|/(?:home|Users|var|data|app|tmp)/)[^\s'\",;:]+")


def scrub_sensitive(text: str) -> str:
    """Redact credentials in URLs and local filesystem paths from log strings."""
    cleaned = _URL_CREDS.sub(r"\1***:***@", text)
    cleaned = _ABS_PATH.sub("<path>", cleaned)
    return cleaned[:300]


_RESERVED_ATTRS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "thread",
        "threadName",
        "taskName",
    }
)

# Fields that are allowed to appear in structured log records. Anything else in
# `extra` is dropped so that accidental PII cannot leak into logs.
_ALLOWED_EXTRA = frozenset(
    {
        "trace_id",
        "method",
        "path",
        "status",
        "duration_ms",
        "code",
        "job_id",
        "category",
        "environment",
        "version",
        "check",
        "worker",
        "worker_id",
        "target",
        "source",
        "attempts",
        "transient",
        "bytes",
        "swept_files",
        "sessions",
        "exc_type",
        "bucket",
    }
)


class JsonFormatter(logging.Formatter):
    """Minimal, dependency-free JSON log formatter."""

    def __init__(self, *, include_exc: bool = True) -> None:
        super().__init__()
        self.include_exc = include_exc

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key in _ALLOWED_EXTRA and value is not None:
                payload[key] = value

        if record.exc_info:
            exc_type, exc_value, _ = record.exc_info
            payload.setdefault("exc_type", getattr(exc_type, "__name__", "Exception"))
            if self.include_exc and exc_value is not None:
                # Scrubbed message in non-prod only; never emit stack traces or
                # raw paths/credentials into production JSON logs.
                payload["exc_msg"] = scrub_sensitive(str(exc_value))

        return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


class ConsoleFormatter(logging.Formatter):
    """Human-readable single-line format for development."""

    def format(self, record: logging.LogRecord) -> str:
        base = (
            f"{datetime.now(UTC).strftime('%H:%M:%S')} "
            f"{record.levelname:<8} {record.name:<28} {record.getMessage()}"
        )
        extras = [
            f"{key}={value}"
            for key, value in record.__dict__.items()
            if key in _ALLOWED_EXTRA and key not in {"environment", "version"} and value is not None
        ]
        if extras:
            base = f"{base} | {' '.join(extras)}"
        if record.exc_info:
            base = f"{base}\n{self.formatException(record.exc_info)}"
        return base


def configure_logging(settings: Settings) -> None:
    """Install a single stdout handler on the root logger (idempotent)."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)

    handler = logging.StreamHandler(sys.stdout)
    if settings.log_format == "json":
        handler.setFormatter(JsonFormatter(include_exc=not settings.is_prod))
    else:
        handler.setFormatter(ConsoleFormatter())

    root.addHandler(handler)
    root.setLevel(settings.log_level)

    # We emit our own request lines with trace ids and timings.
    logging.getLogger("uvicorn.access").disabled = True
    logging.getLogger("uvicorn.error").setLevel(logging.WARNING)
    for noisy in ("asyncio", "httpx"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
