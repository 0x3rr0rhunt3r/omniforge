"""FFmpeg argv construction and execution for audio/video conversions.

All arguments are built from validated settings and a fixed allowlist. The
source and destination paths are passed as individual argv entries, never
interpolated into a shell command.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path

from app.core.config import get_settings
from app.core.errors import ConversionFailed
from app.core.logging import get_logger
from app.media.av_options import AVSettings
from app.media.runner import ProcessResult, run_process_with_progress
from app.media.tools import resolve_binary

logger = get_logger(__name__)

_FORMAT_BY_TARGET = {
    "mp4": "mp4",
    "mov": "mov",
    "mkv": "matroska",
    "webm": "webm",
    "avi": "avi",
    "mp3": "mp3",
    "wav": "wav",
    "flac": "flac",
    "m4a": "ipod",
    "ogg": "ogg",
    "opus": "opus",
    "aiff": "aiff",
}
_PCM_CODECS = {"pcm_s16le", "pcm_s16be", "pcm_s24le", "pcm_s24be"}


def build_av_argv(
    ffmpeg: str,
    src: Path,
    dst: Path,
    settings: AVSettings,
    *,
    duration_seconds: float | None = None,
) -> list[str]:
    argv = [
        ffmpeg,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(src),
    ]
    if settings.mode == "copy":
        argv += ["-map", "0:v:0?", "-map", "0:a?"]
        if settings.target == "mkv":
            argv += ["-map", "0:s?"]
        argv += ["-c", "copy"]
    elif settings.category == "audio":
        argv += ["-map", "0:a:0", "-vn", "-c:a", str(settings.audio_codec)]
    else:
        argv += ["-map", "0:v:0", "-map", "0:a:0?"]
        if settings.target == "mkv":
            argv += ["-map", "0:s?", "-c:s", "copy"]
        argv += _video_options(settings)
        if settings.audio_codec:
            argv += ["-c:a", settings.audio_codec]
            if settings.audio_codec not in _PCM_CODECS and settings.audio_codec != "flac":
                argv += ["-b:a", f"{settings.audio_bitrate_kbps}k"]
            if settings.audio_codec == "libopus":
                argv += ["-ar", "48000"]

    if settings.category == "audio" and settings.audio_codec not in _PCM_CODECS | {"flac"}:
        argv += ["-b:a", f"{settings.audio_bitrate_kbps}k"]
    if settings.category == "audio" and settings.audio_codec == "libopus":
        argv += ["-ar", "48000"]

    if settings.strip_metadata:
        argv += ["-map_metadata", "-1", "-map_chapters", "-1"]
    else:
        argv += ["-map_metadata", "0", "-map_chapters", "0"]
    if settings.faststart:
        argv += ["-movflags", "+faststart"]
    argv += ["-max_muxing_queue_size", "2048"]
    if duration_seconds is not None and duration_seconds > 0:
        argv += ["-progress", "pipe:1", "-nostats"]
    argv += ["-f", _FORMAT_BY_TARGET[settings.target], str(dst)]
    return argv


def _video_options(settings: AVSettings) -> list[str]:
    codec = settings.video_codec or "libx264"
    options: list[str] = ["-c:v", codec]
    if codec in {"libx264", "libx265"}:
        options += ["-preset", settings.encoder_preset, "-crf", str(settings.crf)]
        options += ["-pix_fmt", "yuv420p"]
        if settings.video_lossless:
            options = [part for part in options if part != "-crf"]
            options += ["-qp", "0"]
    elif codec == "libopenh264":
        options += ["-b:v", "0", "-g", "48"]
        if settings.crf:
            options += ["-q", str(max(1, min(51, settings.crf)))]
        options += ["-pix_fmt", "yuv420p"]
    elif codec == "libvpx-vp9":
        options += [
            "-crf",
            str(settings.crf),
            "-b:v",
            "0",
            "-row-mt",
            "1",
            "-deadline",
            "good",
            "-cpu-used",
            "4",
            "-pix_fmt",
            "yuv420p",
        ]
    elif codec == "libaom-av1":
        options += ["-crf", str(settings.crf), "-b:v", "0", "-cpu-used", "6"]
    elif codec == "mpeg4":
        options += ["-q:v", "5", "-pix_fmt", "yuv420p"]
    elif codec == "ffv1":
        options += ["-level", "3", "-g", "1"]
    return options


async def run_av_conversion(
    *,
    src: Path,
    dst: Path,
    settings: AVSettings,
    duration_seconds: float,
    timeout_seconds: float,
    cancel_event: asyncio.Event,
    grace_seconds: float = 3.0,
    on_progress: Callable[[int], None] | None = None,
) -> ProcessResult:
    resolved = resolve_binary(get_settings().ffmpeg_path)
    if resolved is None:
        raise ConversionFailed(
            "INTERNAL", "FFmpeg is not installed on this instance.", transient=True
        )
    argv = build_av_argv(resolved, src, dst, settings, duration_seconds=duration_seconds)
    last_reported = -1

    def _progress(line: str) -> None:
        nonlocal last_reported
        if on_progress is None or duration_seconds <= 0:
            return
        key, _, value = line.partition("=")
        if key not in {"out_time_us", "out_time_ms", "out_time"}:
            return
        try:
            seconds = float(value) / (1_000_000 if key != "out_time" else 1)
        except ValueError:
            return
        fraction = max(0.0, min(seconds / duration_seconds, 1.0))
        percent = int(20 + fraction * 65)
        if percent >= last_reported + 2:
            last_reported = percent
            on_progress(percent)

    result = await run_process_with_progress(
        argv,
        timeout_seconds=timeout_seconds,
        cancel_event=cancel_event,
        on_stdout_line=_progress,
        grace_seconds=grace_seconds,
    )
    if result.returncode != 0:
        logger.warning(
            "av_conversion_failed",
            extra={
                "returncode": result.returncode,
                "stderr_chars": len(result.stderr),
                "target": settings.target,
            },
        )
        message = _last_error(result.stderr)
        raise ConversionFailed("CONVERSION_FAILED", message)
    if not await _output_exists(dst):
        raise ConversionFailed("OUTPUT_CORRUPT", "The converter produced no output.")
    return result


async def _output_exists(path: Path) -> bool:
    import asyncio

    return await asyncio.to_thread(lambda: path.is_file() and path.stat().st_size > 0)


def _last_error(stderr: str) -> str:
    lines = [line.strip() for line in stderr.splitlines() if line.strip()]
    if not lines:
        return "The media could not be converted."
    # FFmpeg diagnostics can contain absolute paths; keep raw output in the log
    # only and return a short, path-free user-facing message.
    message = lines[-1]
    if len(message) > 220:
        message = message[:217] + "..."
    if "/" in message or "\\" in message:
        return "The media could not be converted. See the server log for details."
    return message
