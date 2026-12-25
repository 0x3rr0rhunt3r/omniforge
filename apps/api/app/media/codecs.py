"""Image codec registry.

Phase 2 uses Pillow (with ``pillow-heif`` for HEIC decoding) as the only image
engine. The capability document is the source of truth for *policy*; this
module verifies that the installed Pillow build can actually implement the
formats the document marks as available. A mismatch fails startup instead of
advertising a conversion the worker cannot perform.
"""

from __future__ import annotations

import pillow_heif
from PIL import Image

from app.core.capabilities import CapabilityDocument, CapabilityError

# HEIC/HEIF decoding is registered explicitly; Pillow has no built-in HEIF
# support and silently fails to open the format otherwise.
pillow_heif.register_heif_opener()

#: capability format id -> Pillow plugin name
PIL_FORMAT_BY_ID: dict[str, str] = {
    "jpeg": "JPEG",
    "png": "PNG",
    "webp": "WEBP",
    "avif": "AVIF",
    "heic": "HEIF",
    "tiff": "TIFF",
    "gif": "GIF",
    "bmp": "BMP",
    "ico": "ICO",
}

MIME_BY_FORMAT: dict[str, str] = {
    "jpeg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "avif": "image/avif",
    "heic": "image/heic",
    "tiff": "image/tiff",
    "gif": "image/gif",
    "bmp": "image/bmp",
    "ico": "image/x-icon",
    # Audio/video. These are only advertised when the FFmpeg toolchain is
    # present; the mapping is kept here so uploads, output naming and MIME
    # headers share one source of truth.
    "mp4": "video/mp4",
    "mov": "video/quicktime",
    "mkv": "video/x-matroska",
    "webm": "video/webm",
    "avi": "video/x-msvideo",
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "flac": "audio/flac",
    "m4a": "audio/mp4",
    "ogg": "audio/ogg",
    "opus": "audio/opus",
    "aiff": "audio/aiff",
}

EXTENSION_BY_FORMAT: dict[str, str] = {
    "jpeg": ".jpg",
    "png": ".png",
    "webp": ".webp",
    "avif": ".avif",
    "heic": ".heic",
    "tiff": ".tiff",
    "gif": ".gif",
    "bmp": ".bmp",
    "ico": ".ico",
    "mp4": ".mp4",
    "mov": ".mov",
    "mkv": ".mkv",
    "webm": ".webm",
    "avi": ".avi",
    "mp3": ".mp3",
    "wav": ".wav",
    "flac": ".flac",
    "m4a": ".m4a",
    "ogg": ".ogg",
    "opus": ".opus",
    "aiff": ".aiff",
}


def _supported(read: bool) -> set[str]:
    Image.init()
    registry = Image.OPEN if read else Image.SAVE
    return {format_id for format_id, pil in PIL_FORMAT_BY_ID.items() if pil in registry}


def readable_formats() -> set[str]:
    return _supported(read=True)


def writable_formats() -> set[str]:
    return _supported(read=False)


def missing_image_formats(document: CapabilityDocument) -> list[str]:
    """Return capability ids the installed Pillow build cannot implement."""
    readable = readable_formats()
    writable = writable_formats()
    missing: list[str] = []
    for category in document.categories:
        if not category.available or category.id != "image":
            continue
        for fmt in category.formats:
            if not fmt.available or fmt.tool != "pillow":
                continue
            if fmt.id not in readable:
                missing.append(f"{fmt.id} (decode)")
            if not fmt.decode_only and fmt.id not in writable:
                missing.append(f"{fmt.id} (encode)")
    return missing


def ensure_image_codecs(document: CapabilityDocument) -> None:
    missing = missing_image_formats(document)
    if missing:
        raise CapabilityError(
            "the installed Pillow build cannot implement advertised formats: "
            + ", ".join(sorted(set(missing)))
        )
