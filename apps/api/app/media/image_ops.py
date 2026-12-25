"""Pillow-backed image probing, conversion and verification.

The converter runs in a child process (see :mod:`app.media.runner`), so a crash
or a runaway decode cannot take the worker down with it. This module contains
the pure operations the child performs and the parent re-uses for probing
uploads and verifying outputs.

Resource policy:
* pixels are bounded *before* decoding (header dimensions);
* ``Image.MAX_IMAGE_PIXELS`` is disabled because we implement the check
  ourselves and want one consistent limit from ``capabilities.yaml``;
* no upscaling ever happens (ICO excepted: it is capped at 256 px).
"""

from __future__ import annotations

import os
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from app.core.errors import ConversionFailed
from app.media.codecs import MIME_BY_FORMAT
from app.media.options import SaveSettings

Image.MAX_IMAGE_PIXELS = None  # explicit dimension checks below are the policy

_PIL_TO_ID: dict[str, str] = {
    "JPEG": "jpeg",
    "MPO": "jpeg",  # multi-picture JPEG is still a JPEG stream
    "PNG": "png",
    "WEBP": "webp",
    "AVIF": "avif",
    "HEIF": "heic",
    "TIFF": "tiff",
    "GIF": "gif",
    "BMP": "bmp",
    "ICO": "ico",
}

_ALPHA_MODES = {"RGBA", "LA", "PA", "RGBa", "La"}
_SIXTEEN_BIT_MODES = {"I;16", "I;16B", "I;16L", "I;16N"}


@dataclass(frozen=True)
class ImageProbe:
    format_id: str
    mime: str
    width: int
    height: int
    mode: str
    frames: int
    animated: bool
    has_alpha: bool
    bit_depth: int
    has_icc: bool
    orientation: int | None

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def probe_image(
    path: Path,
    *,
    max_pixels: int,
    expected_format: str | None = None,
    corrupt_code: str = "FILE_CORRUPT",
) -> ImageProbe:
    """Fully decode ``path`` and return metadata, or raise ``ConversionFailed``."""
    try:
        with Image.open(path) as image:
            pil_format = image.format or ""
            format_id = _PIL_TO_ID.get(pil_format)
            if format_id is None:
                raise ConversionFailed(
                    "FILE_TYPE_REJECTED", "The file is not a supported image format."
                )
            if expected_format is not None and format_id != expected_format:
                raise ConversionFailed(
                    "FILE_TYPE_REJECTED",
                    "The file contents do not match the detected container.",
                )

            width, height = image.size
            if width <= 0 or height <= 0:
                raise ConversionFailed("FILE_CORRUPT", "The image has invalid dimensions.")
            if width * height > max_pixels:
                raise ConversionFailed(
                    "FILE_TOO_LARGE",
                    f"The image exceeds the {max_pixels:,} pixel limit.",
                )

            mode = image.mode
            frames = int(getattr(image, "n_frames", 1) or 1)
            animated = bool(getattr(image, "is_animated", False))
            has_alpha = mode in _ALPHA_MODES or "transparency" in image.info
            bit_depth = 16 if mode in _SIXTEEN_BIT_MODES else (32 if mode in {"I", "F"} else 8)
            has_icc = bool(image.info.get("icc_profile"))
            try:
                orientation = image.getexif().get(0x0112)
            except Exception:  # pragma: no cover - malformed EXIF must not fail a probe
                orientation = None

            # `load()` is the real integrity check: truncated or malformed pixel
            # data raises here rather than being detected by the sniffing step.
            image.load()

    except ConversionFailed:
        raise
    except Image.DecompressionBombError as exc:  # pragma: no cover - disabled above
        raise ConversionFailed("FILE_TOO_LARGE", "The image exceeds the pixel limit.") from exc
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise ConversionFailed(corrupt_code, "The image could not be decoded.") from exc

    return ImageProbe(
        format_id=format_id,
        mime=MIME_BY_FORMAT.get(format_id, "application/octet-stream"),
        width=width,
        height=height,
        mode=mode,
        frames=frames,
        animated=animated,
        has_alpha=has_alpha,
        bit_depth=bit_depth,
        has_icc=has_icc,
        orientation=int(orientation) if isinstance(orientation, int) else None,
    )


def convert_image(
    src: Path,
    dst: Path,
    settings: SaveSettings,
    *,
    max_pixels: int,
) -> None:
    """Convert ``src`` to ``dst``. Writes atomically; never upscales."""
    if settings.target not in MIME_BY_FORMAT:
        raise ConversionFailed("UNSUPPORTED_CONVERSION", "Unsupported target format.")
    if src.resolve() == dst.resolve():
        raise ConversionFailed("INTERNAL", "Source and destination are the same file.")

    try:
        with Image.open(src) as opened:
            width, height = opened.size
            if width * height > max_pixels:
                raise ConversionFailed("FILE_TOO_LARGE", "The image exceeds the pixel limit.")
            opened.load()

            orientation = _orientation(opened)
            if orientation and orientation != 1:
                image = ImageOps.exif_transpose(opened)
            else:
                image = opened.copy()

            has_alpha = image.mode in _ALPHA_MODES or "transparency" in image.info
            icc = image.info.get("icc_profile") if settings.keep_icc else None
            exif = None if settings.strip_metadata else _exif_bytes(image, orientation)

            prepared = _prepare_for_target(image, settings.target, has_alpha)
            kwargs = _save_kwargs(settings, prepared, icc, exif)
    except ConversionFailed:
        raise
    except MemoryError as exc:
        raise ConversionFailed("OUT_OF_MEMORY", "The image is too large to convert.") from exc
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        # Decode failures are a property of the input, not of the encoder.
        raise ConversionFailed("FILE_CORRUPT", "The image could not be decoded.") from exc

    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        temporary = dst.with_name(f".{dst.name}.{uuid.uuid4().hex}.tmp")
        try:
            prepared.save(temporary, format=_pil_format(settings.target), **kwargs)
            if temporary.stat().st_size <= 0:
                raise ConversionFailed("OUTPUT_CORRUPT", "The converter wrote an empty file.")
            os.replace(temporary, dst)
        finally:
            temporary.unlink(missing_ok=True)
    except ConversionFailed:
        raise
    except MemoryError as exc:
        raise ConversionFailed("OUT_OF_MEMORY", "The image is too large to convert.") from exc
    except (OSError, ValueError, SyntaxError) as exc:
        raise ConversionFailed("CONVERSION_FAILED", "The image could not be converted.") from exc


def verify_output(
    output: Path,
    *,
    source: ImageProbe,
    target: str,
    max_pixels: int,
) -> ImageProbe:
    """Re-open the output and assert the invariants the plan promised."""
    result = probe_image(
        output,
        max_pixels=max_pixels,
        corrupt_code="OUTPUT_CORRUPT",
    )
    if result.format_id != target:
        raise ConversionFailed(
            "OUTPUT_MISMATCH",
            "The output container does not match the requested target.",
        )
    if target != "ico" and (result.width, result.height) != (source.width, source.height):
        raise ConversionFailed(
            "OUTPUT_MISMATCH",
            "The output dimensions do not match the source.",
        )
    if target == "ico" and max(result.width, result.height) > 256:
        raise ConversionFailed("OUTPUT_MISMATCH", "ICO output exceeds 256 px.")
    return result


def _prepare_for_target(image: Image.Image, target: str, has_alpha: bool) -> Image.Image:
    if target == "gif":
        return _prepare_gif(image, has_alpha)
    if target == "ico":
        return _prepare_ico(image, has_alpha)
    if target == "jpeg":
        return _flatten(image, has_alpha).convert("RGB")
    if target in {"png", "tiff"} and image.mode in _SIXTEEN_BIT_MODES:
        return image
    if target == "bmp":
        # Pillow writes 24-bit BMP, so alpha cannot survive; capabilities.yaml
        # documents BMP as alpha-less for that reason.
        return _flatten(image, has_alpha).convert("RGB")
    if image.mode == "CMYK":
        return image.convert("RGB")
    if image.mode in {"I", "F"}:
        return image.convert("L")
    if has_alpha:
        return image if image.mode == "RGBA" else image.convert("RGBA")
    if image.mode not in {"RGB", "L", "1"}:
        return image.convert("RGB")
    return image


def _flatten(image: Image.Image, has_alpha: bool) -> Image.Image:
    if not has_alpha:
        return image
    rgba = image.convert("RGBA")
    background = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    background.alpha_composite(rgba)
    return background.convert("RGB")


def _prepare_gif(image: Image.Image, has_alpha: bool) -> Image.Image:
    if has_alpha:
        rgba = image.convert("RGBA")
        if rgba.getchannel("A").getextrema()[0] == 255:
            return rgba.convert("RGB").quantize(colors=256, method=Image.Quantize.MEDIANCUT)
        transparent = rgba.getchannel("A").point(lambda value: 255 if value == 0 else 0)
        palette = rgba.convert("RGB").quantize(colors=255, method=Image.Quantize.FASTOCTREE)
        palette.paste(255, mask=transparent)
        palette.info["transparency"] = 255
        return palette
    return image.convert("RGB").quantize(colors=256, method=Image.Quantize.MEDIANCUT)


def _prepare_ico(image: Image.Image, has_alpha: bool) -> Image.Image:
    prepared = image.convert("RGBA") if has_alpha else image.convert("RGB")
    width, height = prepared.size
    longest = max(width, height)
    if longest > 256:
        scale = 256 / longest
        size = (max(1, round(width * scale)), max(1, round(height * scale)))
        prepared = prepared.resize(size, Image.Resampling.LANCZOS)
    return prepared


def _pil_format(target: str) -> str:
    mapping = {
        "jpeg": "JPEG",
        "png": "PNG",
        "webp": "WEBP",
        "avif": "AVIF",
        "tiff": "TIFF",
        "gif": "GIF",
        "bmp": "BMP",
        "ico": "ICO",
    }
    return mapping[target]


def _save_kwargs(
    settings: SaveSettings,
    image: Image.Image,
    icc: bytes | None,
    exif: bytes | None,
) -> dict[str, object]:
    target = settings.target
    kwargs: dict[str, object] = {}

    if target == "jpeg":
        kwargs.update(
            quality=settings.jpeg_quality,
            subsampling=settings.jpeg_subsampling,
            optimize=True,
            progressive=True,
        )
    elif target == "png":
        kwargs.update(compress_level=settings.png_compress_level, optimize=True)
    elif target == "webp":
        kwargs.update(method=settings.webp_method)
        if settings.webp_lossless:
            # `exact` keeps RGB values under fully transparent pixels intact;
            # without it lossless WebP may rewrite them.
            kwargs.update(lossless=True, exact=True)
        else:
            kwargs.update(quality=settings.webp_quality)
    elif target == "avif":
        kwargs.update(quality=settings.avif_quality, speed=settings.avif_speed)
    elif target == "tiff":
        kwargs.update(compression=settings.tiff_compression)
    elif target == "gif":
        kwargs.update(optimize=True)
        if "transparency" in image.info:
            kwargs.update(transparency=image.info["transparency"])
    elif target == "ico":
        kwargs.update(sizes=[image.size])

    # ICC is colour data, not identifying metadata: keep it whenever the
    # container supports it, even when EXIF/GPS is stripped.
    if icc and target in {"jpeg", "png", "webp", "avif", "tiff"}:
        kwargs.update(icc_profile=icc)
    # EXIF is identifying (GPS, serial numbers); only pass it through when the
    # caller explicitly asked to preserve metadata.
    if exif and target in {"jpeg", "png", "webp", "tiff"}:
        kwargs.update(exif=exif)
    return kwargs


def _orientation(image: Image.Image) -> int:
    try:
        value = image.getexif().get(0x0112)
    except Exception:  # pragma: no cover - malformed EXIF
        return 0
    return int(value) if isinstance(value, int) else 0


def _exif_bytes(image: Image.Image, orientation: int) -> bytes | None:
    try:
        exif = image.getexif()
    except Exception:  # pragma: no cover - malformed EXIF
        return None
    if orientation:
        exif.pop(0x0112, None)
    try:
        payload = exif.tobytes()
    except Exception:  # pragma: no cover - malformed EXIF
        return None
    return payload or None
