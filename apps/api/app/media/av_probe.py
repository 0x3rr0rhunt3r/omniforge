"""ffprobe-backed probing and output verification for audio and video.

The capability document decides *policy*; this module only describes the bytes
that were actually uploaded or produced. Probe JSON is deliberately small and
path-free: it is stored on the asset and returned to the browser, so it must not
leak server filesystem details.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from app.core.config import get_settings
from app.core.errors import ConversionFailed
from app.media.codecs import MIME_BY_FORMAT
from app.media.tools import child_env, resolve_binary

_AUDIO_CATEGORIES = {"audio"}
_VIDEO_CATEGORIES = {"video"}


@dataclass(frozen=True)
class AVProbe:
    format_id: str
    mime: str
    category: str
    duration_seconds: float
    size_bytes: int
    format_name: str
    has_video: bool
    has_audio: bool
    video: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    audio: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    subtitle_streams: int = 0
    chapters: int = 0
    bit_rate: int | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> AVProbe:
        try:
            return cls(
                format_id=str(payload["format_id"]),
                mime=str(payload["mime"]),
                category=str(payload.get("category", "")),
                duration_seconds=float(payload["duration_seconds"]),
                size_bytes=int(payload["size_bytes"]),
                format_name=str(payload.get("format_name", "")),
                has_video=bool(payload.get("has_video", False)),
                has_audio=bool(payload.get("has_audio", False)),
                video=tuple(payload.get("video") or ()),
                audio=tuple(payload.get("audio") or ()),
                subtitle_streams=int(payload.get("subtitle_streams", 0)),
                chapters=int(payload.get("chapters", 0)),
                bit_rate=int(payload["bit_rate"]) if payload.get("bit_rate") else None,
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ConversionFailed(
                "FILE_CORRUPT", "The stored media metadata is incomplete."
            ) from exc


def _ffprobe_path() -> str:
    settings = get_settings()
    path = resolve_binary(settings.ffprobe_path)
    if path is None:
        raise ConversionFailed(
            "INTERNAL", "The media probe is not installed on this instance.", transient=True
        )
    return path


def _float(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if result >= 0 else None


def _int(value: Any) -> int | None:
    try:
        result = int(value)
    except (TypeError, ValueError):
        return None
    return result if result >= 0 else None


def _streams(streams: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    for stream in streams:
        if stream.get("codec_type") != kind:
            continue
        if kind == "video" and stream.get("disposition", {}).get("attached_pic"):
            continue
        selected.append(
            {
                "codec": str(stream.get("codec_name") or "unknown"),
                "codec_long": str(stream.get("codec_long_name") or ""),
                "width": _int(stream.get("width")),
                "height": _int(stream.get("height")),
                "sample_rate": _int(stream.get("sample_rate")),
                "channels": _int(stream.get("channels")),
                "channel_layout": stream.get("channel_layout"),
                "pix_fmt": stream.get("pix_fmt"),
                "profile": stream.get("profile"),
                "bit_rate": _int(stream.get("bit_rate")),
                "bits_per_raw_sample": _int(stream.get("bits_per_raw_sample")),
                "bits_per_sample": _int(stream.get("bits_per_sample")),
                "sample_fmt": stream.get("sample_fmt"),
            }
        )
    return selected


def probe_av(
    path: Path,
    *,
    expected_format: str,
    max_duration_seconds: float | None = None,
    corrupt_code: str = "FILE_CORRUPT",
    timeout_seconds: float | None = None,
) -> AVProbe:
    """Run ffprobe and normalise the result.

    ``corrupt_code`` lets uploads report a policy/type rejection while the
    worker reports a genuinely corrupt stored file.
    """
    settings = get_settings()
    resolved = _ffprobe_path()
    timeout = float(timeout_seconds or settings.ffprobe_timeout_seconds)
    argv = [
        resolved,
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        "-show_chapters",
        str(path),
    ]
    try:
        completed = subprocess.run(  # noqa: S603 - fixed argv, no shell
            argv,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            env=child_env(),
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except subprocess.TimeoutExpired as exc:
        raise ConversionFailed(
            "PROCESSING_TIMEOUT", "The media probe exceeded its time limit.", transient=True
        ) from exc
    except OSError as exc:
        raise ConversionFailed(
            "INTERNAL", "The media probe could not be started.", transient=True
        ) from exc

    if completed.returncode != 0:
        raise ConversionFailed(corrupt_code, "The file is not valid audio or video.")
    try:
        payload = json.loads(completed.stdout)
    except ValueError as exc:
        raise ConversionFailed(corrupt_code, "The media probe returned unusable data.") from exc
    if not isinstance(payload, dict):
        raise ConversionFailed(corrupt_code, "The media probe returned unusable data.")

    raw_streams = payload.get("streams")
    streams = raw_streams if isinstance(raw_streams, list) else []
    video = _streams(streams, "video")
    audio = _streams(streams, "audio")
    subtitles = sum(1 for stream in streams if stream.get("codec_type") == "subtitle")
    chapters_raw = payload.get("chapters")
    chapters = len(chapters_raw) if isinstance(chapters_raw, list) else 0
    raw_format = payload.get("format")
    format_info: dict[str, Any] = raw_format if isinstance(raw_format, dict) else {}
    duration = _float(format_info.get("duration"))
    if duration is None:
        candidates = [_float(stream.get("duration")) for stream in streams]
        duration = max((value for value in candidates if value is not None), default=0.0)
    duration = float(duration or 0.0)

    if not video and not audio:
        raise ConversionFailed(corrupt_code, "The file contains no audio or video streams.")
    if expected_format in {"mp4", "mov", "mkv", "webm", "avi"} and not video:
        raise ConversionFailed(corrupt_code, "The file contains no video stream.")
    if expected_format in {"mp3", "wav", "flac", "m4a", "ogg", "opus", "aiff"} and not audio:
        raise ConversionFailed(corrupt_code, "The file contains no audio stream.")
    if max_duration_seconds is not None and duration > max_duration_seconds + 0.5:
        raise ConversionFailed(
            "FILE_TOO_LARGE",
            "The media is longer than this instance allows.",
        )

    size_bytes = _int(format_info.get("size"))
    if size_bytes is None:
        try:
            size_bytes = path.stat().st_size
        except OSError:
            size_bytes = 0

    return AVProbe(
        format_id=expected_format,
        mime=MIME_BY_FORMAT.get(expected_format, "application/octet-stream"),
        category="video" if video else "audio",
        duration_seconds=round(duration, 3),
        size_bytes=size_bytes,
        format_name=str(format_info.get("format_name") or ""),
        has_video=bool(video),
        has_audio=bool(audio),
        video=tuple(video),
        audio=tuple(audio),
        subtitle_streams=subtitles,
        chapters=chapters,
        bit_rate=_int(format_info.get("bit_rate")),
    )


def verify_av_output(
    output: Path,
    *,
    source: AVProbe,
    source_path: Path,
    target: str,
    target_category: str,
    copy_streams: bool = False,
    bit_exact_audio: bool = False,
    ffmpeg_path: str | None = None,
) -> AVProbe:
    probe = probe_av(output, expected_format=target, corrupt_code="OUTPUT_CORRUPT")
    if target_category in _AUDIO_CATEGORIES:
        if not probe.has_audio:
            raise ConversionFailed("OUTPUT_CORRUPT", "The output has no audio stream.")
    elif target_category in _VIDEO_CATEGORIES:
        if not probe.has_video:
            raise ConversionFailed("OUTPUT_CORRUPT", "The output has no video stream.")
        if source.has_audio and not probe.has_audio:
            raise ConversionFailed("OUTPUT_CORRUPT", "The output lost the source audio track.")

    tolerance = max(2.5, min(10.0, source.duration_seconds * 0.02))
    duration_delta = abs(probe.duration_seconds - source.duration_seconds)
    if source.duration_seconds > 0 and duration_delta > tolerance:
        raise ConversionFailed(
            "OUTPUT_CORRUPT",
            "The output duration differs too much from the input.",
        )
    if copy_streams:
        if source.video and probe.video:
            if source.video[0].get("codec") != probe.video[0].get("codec"):
                raise ConversionFailed(
                    "OUTPUT_CORRUPT", "The output video codec does not match the source."
                )
        if source.audio and probe.audio:
            if source.audio[0].get("codec") != probe.audio[0].get("codec"):
                raise ConversionFailed(
                    "OUTPUT_CORRUPT", "The output audio codec does not match the source."
                )
    if bit_exact_audio:
        if pcm_sha256(source_path, ffmpeg_path=ffmpeg_path) != pcm_sha256(
            output, ffmpeg_path=ffmpeg_path
        ):
            raise ConversionFailed(
                "OUTPUT_CORRUPT", "The lossless output is not sample-identical to the input."
            )
    return probe


def pcm_sha256(path: Path, *, ffmpeg_path: str | None = None) -> str:
    """Hash decoded PCM samples so lossless audio can be compared exactly."""
    settings = get_settings()
    resolved = resolve_binary(ffmpeg_path or settings.ffmpeg_path)
    if resolved is None:
        raise ConversionFailed("INTERNAL", "FFmpeg is not installed on this instance.")
    # Hash a high-precision decode so a 24-bit truncation cannot masquerade as
    # lossless. Stream the samples: a multi-hour file must not be buffered in
    # memory just to verify it.
    argv = [
        resolved,
        "-v",
        "error",
        "-i",
        str(path),
        "-map",
        "0:a:0",
        "-f",
        "s32le",
        "-acodec",
        "pcm_s32le",
        "-",
    ]
    deadline = time.monotonic() + 120
    try:
        process = subprocess.Popen(  # noqa: S603 - fixed argv, no shell
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=child_env(),
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except OSError as exc:
        raise ConversionFailed("INTERNAL", "The audio samples could not be read.") from exc

    digest = hashlib.sha256()
    total = 0
    assert process.stdout is not None
    try:
        while True:
            if time.monotonic() > deadline:
                process.kill()
                raise ConversionFailed(
                    "PROCESSING_TIMEOUT", "The audio sample check timed out.", transient=True
                )
            chunk = process.stdout.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            digest.update(chunk)
        returncode = process.wait(timeout=5)
    except BaseException:
        if process.poll() is None:
            process.kill()
        raise
    if returncode != 0 or total == 0:
        raise ConversionFailed("OUTPUT_CORRUPT", "The audio stream could not be decoded.")
    return digest.hexdigest()
