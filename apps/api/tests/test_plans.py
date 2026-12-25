"""Capability-driven planning: policy, presets and warnings."""

from __future__ import annotations

import pytest

from app.core.capabilities import (
    CapabilityDocument,
    Losslessness,
    Preset,
    load_capabilities,
)
from app.core.config import Settings
from app.core.errors import AppError
from app.domain.plans import build_plan
from app.media.options import build_save_settings

PNG_PROBE = {
    "format_id": "png",
    "mime": "image/png",
    "width": 40,
    "height": 30,
    "mode": "RGBA",
    "frames": 1,
    "animated": False,
    "has_alpha": True,
    "bit_depth": 8,
    "has_icc": False,
    "orientation": None,
}


@pytest.fixture(scope="module")
def document() -> CapabilityDocument:
    return load_capabilities(Settings(environment="test"))


def plan(document: CapabilityDocument, **overrides: object):  # type: ignore[no-untyped-def]
    arguments: dict[str, object] = {
        "source": "png",
        "target": "webp",
        "preset_id": "balanced",
        "probe": PNG_PROBE,
    }
    arguments.update(overrides)
    return build_plan(document, **arguments)  # type: ignore[arg-type]


def test_png_to_webp_balanced_is_lossless_and_uses_lossless_webp(
    document: CapabilityDocument,
) -> None:
    result = plan(document)
    assert result.category == "image"
    assert result.losslessness is Losslessness.LOSSLESS
    assert result.mode == "transcode"
    assert result.save is not None
    assert result.save.webp_lossless is True


def test_original_preset_is_allowed_for_no_additional_loss(
    document: CapabilityDocument,
) -> None:
    result = plan(document, source="jpeg", target="png", preset_id="original")
    assert result.losslessness is Losslessness.NO_ADDITIONAL_LOSS


def test_original_preset_rejects_a_lossy_path(document: CapabilityDocument) -> None:
    with pytest.raises(AppError) as caught:
        plan(document, source="png", target="jpeg", preset_id="original")
    assert caught.value.status_code == 422
    assert caught.value.field == "preset"


def test_heic_is_a_valid_source_but_never_a_target(document: CapabilityDocument) -> None:
    source = plan(document, source="heic", target="png")
    assert any("HEIC" in warning for warning in source.warnings)

    with pytest.raises(AppError) as caught:
        plan(document, source="png", target="heic")
    assert caught.value.status_code == 415
    assert caught.value.field == "target_format"


def test_cross_category_conversion_is_rejected(document: CapabilityDocument) -> None:
    with pytest.raises(AppError) as caught:
        plan(document, source="png", target="mp4")
    assert caught.value.status_code == 422
    assert caught.value.field == "target_format"


def test_video_category_is_usable_or_reports_its_reason(
    document: CapabilityDocument,
) -> None:
    video = next(category for category in document.categories if category.id == "video")
    if video.available:
        result = plan(document, source="mp4", target="webm")
        assert result.category == "video"
        assert result.save is not None
    else:
        with pytest.raises(AppError) as caught:
            plan(document, source="mp4", target="webm")
        assert caught.value.status_code == 415
        assert video.reason and "FFmpeg" in video.reason


def test_disabled_format_is_rejected(document: CapabilityDocument) -> None:
    with pytest.raises(AppError) as caught:
        plan(document, source="svg", target="png")
    assert caught.value.status_code == 415


def test_same_format_is_not_a_conversion(document: CapabilityDocument) -> None:
    with pytest.raises(AppError) as caught:
        plan(document, source="png", target="png")
    assert caught.value.status_code == 415
    assert caught.value.code == "UNSUPPORTED_CONVERSION"


def test_unknown_preset_and_target_are_validation_errors(
    document: CapabilityDocument,
) -> None:
    with pytest.raises(AppError) as preset_error:
        plan(document, preset_id="ultra")
    assert preset_error.value.status_code == 422
    assert preset_error.value.field == "preset"

    with pytest.raises(AppError) as target_error:
        plan(document, target="jpeg2000")
    assert target_error.value.status_code == 415


def test_alpha_and_animation_warnings_are_reported(document: CapabilityDocument) -> None:
    transparent = plan(document, source="png", target="jpeg")
    assert any("Transparency" in warning for warning in transparent.warnings)

    animated = plan(
        document,
        source="gif",
        target="webp",
        probe={**PNG_PROBE, "format_id": "gif", "frames": 5, "animated": True},
    )
    assert any("first frame" in warning for warning in animated.warnings)


def test_metadata_preservation_is_explicit(document: CapabilityDocument) -> None:
    default = plan(document)
    preserved = plan(document, preserve_metadata=True)
    assert default.save is not None and default.save.strip_metadata is True
    assert preserved.save is not None and preserved.save.strip_metadata is False
    assert any("Metadata" in warning for warning in preserved.warnings)


def test_plan_serialises_without_paths(document: CapabilityDocument) -> None:
    payload = plan(document).as_dict()
    assert payload["losslessness"] == "lossless"
    assert payload["estimated"] == {"duration_ms": None, "size_bytes": None}
    assert "save" in payload
    flattened = repr(payload).lower()
    assert ":\\" not in flattened
    assert "/users/" not in flattened


def test_save_settings_clamp_out_of_range_numbers() -> None:
    preset = Preset(
        id="wild",
        label="Wild",
        description="out of range",
        params={
            "image": {
                "jpeg_quality": 9999,
                "png_compress_level": -4,
                "avif_speed": 77,
                "webp_method": "fast",
                "tiff_compression": "; rm -rf /",
            }
        },
    )
    settings = build_save_settings(
        preset, target="jpeg", losslessness=Losslessness.LOSSY, strip_metadata=True
    )
    assert settings.jpeg_quality == 100
    assert settings.png_compress_level == 0
    assert settings.avif_speed == 10
    assert settings.webp_method == 6
    assert settings.tiff_compression == "tiff_deflate"
