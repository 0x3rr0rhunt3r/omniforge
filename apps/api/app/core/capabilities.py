"""Capability document: the single source of truth for what OmniForge can do.

``capabilities.yaml`` is parsed and validated at startup. Invalid capability
data is a hard failure — the API must never advertise a conversion that the
worker cannot perform.

Losslessness vocabulary (used verbatim by the API, the UI and the docs):

``lossless``           sample/bit-exact relative to the input
``copy``               stream copy / remux: no decode, no re-encode
``no_additional_loss`` decoded and re-wrapped without a new lossy step
``lossy``              a new lossy encode happened
``destructive``        lossy **and** resolution/fps/channels/alpha/colour reduced
``unsupported``        not offered
"""

from __future__ import annotations

import functools
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from app.core.config import Settings

CategoryId = Literal["image", "video", "audio", "document", "archive"]
FormatKind = Literal["raster", "vector", "video", "audio", "document", "archive"]


class Losslessness(StrEnum):
    LOSSLESS = "lossless"
    COPY = "copy"
    NO_ADDITIONAL_LOSS = "no_additional_loss"
    LOSSY = "lossy"
    DESTRUCTIVE = "destructive"
    UNSUPPORTED = "unsupported"


# Attribute names on Rules, in precedence order (highest first).
RULE_KINDS: tuple[str, ...] = (
    "unsupported",
    "lossless",
    "stream_copy",
    "no_additional_loss",
    "destructive",
)


class CapabilityError(ValueError):
    """Raised when the capability document is missing or internally inconsistent."""


class Format(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=24, pattern=r"^[a-z0-9]+$")
    label: str = Field(min_length=1, max_length=48)
    kind: FormatKind
    extensions: list[str] = Field(min_length=1)
    mimes: list[str] = Field(min_length=1)
    alpha: bool = False
    animation: bool = False
    available: bool = True
    decode_only: bool = False
    tool: str | None = None
    notes: str | None = None

    @model_validator(mode="after")
    def _check_extensions(self) -> Format:
        for ext in self.extensions:
            if not ext.startswith(".") or len(ext) < 2:
                raise ValueError(f"format '{self.id}': extension '{ext}' must start with '.'")
        if self.decode_only and not self.available:
            raise ValueError(f"format '{self.id}' cannot be both decode_only and unavailable")
        return self


class Category(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: CategoryId
    label: str
    default_losslessness: Losslessness = Losslessness.LOSSY
    #: Categories are declared in the document before they are implemented so
    #: that the matrix stays honest about what is planned. Only an available
    #: category can accept uploads or jobs.
    available: bool = True
    reason: str | None = None
    formats: list[Format] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_ids(self) -> Category:
        seen: set[str] = set()
        for fmt in self.formats:
            if fmt.id in seen:
                raise ValueError(f"duplicate format id '{fmt.id}' in category '{self.id}'")
            seen.add(fmt.id)
        return self


class Rules(BaseModel):
    """Per-pair overrides. Patterns use ``source>target`` with ``*`` wildcards."""

    model_config = ConfigDict(extra="forbid")

    unsupported: list[str] = Field(default_factory=list)
    lossless: list[str] = Field(default_factory=list)
    # Deliberately not named `copy`: BaseModel.copy would be shadowed.
    stream_copy: list[str] = Field(default_factory=list)
    no_additional_loss: list[str] = Field(default_factory=list)
    destructive: list[str] = Field(default_factory=list)


class Preset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9_]+$")
    label: str
    description: str
    lossless_only: bool = False
    params: dict[str, dict[str, Any]] = Field(default_factory=dict)


class Timeouts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    image: int = Field(gt=0)
    audio: int = Field(gt=0)
    video: int = Field(gt=0)
    document: int = Field(gt=0)
    download: int = Field(gt=0)


class Limits(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_upload_bytes: dict[CategoryId, int]
    max_image_pixels: int = Field(gt=0)
    max_video_duration_seconds: int = Field(gt=0)
    max_document_pages: int = Field(gt=0)
    max_archive_entries: int = Field(gt=0)
    max_archive_uncompressed_bytes: int = Field(gt=0)
    max_archive_ratio: int = Field(gt=0)
    session_quota_bytes: int = Field(gt=0)
    session_jobs_per_day: int = Field(gt=0)
    uploads_per_hour: int = Field(gt=0)
    concurrent_jobs_per_session: int = Field(gt=0)
    global_queue_depth: int = Field(gt=0)
    output_ttl_seconds: int = Field(gt=0)
    chunk_size_bytes: int = Field(gt=0)
    download_max_bytes: int = Field(gt=0)
    download_max_redirects: int = Field(gt=0)
    timeouts_seconds: Timeouts


class FeatureFlag(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    reason: str | None = None
    adapters: list[str] = Field(default_factory=list)


class Features(BaseModel):
    model_config = ConfigDict(extra="forbid")

    downloader: FeatureFlag = Field(default_factory=FeatureFlag)
    documents: FeatureFlag = Field(default_factory=FeatureFlag)
    archives: FeatureFlag = Field(default_factory=FeatureFlag)


class Conversion(BaseModel):
    """One expanded source→target pair."""

    category: CategoryId
    source: str
    target: str
    losslessness: Losslessness
    available: bool
    requires: list[str] = Field(default_factory=list)
    note: str | None = None


class ConversionStats(BaseModel):
    formats_total: int
    formats_available: int
    conversions_total: int
    conversions_available: int


class CapabilityDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str
    name: str
    description: str
    supported_phase: int = Field(ge=0)
    presets: list[Preset] = Field(min_length=1)
    categories: list[Category] = Field(min_length=1)
    rules: dict[str, Rules] = Field(default_factory=dict)
    limits: Limits
    features: Features = Field(default_factory=Features)

    @model_validator(mode="after")
    def _consistency(self) -> CapabilityDocument:
        category_ids = {category.id for category in self.categories}
        known_ids = {fmt.id for category in self.categories for fmt in category.formats}
        all_ids = [fmt.id for category in self.categories for fmt in category.formats]

        if len(all_ids) != len(set(all_ids)):
            duplicates = sorted({fid for fid in all_ids if all_ids.count(fid) > 1})
            raise ValueError(f"format ids must be globally unique, duplicated: {duplicates}")

        for preset_id in [preset.id for preset in self.presets]:
            if [p.id for p in self.presets].count(preset_id) > 1:
                raise ValueError(f"duplicate preset id '{preset_id}'")

        for category_id, rules in self.rules.items():
            if category_id not in category_ids:
                raise ValueError(f"rules reference unknown category '{category_id}'")
            for kind in RULE_KINDS:
                for pattern in getattr(rules, kind):
                    self._validate_pattern(pattern, known_ids, category_id)

        missing_limits = category_ids - set(self.limits.max_upload_bytes)
        if missing_limits:
            raise ValueError(
                f"limits.max_upload_bytes missing categories: {sorted(missing_limits)}"
            )

        return self

    @staticmethod
    def _validate_pattern(pattern: str, known_ids: set[str], category: str) -> None:
        if ">" not in pattern:
            raise ValueError(f"rule pattern '{pattern}' must look like 'source>target'")
        source, target = pattern.split(">", 1)
        for side, label in ((source, "source"), (target, "target")):
            if side != "*" and side not in known_ids:
                raise ValueError(
                    f"rule '{pattern}' in category '{category}' references unknown {label} '{side}'"
                )
        if source == "*" and target == "*":
            raise ValueError("a rule cannot be '*>*'")

    def expand(self) -> list[Conversion]:
        """Expand the compact rule set into an explicit pair matrix."""
        conversions: list[Conversion] = []
        for category in self.categories:
            rules = self.rules.get(category.id, Rules())
            for source in category.formats:
                for target in category.formats:
                    if source.id == target.id:
                        continue
                    losslessness, note = self._classify(category, rules, source, target)
                    if not category.available:
                        note = category.reason or "This category is not available in this phase."
                    available = (
                        category.available
                        and source.available
                        and target.available
                        and not target.decode_only
                        and losslessness is not Losslessness.UNSUPPORTED
                    )
                    tools = sorted({tool for tool in (source.tool, target.tool) if tool})
                    conversions.append(
                        Conversion(
                            category=category.id,
                            source=source.id,
                            target=target.id,
                            losslessness=losslessness,
                            available=available,
                            requires=tools,
                            note=note,
                        )
                    )
        return conversions

    def category_of(self, format_id: str) -> Category | None:
        for category in self.categories:
            if any(fmt.id == format_id for fmt in category.formats):
                return category
        return None

    def format_of(self, format_id: str) -> Format | None:
        for category in self.categories:
            for fmt in category.formats:
                if fmt.id == format_id:
                    return fmt
        return None

    def preset_of(self, preset_id: str) -> Preset | None:
        return next((preset for preset in self.presets if preset.id == preset_id), None)

    def conversion_of(self, source_id: str, target_id: str) -> Conversion | None:
        return next(
            (
                conversion
                for conversion in self.expand()
                if conversion.source == source_id and conversion.target == target_id
            ),
            None,
        )

    def available_categories(self) -> list[Category]:
        return [category for category in self.categories if category.available]

    def max_upload_bytes(self) -> int:
        """Largest accepted upload across available categories (0 if none)."""
        return max(
            (self.limits.max_upload_bytes[category.id] for category in self.available_categories()),
            default=0,
        )

    def _classify(
        self,
        category: Category,
        rules: Rules,
        source: Format,
        target: Format,
    ) -> tuple[Losslessness, str | None]:
        if not target.available:
            return Losslessness.UNSUPPORTED, "Not available in this phase."
        if target.decode_only:
            return (
                Losslessness.UNSUPPORTED,
                f"{target.label} is decode-only on this instance (encoding is disabled).",
            )

        ordered: list[tuple[str, Losslessness]] = [
            ("unsupported", Losslessness.UNSUPPORTED),
            ("lossless", Losslessness.LOSSLESS),
            ("stream_copy", Losslessness.COPY),
            ("no_additional_loss", Losslessness.NO_ADDITIONAL_LOSS),
            ("destructive", Losslessness.DESTRUCTIVE),
        ]
        for attribute, result in ordered:
            for pattern in getattr(rules, attribute):
                if _matches(pattern, source.id, target.id):
                    return result, _rule_note(pattern)
        return category.default_losslessness, None

    def stats(self) -> ConversionStats:
        conversions = self.expand()
        formats = [(category, fmt) for category in self.categories for fmt in category.formats]
        return ConversionStats(
            formats_total=len(formats),
            formats_available=sum(
                1 for category, fmt in formats if category.available and fmt.available
            ),
            conversions_total=len(conversions),
            conversions_available=sum(1 for conversion in conversions if conversion.available),
        )


def _matches(pattern: str, source: str, target: str) -> bool:
    pattern_source, pattern_target = pattern.split(">", 1)
    return (pattern_source == "*" or pattern_source == source) and (
        pattern_target == "*" or pattern_target == target
    )


_RULE_NOTES: dict[str, str] = {
    "*>svg": "Raster-to-vector tracing is not a conversion and is not supported.",
    "png>webp": "Uses lossless WebP mode; output is usually larger than lossy WebP.",
    "gif>webp": "Frame palette and alpha are preserved exactly.",
    "*>gif": "Quantised to 256 colours with 1-bit alpha; expect visible banding.",
    "*>ico": "Target is capped at 256x256; larger sources are downscaled.",
    "mp4>mkv": "Container remux when codecs are compatible; otherwise a re-encode is planned.",
    "mkv>mp4": "Subtitles may need conversion or removal for MP4.",
    "webm>mkv": "VP8/VP9/AV1 streams can be copied into Matroska.",
}


def _rule_note(pattern: str) -> str | None:
    return _RULE_NOTES.get(pattern)


def parse_capabilities(raw: str) -> CapabilityDocument:
    try:
        payload = yaml.safe_load(raw)
    except yaml.YAMLError as exc:  # pragma: no cover - defensive
        raise CapabilityError(f"capabilities YAML is invalid: {exc}") from exc
    if not isinstance(payload, dict):
        raise CapabilityError("capabilities document must be a YAML mapping")
    try:
        return CapabilityDocument.model_validate(payload)
    except ValidationError as exc:
        errors = exc.errors()
        first = errors[0]["msg"] if errors else "unknown validation error"
        raise CapabilityError(f"capability document is invalid: {first}") from exc


def load_capabilities(settings: Settings) -> CapabilityDocument:
    path: Path = settings.capabilities_file
    if not path.is_file():
        raise CapabilityError(f"capability document not found: {path}")
    document = parse_capabilities(path.read_text(encoding="utf-8"))

    if document.features.downloader.enabled and not settings.downloader_enabled:
        raise CapabilityError(
            "capabilities advertise the downloader but OMNIFORGE_DOWNLOADER_ENABLED is false"
        )
    if settings.downloader_enabled and not document.features.downloader.enabled:
        raise CapabilityError(
            "OMNIFORGE_DOWNLOADER_ENABLED is true but the capability document does not "
            "advertise the downloader"
        )

    # Local import avoids a cycle: the codec registry itself reads the models.
    from app.media.codecs import ensure_image_codecs
    from app.media.tools import missing_av_tools

    ensure_image_codecs(document)

    # Audio/video is advertised only when the external toolchain is actually
    # available. This keeps the capability document honest on machines that
    # have not installed FFmpeg instead of accepting jobs that can never run.
    missing = missing_av_tools(settings)
    if missing:
        reason = (
            "Audio/video conversion needs FFmpeg/ffprobe; missing: "
            + ", ".join(missing)
            + ". Install the toolchain or set OMNIFORGE_FFMPEG_PATH/OMNIFORGE_FFPROBE_PATH."
        )
        for category in document.categories:
            if category.id in {"audio", "video"}:
                category.available = False
                category.reason = reason
    return document


@functools.lru_cache(maxsize=1)
def _cached_default_document() -> CapabilityDocument:
    from app.core.config import get_settings

    return load_capabilities(get_settings())


def default_capabilities() -> CapabilityDocument:
    """Load (once) using process settings. Used by tests and tooling."""
    return _cached_default_document()
