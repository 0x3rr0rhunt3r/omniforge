"""Validated audio/video save settings derived from presets.

As with images, the capability document supplies the numbers but this module
owns the allowlists. A malformed preset can reduce quality; it cannot inject an
arbitrary codec or command-line argument.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from app.core.capabilities import Losslessness, Preset
from app.core.config import get_settings

_VIDEO_TARGETS = {"mp4", "mov", "mkv", "webm", "avi"}
_AUDIO_TARGETS = {"mp3", "wav", "flac", "m4a", "ogg", "opus", "aiff"}
_AUDIO_CODEC_BY_TARGET = {
    "mp3": "libmp3lame",
    "wav": "pcm_s24le",
    "flac": "flac",
    "m4a": "aac",
    # This build may not ship libvorbis. Ogg Opus is a standards-compliant
    # fallback in the same container and plays as audio/ogg.
    "ogg": "libopus",
    "opus": "libopus",
    "aiff": "pcm_s24be",
}
_VIDEO_AUDIO_CODEC_BY_TARGET = {
    "mp4": "aac",
    "mov": "aac",
    "mkv": "aac",
    "webm": "libopus",
    "avi": "libmp3lame",
}
_SAFE_ENCODER = frozenset(
    {
        "libx264",
        "libopenh264",
        "libx265",
        "libvpx-vp9",
        "libvpx",
        "libaom-av1",
        "mpeg4",
        "ffv1",
        "aac",
        "libmp3lame",
        "libopus",
        "libvorbis",
        "flac",
        "pcm_s16le",
        "pcm_s16be",
        "pcm_s24le",
        "pcm_s24be",
    }
)


def _as_int(params: dict[str, object], key: str, default: int, low: int, high: int) -> int:
    value = params.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return min(max(value, low), high)


def _as_str(params: dict[str, object], key: str, default: str) -> str:
    value = params.get(key, default)
    return value if isinstance(value, str) else default


@dataclass(frozen=True)
class AVSettings:
    category: str
    target: str
    mode: str
    video_codec: str | None = None
    audio_codec: str | None = None
    crf: int = 23
    encoder_preset: str = "medium"
    audio_bitrate_kbps: int = 128
    strip_metadata: bool = True
    faststart: bool = False
    video_lossless: bool = False

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def build_av_settings(
    preset: Preset,
    *,
    category: str,
    target: str,
    losslessness: Losslessness,
    strip_metadata: bool,
) -> AVSettings:
    settings = get_settings()
    if category == "audio" and target not in _AUDIO_TARGETS:
        raise ValueError(f"unsupported audio target: {target}")
    if category == "video" and target not in _VIDEO_TARGETS:
        raise ValueError(f"unsupported video target: {target}")

    params = dict(preset.params.get(category, {}))
    copy = losslessness is Losslessness.COPY and category == "video"
    crf = _as_int(params, "x264_crf", 23, 0, 51)
    encoder_preset = _as_str(params, "x264_preset", "medium")
    allowed_presets = {
        "ultrafast",
        "superfast",
        "veryfast",
        "faster",
        "fast",
        "medium",
        "slow",
        "slower",
        "veryslow",
    }
    if encoder_preset not in allowed_presets:
        encoder_preset = "medium"
    bitrate = _as_int(params, "audio_bitrate_kbps", 128, 32, 512)

    if category == "audio":
        return AVSettings(
            category=category,
            target=target,
            mode="transcode",
            audio_codec=_checked(_AUDIO_CODEC_BY_TARGET[target]),
            crf=crf,
            encoder_preset=encoder_preset,
            audio_bitrate_kbps=bitrate,
            strip_metadata=strip_metadata,
        )

    if copy:
        return AVSettings(
            category=category,
            target=target,
            mode="copy",
            strip_metadata=strip_metadata,
            faststart=target in {"mp4", "mov"},
        )

    if target == "webm":
        video_codec = "libvpx-vp9"
    elif target == "avi":
        video_codec = "mpeg4"
    elif preset.id == "lossless" and target == "mkv":
        video_codec = "ffv1"
    else:
        video_codec = settings.ffmpeg_h264_encoder

    audio_codec = "flac" if video_codec == "ffv1" else _VIDEO_AUDIO_CODEC_BY_TARGET[target]
    return AVSettings(
        category=category,
        target=target,
        mode="transcode",
        video_codec=_checked(video_codec),
        audio_codec=_checked(audio_codec),
        crf=crf if video_codec not in {"mpeg4", "ffv1"} else 0,
        encoder_preset=encoder_preset,
        audio_bitrate_kbps=bitrate,
        strip_metadata=strip_metadata,
        faststart=target in {"mp4", "mov"},
        video_lossless=preset.id == "lossless" and video_codec not in {"mpeg4", "ffv1"},
    )


def _checked(codec: str) -> str:
    if codec not in _SAFE_ENCODER:
        raise ValueError(f"unsupported codec: {codec}")
    return codec
