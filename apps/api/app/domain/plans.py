"""Capability-driven conversion planning.

The plan is computed before a job is accepted and returned to the client, so
the user sees the honest losslessness class and every caveat up front. It is
also persisted with the job; the worker re-derives it from the capability
document rather than trusting stored settings.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from app.core.capabilities import CapabilityDocument, Format, Losslessness
from app.core.errors import AppError
from app.media.av_options import AVSettings, build_av_settings
from app.media.options import SaveSettings, build_save_settings

#: Presets marked lossless-only may be used whenever no new lossy step is
#: introduced, including re-wrapping a decoded lossy source.
ACCEPTABLE_FOR_LOSSLESS_PRESETS: frozenset[Losslessness] = frozenset(
    {Losslessness.LOSSLESS, Losslessness.COPY, Losslessness.NO_ADDITIONAL_LOSS}
)


@dataclass(frozen=True)
class ConversionPlan:
    category: str
    source: str
    target: str
    preset: str
    mode: str
    losslessness: Losslessness
    warnings: tuple[str, ...] = field(default_factory=tuple)
    requires: tuple[str, ...] = field(default_factory=tuple)
    save: SaveSettings | AVSettings | None = None

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "category": self.category,
            "source": self.source,
            "target": self.target,
            "preset": self.preset,
            "mode": self.mode,
            "losslessness": self.losslessness.value,
            "warnings": list(self.warnings),
            "requires": list(self.requires),
            "estimated": {"duration_ms": None, "size_bytes": None},
        }
        if self.save is not None:
            payload["save"] = self.save.as_dict()
        return payload


def build_plan(
    document: CapabilityDocument,
    *,
    source: str,
    target: str,
    preset_id: str,
    preserve_metadata: bool = False,
    probe: Mapping[str, Any] | None = None,
) -> ConversionPlan:
    category = document.category_of(source)
    target_category = document.category_of(target)
    if category is None or target_category is None:
        raise AppError(
            "FILE_TYPE_REJECTED",
            "The source or target format is not known.",
            status_code=415,
            field="target_format",
        )
    if category.id != target_category.id:
        raise AppError(
            "VALIDATION_ERROR",
            "Cross-category conversion is not supported.",
            status_code=422,
            field="target_format",
        )
    if not category.available:
        raise AppError(
            "FILE_TYPE_REJECTED",
            category.reason or f"{category.label} conversion is not available yet.",
            status_code=415,
            field="target_format",
        )

    source_format = document.format_of(source)
    target_format = document.format_of(target)
    if source_format is None or target_format is None:  # pragma: no cover - ids validated above
        raise AppError("FILE_TYPE_REJECTED", "Unknown format.", status_code=415)

    if not source_format.available:
        raise AppError(
            "FILE_TYPE_REJECTED",
            f"{source_format.label} input is not enabled on this instance.",
            status_code=415,
            field="input_asset_id",
        )
    if not target_format.available:
        raise AppError(
            "FILE_TYPE_REJECTED",
            f"{target_format.label} output is not enabled on this instance.",
            status_code=415,
            field="target_format",
        )
    if target_format.decode_only:
        raise AppError(
            "FILE_TYPE_REJECTED",
            f"{target_format.label} is decode-only; encoding is disabled.",
            status_code=415,
            field="target_format",
        )

    conversion = document.conversion_of(source, target)
    if conversion is None or not conversion.available:
        detail = (
            conversion.note if conversion and conversion.note else "This conversion is not offered."
        )
        raise AppError(
            "UNSUPPORTED_CONVERSION",
            f"{source.upper()} to {target.upper()} is not supported. {detail}".strip(),
            status_code=415,
            field="target_format",
        )

    preset = document.preset_of(preset_id)
    if preset is None:
        raise AppError(
            "VALIDATION_ERROR",
            f"Unknown preset '{preset_id}'.",
            status_code=422,
            field="preset",
        )
    if preset.lossless_only and conversion.losslessness not in ACCEPTABLE_FOR_LOSSLESS_PRESETS:
        raise AppError(
            "VALIDATION_ERROR",
            f"The '{preset.label}' preset requires a lossless path; "
            f"{source.upper()} to {target.upper()} is {conversion.losslessness.value}.",
            status_code=422,
            field="preset",
        )

    losslessness = conversion.losslessness
    downgraded_from_lossless = False
    if category.id == "audio" and losslessness is Losslessness.LOSSLESS:
        bit_depth = _audio_bit_depth(probe)
        if bit_depth is not None and bit_depth > 24:
            # WAV/AIFF/FLAC targets store at most 24-bit integer samples. A
            # 32-bit or float source would silently lose low bits.
            losslessness = Losslessness.NO_ADDITIONAL_LOSS
            downgraded_from_lossless = True

    warnings: list[str]
    save: SaveSettings | AVSettings
    if category.id == "image":
        save = build_save_settings(
            preset,
            target=target,
            losslessness=losslessness,
            strip_metadata=not preserve_metadata,
        )
        warnings = _warnings(
            probe=probe,
            source=source_format,
            target=target_format,
            conversion_note=conversion.note,
            preserve_metadata=preserve_metadata,
            losslessness=losslessness,
        )
    else:
        try:
            save = build_av_settings(
                preset,
                category=category.id,
                target=target,
                losslessness=losslessness,
                strip_metadata=not preserve_metadata,
            )
        except ValueError as exc:
            raise AppError(
                "INTERNAL",
                "The audio/video toolchain is misconfigured for this conversion.",
                status_code=500,
            ) from exc
        warnings = _av_warnings(
            probe=probe,
            source=source_format,
            target=target_format,
            conversion_note=conversion.note,
            preserve_metadata=preserve_metadata,
            losslessness=losslessness,
            category=category.id,
        )
        if downgraded_from_lossless:
            warnings.append(
                "The source has more than 24 bits per sample; this target is not "
                "sample-exact and is reported as no additional loss."
            )

    mode = "copy" if losslessness is Losslessness.COPY else "transcode"

    return ConversionPlan(
        category=category.id,
        source=source,
        target=target,
        preset=preset.id,
        mode=mode,
        losslessness=losslessness,
        warnings=tuple(warnings),
        requires=tuple(conversion.requires),
        save=save,
    )


def _audio_bit_depth(probe: Mapping[str, Any] | None) -> int | None:
    if not probe:
        return None
    depths: list[int] = []
    for stream in probe.get("audio") or ():
        if not isinstance(stream, Mapping):
            continue
        raw = stream.get("bits_per_raw_sample") or stream.get("bits_per_sample")
        if isinstance(raw, int) and raw > 0:
            depths.append(raw)
        elif stream.get("sample_fmt") in {"flt", "dbl"}:
            depths.append(32 if stream.get("sample_fmt") == "flt" else 64)
    return max(depths) if depths else None


def _warnings(
    *,
    probe: Mapping[str, Any] | None,
    source: Format,
    target: Format,
    conversion_note: str | None,
    preserve_metadata: bool,
    losslessness: Losslessness,
) -> list[str]:
    warnings: list[str] = []
    if conversion_note:
        warnings.append(conversion_note)
    if source.id == "heic":
        warnings.append("HEIC is decoded on this instance; HEIC encoding is disabled.")

    has_alpha = bool(probe.get("has_alpha")) if probe else False
    if has_alpha and not target.alpha:
        warnings.append("Transparency will be flattened onto white.")
    if probe:
        frames = int(probe.get("frames") or 1)
        if frames > 1 and not target.animation:
            warnings.append("Only the first frame will be kept.")
        bit_depth = int(probe.get("bit_depth") or 8)
        if bit_depth > 8 and target.id not in {"png", "tiff"}:
            warnings.append("More than 8 bits per channel will be reduced to 8 bits.")
        if probe.get("orientation") not in (None, 1):
            warnings.append("The image will be rotated to its EXIF orientation.")
    if preserve_metadata:
        warnings.append("Metadata (including GPS location, if present) will be copied.")
    if target.id == "ico":
        warnings.append("ICO output is capped at 256x256 and may be downscaled.")
    if losslessness is Losslessness.LOSSLESS:
        warnings.append("Quality settings do not apply to a lossless conversion.")
    return warnings


def _av_warnings(
    *,
    probe: Mapping[str, Any] | None,
    source: Format,
    target: Format,
    conversion_note: str | None,
    preserve_metadata: bool,
    losslessness: Losslessness,
    category: str,
) -> list[str]:
    warnings: list[str] = []
    if conversion_note:
        warnings.append(conversion_note)
    if losslessness is Losslessness.COPY:
        warnings.append(
            "Streams are copied without re-encoding; if the target cannot hold a "
            "stream codec, the job fails rather than silently re-encoding."
        )
    if category == "video" and target.id in {"webm", "avi"}:
        warnings.append("Video is re-encoded for this container; quality depends on the preset.")
    if target.id == "avi":
        warnings.append("AVI is a legacy container with limited modern codec support.")
    if target.id == "webm":
        warnings.append("WebM uses VP9 video and Opus audio; other codecs are re-encoded.")
    if probe:
        audio_count = len(probe.get("audio") or ())
        subtitle_count = int(probe.get("subtitle_streams") or 0)
        if category == "video" and audio_count > 1 and target.id in {"mp4", "mov"}:
            warnings.append("Only the first audio track is kept for this target.")
        if subtitle_count and target.id in {"mp4", "mov", "webm"}:
            warnings.append("Subtitle streams are dropped for this target.")
        if subtitle_count and target.id == "mkv":
            warnings.append("Subtitle streams are copied without conversion.")
        duration = float(probe.get("duration_seconds") or 0)
        if duration >= 600:
            warnings.append("Long media can take several minutes and uses the full job timeout.")
    if preserve_metadata:
        warnings.append(
            "Container metadata and chapters are copied; track metadata still depends on FFmpeg."
        )
    if losslessness is Losslessness.LOSSLESS:
        warnings.append("Lossless audio is sample-exact but can be much larger than the source.")
    return warnings
