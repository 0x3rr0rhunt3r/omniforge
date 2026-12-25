"""Image save settings derived from presets.

Only validated integers and closed enums reach the converter. Presets come from
``capabilities.yaml``; values outside a safe range are clamped rather than
passed through, so a bad configuration can degrade quality but cannot corrupt a
process argument.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from app.core.capabilities import Losslessness, Preset

SUBSAMPLING_BY_LABEL: dict[str, int] = {"4:4:4": 0, "4:2:2": 1, "4:2:0": 2}
TIFF_COMPRESSIONS = frozenset({"tiff_deflate", "tiff_lzw", "packbits", "raw"})


@dataclass(frozen=True)
class SaveSettings:
    target: str
    jpeg_quality: int = 82
    jpeg_subsampling: int = 2
    webp_quality: int = 80
    webp_method: int = 6
    webp_lossless: bool = False
    avif_quality: int = 50
    avif_speed: int = 6
    png_compress_level: int = 9
    tiff_compression: str = "tiff_deflate"
    strip_metadata: bool = True
    keep_icc: bool = True

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def _as_int(params: dict[str, object], key: str, default: int, low: int, high: int) -> int:
    value = params.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return min(max(value, low), high)


def _as_bool(params: dict[str, object], key: str, default: bool) -> bool:
    value = params.get(key, default)
    return value if isinstance(value, bool) else default


def build_save_settings(
    preset: Preset,
    *,
    target: str,
    losslessness: Losslessness,
    strip_metadata: bool,
) -> SaveSettings:
    params: dict[str, object] = dict(preset.params.get("image", {}))

    subsampling_label = params.get("jpeg_subsampling", "4:2:0")
    subsampling = (
        SUBSAMPLING_BY_LABEL.get(subsampling_label, 2) if isinstance(subsampling_label, str) else 2
    )

    compression = params.get("tiff_compression", "tiff_deflate")
    if not isinstance(compression, str) or compression not in TIFF_COMPRESSIONS:
        compression = "tiff_deflate"

    webp_lossless = _as_bool(params, "webp_lossless", False) or (
        losslessness is Losslessness.LOSSLESS and target == "webp"
    )

    return SaveSettings(
        target=target,
        jpeg_quality=_as_int(params, "jpeg_quality", 82, 1, 100),
        jpeg_subsampling=subsampling,
        webp_quality=_as_int(params, "webp_quality", 80, 1, 100),
        webp_method=_as_int(params, "webp_method", 6, 0, 6),
        webp_lossless=webp_lossless,
        avif_quality=_as_int(params, "avif_quality", 50, 1, 100),
        avif_speed=_as_int(params, "avif_speed", 6, 0, 10),
        png_compress_level=_as_int(params, "png_compress_level", 9, 0, 9),
        tiff_compression=compression,
        strip_metadata=strip_metadata,
        keep_icc=True,
    )
