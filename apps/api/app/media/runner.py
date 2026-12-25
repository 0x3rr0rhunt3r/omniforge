"""Subprocess runner for conversions.

argv arrays only, no shell, allowlisted environment, hard wall-clock timeout and
cooperative cancellation. The child is killed (and reaped) before an error is
raised, so a failed conversion never leaves a stray process behind.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app.core.config import API_DIR
from app.core.errors import ConversionFailed
from app.core.logging import get_logger
from app.media.options import SaveSettings

logger = get_logger(__name__)

_TERMINATE_GRACE_SECONDS = 3.0
_POLL_SECONDS = 0.25


class ConversionCancelled(Exception):
    """Raised when the worker's cancellation flag is observed."""


@dataclass(frozen=True)
class ProcessResult:
    returncode: int
    stdout: str
    stderr: str
    elapsed_ms: int


def build_argv(src: Path, dst: Path, settings: SaveSettings, *, max_pixels: int) -> list[str]:
    argv = [
        sys.executable,
        "-m",
        "app.media.convert_cli",
        "--src",
        str(src),
        "--dst",
        str(dst),
        "--target",
        settings.target,
        "--max-pixels",
        str(max_pixels),
        "--jpeg-quality",
        str(settings.jpeg_quality),
        "--jpeg-subsampling",
        str(settings.jpeg_subsampling),
        "--webp-quality",
        str(settings.webp_quality),
        "--webp-method",
        str(settings.webp_method),
        "--avif-quality",
        str(settings.avif_quality),
        "--avif-speed",
        str(settings.avif_speed),
        "--png-compress-level",
        str(settings.png_compress_level),
        "--tiff-compression",
        settings.tiff_compression,
    ]
    if settings.webp_lossless:
        argv.append("--webp-lossless")
    if not settings.strip_metadata:
        argv.append("--keep-metadata")
    return argv


def _child_env() -> dict[str, str]:
    allowlist = (
        "PATH",
        "SYSTEMROOT",
        "WINDIR",
        "TEMP",
        "TMP",
        "PYTHONPATH",
        "PYTHONHOME",
    )
    env = {key: value for key, value in os.environ.items() if key in allowlist}
    env["PYTHONPATH"] = str(API_DIR)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


async def run_process(
    argv: list[str],
    *,
    timeout_seconds: float,
    cancel_event: asyncio.Event,
    cwd: Path | None = None,
    grace_seconds: float = _TERMINATE_GRACE_SECONDS,
) -> ProcessResult:
    """Run ``argv`` with a hard timeout and cooperative cancellation."""
    started = time.monotonic()
    creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    try:
        process = await asyncio.create_subprocess_exec(
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            stdin=asyncio.subprocess.DEVNULL,
            cwd=str(cwd or API_DIR),
            env=_child_env(),
            creationflags=creationflags,
        )
    except OSError as exc:
        raise ConversionFailed(
            "INTERNAL", "The converter process could not be started.", transient=True
        ) from exc

    communicate = asyncio.create_task(process.communicate())
    try:
        while True:
            done, _ = await asyncio.wait({communicate}, timeout=_POLL_SECONDS)
            if done:
                break
            elapsed = time.monotonic() - started
            if elapsed > timeout_seconds:
                await _terminate(process, communicate, grace_seconds)
                raise ConversionFailed(
                    "PROCESSING_TIMEOUT",
                    f"The conversion exceeded its {int(timeout_seconds)} second limit.",
                    transient=True,
                )
            if cancel_event.is_set():
                await _terminate(process, communicate, grace_seconds)
                raise ConversionCancelled
        stdout_bytes, stderr_bytes = communicate.result()
    finally:
        if not communicate.done():
            communicate.cancel()

    return ProcessResult(
        returncode=process.returncode or 0,
        stdout=(stdout_bytes or b"").decode("utf-8", "replace"),
        stderr=(stderr_bytes or b"").decode("utf-8", "replace"),
        elapsed_ms=int((time.monotonic() - started) * 1000),
    )


async def run_process_with_progress(
    argv: list[str],
    *,
    timeout_seconds: float,
    cancel_event: asyncio.Event,
    on_stdout_line: Callable[[str], None] | None = None,
    cwd: Path | None = None,
    grace_seconds: float = _TERMINATE_GRACE_SECONDS,
) -> ProcessResult:
    """Run a streaming child and invoke ``on_stdout_line`` for each line.

    FFmpeg is instructed to write ``-progress`` records to stdout. The reader
    drains stdout and stderr concurrently so a large diagnostic log can never
    stall the child.
    """
    started = time.monotonic()
    creationflags = 0
    if os.name == "nt":
        creationflags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    try:
        if os.name == "nt":
            process = await asyncio.create_subprocess_exec(
                *argv,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                stdin=asyncio.subprocess.DEVNULL,
                cwd=str(cwd or API_DIR),
                env=_child_env(),
                creationflags=creationflags,
            )
        else:
            process = await asyncio.create_subprocess_exec(
                *argv,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                stdin=asyncio.subprocess.DEVNULL,
                cwd=str(cwd or API_DIR),
                env=_child_env(),
                start_new_session=True,
            )
    except OSError as exc:
        raise ConversionFailed(
            "INTERNAL", "The converter process could not be started.", transient=True
        ) from exc

    stdout_lines: list[str] = []
    stdout = process.stdout
    stderr = process.stderr
    if stdout is None or stderr is None:  # pragma: no cover - PIPE guarantees streams
        process.kill()
        raise ConversionFailed("INTERNAL", "The converter could not be monitored.")

    async def _read_stdout() -> None:
        while True:
            raw = await stdout.readline()
            if not raw:
                return
            line = raw.decode("utf-8", "replace").rstrip("\r\n")
            stdout_lines.append(line)
            if on_stdout_line is not None:
                try:
                    on_stdout_line(line)
                except Exception:  # pragma: no cover - a UI callback must not kill the job
                    logger.debug("progress_callback_failed")

    async def _read_stderr() -> bytes:
        return await stderr.read()

    stdout_task = asyncio.create_task(_read_stdout())
    stderr_task = asyncio.create_task(_read_stderr())
    wait_task = asyncio.create_task(process.wait())
    try:
        while True:
            done, _ = await asyncio.wait({wait_task}, timeout=_POLL_SECONDS)
            if done:
                break
            elapsed = time.monotonic() - started
            if elapsed > timeout_seconds:
                await _terminate_tree(process, wait_task, grace_seconds)
                _cancel_readers(stdout_task, stderr_task)
                raise ConversionFailed(
                    "PROCESSING_TIMEOUT",
                    f"The conversion exceeded its {int(timeout_seconds)} second limit.",
                    transient=True,
                )
            if cancel_event.is_set():
                await _terminate_tree(process, wait_task, grace_seconds)
                _cancel_readers(stdout_task, stderr_task)
                raise ConversionCancelled
        stderr_bytes = await stderr_task
        await stdout_task
    finally:
        _cancel_readers(stdout_task, stderr_task)
        if not wait_task.done():
            wait_task.cancel()

    return ProcessResult(
        returncode=process.returncode or 0,
        stdout="\n".join(stdout_lines),
        stderr=(stderr_bytes or b"").decode("utf-8", "replace"),
        elapsed_ms=int((time.monotonic() - started) * 1000),
    )


def _cancel_readers(*tasks: asyncio.Task[object]) -> None:
    for task in tasks:
        if not task.done():
            task.cancel()


async def _terminate_tree(
    process: asyncio.subprocess.Process,
    wait_task: asyncio.Task[int],
    grace_seconds: float,
) -> None:
    """Terminate the child and any descendants it created."""
    if process.returncode is None:
        if os.name == "nt":
            try:
                taskkill = shutil.which("taskkill")
                if taskkill is not None:
                    await asyncio.to_thread(
                        subprocess.run,
                        [taskkill, "/PID", str(process.pid), "/T", "/F"],
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        check=False,
                        creationflags=subprocess.CREATE_NO_WINDOW,
                        timeout=grace_seconds,
                    )
                else:  # pragma: no cover - Windows always ships taskkill
                    process.terminate()
            except (OSError, subprocess.TimeoutExpired):
                process.terminate()
        else:
            killpg = getattr(os, "killpg", None)
            getpgid = getattr(os, "getpgid", None)
            if killpg is not None and getpgid is not None:
                try:
                    killpg(getpgid(process.pid), signal.SIGTERM)
                except (OSError, ProcessLookupError):
                    process.terminate()
            else:  # pragma: no cover - POSIX always provides process groups
                process.terminate()
        try:
            await asyncio.wait_for(asyncio.shield(wait_task), timeout=grace_seconds)
        except TimeoutError:
            if os.name != "nt":
                killpg = getattr(os, "killpg", None)
                getpgid = getattr(os, "getpgid", None)
                if killpg is not None and getpgid is not None:
                    try:
                        killpg(getpgid(process.pid), getattr(signal, "SIGKILL", signal.SIGTERM))
                    except (OSError, ProcessLookupError):
                        process.kill()
                else:  # pragma: no cover
                    process.kill()
            else:
                process.kill()
            try:
                await asyncio.wait_for(asyncio.shield(wait_task), timeout=grace_seconds)
            except TimeoutError:  # pragma: no cover - the OS is not reaping at all
                logger.error("converter_unreapable")
    if process.returncode is None:  # pragma: no cover - defensive
        await wait_task


async def _terminate(
    process: asyncio.subprocess.Process,
    communicate: asyncio.Task[tuple[bytes, bytes]],
    grace_seconds: float = _TERMINATE_GRACE_SECONDS,
) -> None:
    if process.returncode is None:
        process.terminate()
        try:
            await asyncio.wait_for(asyncio.shield(communicate), timeout=grace_seconds)
        except TimeoutError:
            process.kill()
            try:
                await asyncio.wait_for(asyncio.shield(communicate), timeout=grace_seconds)
            except TimeoutError:  # pragma: no cover - the OS is not reaping at all
                logger.error("converter_unreapable")
    if process.returncode is None:  # pragma: no cover - defensive
        await process.wait()


async def run_conversion(
    *,
    src: Path,
    dst: Path,
    settings: SaveSettings,
    max_pixels: int,
    timeout_seconds: float,
    cancel_event: asyncio.Event,
    grace_seconds: float = _TERMINATE_GRACE_SECONDS,
) -> ProcessResult:
    argv = build_argv(src, dst, settings, max_pixels=max_pixels)
    result = await run_process(
        argv,
        timeout_seconds=timeout_seconds,
        cancel_event=cancel_event,
        grace_seconds=grace_seconds,
    )

    if result.returncode != 0:
        code, message = _parse_failure(result)
        # Raw output is for the server log only. It may contain paths.
        logger.warning(
            "conversion_child_failed",
            extra={
                "code": code,
                "returncode": result.returncode,
                "stderr_chars": len(result.stderr),
            },
        )
        raise ConversionFailed(code, message)
    produced = await asyncio.to_thread(lambda: dst.is_file() and dst.stat().st_size > 0)
    if not produced:
        raise ConversionFailed("OUTPUT_CORRUPT", "The converter produced no output.")
    return result


def _parse_failure(result: ProcessResult) -> tuple[str, str]:
    try:
        payload = json.loads(result.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return "CONVERSION_FAILED", "The converter stopped without a usable result."
    if not isinstance(payload, dict) or payload.get("ok") is not False:
        return "CONVERSION_FAILED", "The converter stopped without a usable result."
    code = payload.get("code")
    message = payload.get("message")
    if not isinstance(code, str):
        code = "CONVERSION_FAILED"
    if not isinstance(message, str) or not message:
        message = "The image could not be converted."
    return code, message[:300]
