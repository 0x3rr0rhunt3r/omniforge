"""Locate the external audio/video toolchain without invoking a shell.

A configured value may be a bare executable name (resolved through ``PATH``) or
an absolute/relative path. Only the resolved path is ever passed to
``asyncio.create_subprocess_exec``; no user-controlled string is split by a
shell.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from app.core.config import Settings


def child_env() -> dict[str, str]:
    """Allowlisted environment for FFmpeg/ffprobe child processes."""
    allowlist = ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP")
    env = {key: value for key, value in os.environ.items() if key in allowlist}
    env["FFREPORT"] = ""
    return env


def resolve_binary(configured: str) -> str | None:
    raw = (configured or "").strip()
    if not raw:
        return None
    candidate = Path(raw)
    if candidate.is_absolute() or candidate.parent != Path("."):
        return str(candidate) if candidate.is_file() else None
    return shutil.which(raw)


def missing_av_tools(settings: Settings) -> list[str]:
    """Return the missing tools, using the configured names in diagnostics."""
    missing: list[str] = []
    if resolve_binary(settings.ffmpeg_path) is None:
        missing.append("ffmpeg")
    if resolve_binary(settings.ffprobe_path) is None:
        missing.append("ffprobe")
    return missing


def av_tools_available(settings: Settings) -> bool:
    return not missing_av_tools(settings)
