"""Capability document and endpoint contract."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.capabilities import (
    CapabilityDocument,
    CapabilityError,
    Losslessness,
    load_capabilities,
    parse_capabilities,
)
from app.core.config import Settings
from app.media.tools import missing_av_tools

REPO_ROOT = Path(__file__).resolve().parents[3]
CAPABILITIES_PATH = REPO_ROOT / "apps" / "api" / "capabilities.yaml"


@pytest.fixture(scope="module")
def document() -> CapabilityDocument:
    return load_capabilities(Settings(environment="test"))


def test_capability_file_is_where_we_think_it_is() -> None:
    assert CAPABILITIES_PATH.is_file(), "capabilities.yaml must be committed with the API"


def test_endpoint_returns_the_document(client: TestClient) -> None:
    response = client.get("/api/v1/capabilities")

    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "OmniForge"
    assert body["stats"]["conversions_total"] > 0
    assert body["stats"]["conversions_available"] > 0
    usable = sum(
        1
        for category in body["categories"]
        if category["available"]
        for fmt in category["formats"]
        if fmt["available"]
    )
    assert body["stats"]["formats_available"] == usable
    assert body["supported_phase"] == 3


def test_every_pair_is_classified_exactly_once(document: CapabilityDocument) -> None:
    conversions = document.expand()
    keys = [
        (conversion.category, conversion.source, conversion.target) for conversion in conversions
    ]

    assert len(keys) == len(set(keys)), "duplicate source/target pairs in the matrix"
    for category in document.categories:
        expected = len(category.formats) * (len(category.formats) - 1)
        actual = sum(1 for conversion in conversions if conversion.category == category.id)
        assert actual == expected, f"{category.id}: expected {expected} pairs, found {actual}"


def test_no_pair_claims_lossless_without_a_rule(document: CapabilityDocument) -> None:
    """Spot-check the honesty rules that the product depends on."""
    index = {(c.category, c.source, c.target): c for c in document.expand()}

    assert index[("image", "png", "jpeg")].losslessness is Losslessness.LOSSY
    assert index[("image", "jpeg", "png")].losslessness is Losslessness.NO_ADDITIONAL_LOSS
    assert index[("image", "png", "webp")].losslessness is Losslessness.LOSSLESS
    assert index[("image", "png", "gif")].losslessness is Losslessness.DESTRUCTIVE
    assert index[("image", "png", "svg")].losslessness is Losslessness.UNSUPPORTED
    assert index[("audio", "wav", "flac")].losslessness is Losslessness.LOSSLESS
    assert index[("audio", "mp3", "flac")].losslessness is Losslessness.NO_ADDITIONAL_LOSS
    assert index[("video", "mp4", "mkv")].losslessness is Losslessness.COPY


def test_decode_only_formats_cannot_be_targets(document: CapabilityDocument) -> None:
    heic_targets = [conversion for conversion in document.expand() if conversion.target == "heic"]
    assert heic_targets, "HEIC should still be listed for transparency"
    assert all(not conversion.available for conversion in heic_targets)
    assert all(conversion.losslessness is Losslessness.UNSUPPORTED for conversion in heic_targets)


def test_unavailable_formats_are_never_offered(document: CapabilityDocument) -> None:
    unavailable = {
        fmt.id for category in document.categories for fmt in category.formats if not fmt.available
    }
    assert unavailable, "the document should expose planned-but-disabled formats"
    offered = {conversion.target for conversion in document.expand() if conversion.available}
    assert unavailable.isdisjoint(offered)


def test_unavailable_categories_are_never_offered(document: CapabilityDocument) -> None:
    disabled = {category.id for category in document.categories if not category.available}
    missing = missing_av_tools(Settings(environment="test"))
    if missing:
        assert {"audio", "video"} <= disabled
    else:
        assert "audio" not in disabled and "video" not in disabled
    assert all(
        not conversion.available
        for conversion in document.expand()
        if conversion.category in disabled
    )
    # They stay documented so the UI can explain what is coming, with a reason.
    for category in document.categories:
        if not category.available:
            assert category.reason


def test_svg_is_declared_but_disabled(document: CapabilityDocument) -> None:
    svg = document.format_of("svg")
    assert svg is not None
    assert svg.available is False
    expected = max(
        document.limits.max_upload_bytes[category.id]
        for category in document.categories
        if category.available
    )
    assert document.max_upload_bytes() == expected


def test_downloader_is_disabled_in_phase_one(document: CapabilityDocument) -> None:
    assert document.features.downloader.enabled is False
    assert document.features.downloader.adapters == []
    assert document.features.downloader.reason


def test_limits_cover_every_category(document: CapabilityDocument) -> None:
    categories = {category.id for category in document.categories}
    assert categories <= set(document.limits.max_upload_bytes)
    assert document.limits.chunk_size_bytes == 8 * 1024 * 1024
    assert document.limits.timeouts_seconds.video > document.limits.timeouts_seconds.image


def test_presets_are_ordered_and_complete(document: CapabilityDocument) -> None:
    ids = [preset.id for preset in document.presets]
    assert ids == ["original", "lossless", "high", "balanced", "small"]
    balanced = next(preset for preset in document.presets if preset.id == "balanced")
    assert balanced.params["video"]["x264_crf"] == 23
    assert balanced.lossless_only is False


def test_invalid_document_is_rejected() -> None:
    raw = """
version: "1"
name: broken
description: no categories
supported_phase: 1
presets: []
categories: []
limits: {}
"""
    with pytest.raises(CapabilityError):
        parse_capabilities(raw)


def test_rule_referencing_unknown_format_is_rejected() -> None:
    text = CAPABILITIES_PATH.read_text(encoding="utf-8")
    broken = text.replace('"png>webp"', '"png>notaformat"', 1)

    with pytest.raises(CapabilityError, match="unknown"):
        parse_capabilities(broken)


def test_missing_file_is_reported_clearly(tmp_path: Path) -> None:
    settings = Settings(
        environment="test",
        capabilities_path=str(tmp_path / "nope.yaml"),
    )
    with pytest.raises(CapabilityError, match="not found"):
        load_capabilities(settings)
