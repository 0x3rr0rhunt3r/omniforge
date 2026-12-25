"""Image decoding, conversion and output verification (real Pillow codecs)."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from app.core.errors import ConversionFailed
from app.media.image_ops import convert_image, probe_image, verify_output
from app.media.options import SaveSettings
from app.media.sniff import sniff_bytes

MAX_PIXELS = 4_000_000

TARGETS = ("jpeg", "png", "webp", "avif", "tiff", "gif", "bmp", "ico")
SOURCES = ("jpeg", "webp", "avif", "tiff", "gif", "bmp", "ico", "heic")


def gradient(size: tuple[int, int] = (64, 48)) -> Image.Image:
    image = Image.new("RGBA", size)
    for y in range(size[1]):
        for x in range(size[0]):
            alpha = 0 if (x < size[0] // 4 and y < size[1] // 4) else 255
            image.putpixel((x, y), (x * 4 % 256, y * 5 % 256, (x + y) * 3 % 256, alpha))
    return image


def make_source(directory: Path, format_id: str) -> Path:
    path = directory / f"source.{format_id}"
    image = gradient()
    if format_id == "jpeg":
        image.convert("RGB").save(path, format="JPEG", quality=90)
    elif format_id == "png":
        image.save(path, format="PNG")
    elif format_id == "webp":
        image.save(path, format="WEBP", quality=90)
    elif format_id == "avif":
        image.save(path, format="AVIF", quality=80, speed=8)
    elif format_id == "tiff":
        image.save(path, format="TIFF")
    elif format_id == "gif":
        image.convert("RGB").save(path, format="GIF")
    elif format_id == "bmp":
        image.convert("RGB").save(path, format="BMP")
    elif format_id == "ico":
        image.save(path, format="ICO", sizes=[(64, 48)])
    elif format_id == "heic":
        image.save(path, format="HEIF", quality=80)
    else:  # pragma: no cover - parametrisation is closed
        raise AssertionError(format_id)
    return path


def test_probe_reports_geometry_and_alpha(tmp_path: Path) -> None:
    path = make_source(tmp_path, "png")
    probe = probe_image(path, max_pixels=MAX_PIXELS)
    assert (probe.width, probe.height) == (64, 48)
    assert probe.format_id == "png"
    assert probe.has_alpha is True
    assert probe.bit_depth == 8
    assert probe.frames == 1


@pytest.mark.parametrize("target", TARGETS)
def test_png_converts_to_every_target(tmp_path: Path, target: str) -> None:
    source_path = make_source(tmp_path, "png")
    source = probe_image(source_path, max_pixels=MAX_PIXELS)
    destination = tmp_path / f"out.{target}"

    convert_image(source_path, destination, SaveSettings(target=target), max_pixels=MAX_PIXELS)
    output = verify_output(destination, source=source, target=target, max_pixels=MAX_PIXELS)

    assert output.format_id == target
    assert destination.stat().st_size > 0
    if target == "ico":
        assert max(output.width, output.height) <= 256
    else:
        assert (output.width, output.height) == (64, 48)
    assert sniff_bytes(destination.read_bytes()[:4096]) is not None


@pytest.mark.parametrize("source_format", SOURCES)
def test_every_source_converts_to_png(tmp_path: Path, source_format: str) -> None:
    source_path = make_source(tmp_path, source_format)
    source = probe_image(source_path, max_pixels=MAX_PIXELS)
    destination = tmp_path / "out.png"

    convert_image(source_path, destination, SaveSettings(target="png"), max_pixels=MAX_PIXELS)
    output = verify_output(destination, source=source, target="png", max_pixels=MAX_PIXELS)

    assert output.format_id == "png"
    assert (output.width, output.height) == (source.width, source.height)


def test_transparency_is_flattened_onto_white_for_jpeg(tmp_path: Path) -> None:
    source_path = tmp_path / "transparent.png"
    Image.new("RGBA", (32, 32), (255, 0, 0, 0)).save(source_path, format="PNG")
    destination = tmp_path / "out.jpg"

    convert_image(source_path, destination, SaveSettings(target="jpeg"), max_pixels=MAX_PIXELS)
    with Image.open(destination) as image:
        red, green, blue = image.convert("RGB").getpixel((0, 0))
    assert min(red, green, blue) > 240


def test_lossless_webp_preserves_pixels_and_alpha(tmp_path: Path) -> None:
    source_path = tmp_path / "source.png"
    original = gradient((32, 24))
    original.save(source_path, format="PNG")
    destination = tmp_path / "out.webp"

    convert_image(
        source_path,
        destination,
        SaveSettings(target="webp", webp_lossless=True),
        max_pixels=MAX_PIXELS,
    )
    with Image.open(destination) as image:
        assert image.convert("RGBA").tobytes() == original.tobytes()


def test_metadata_is_stripped_by_default(tmp_path: Path) -> None:
    source_path = tmp_path / "with_exif.jpg"
    exif = Image.Exif()
    exif[0x013B] = "Secret Artist"  # Artist
    gradient().convert("RGB").save(source_path, format="JPEG", exif=exif.tobytes())

    destination = tmp_path / "out.png"
    convert_image(
        source_path,
        destination,
        SaveSettings(target="png", strip_metadata=True),
        max_pixels=MAX_PIXELS,
    )
    with Image.open(destination) as image:
        assert image.getexif().get(0x013B) is None


def test_metadata_can_be_preserved_on_request(tmp_path: Path) -> None:
    source_path = tmp_path / "with_exif.jpg"
    exif = Image.Exif()
    exif[0x013B] = "Kept Artist"
    gradient().convert("RGB").save(source_path, format="JPEG", exif=exif.tobytes())

    destination = tmp_path / "out.png"
    convert_image(
        source_path,
        destination,
        SaveSettings(target="png", strip_metadata=False),
        max_pixels=MAX_PIXELS,
    )
    with Image.open(destination) as image:
        assert image.getexif().get(0x013B) == "Kept Artist"


def test_icc_profile_is_kept_even_when_metadata_is_stripped(tmp_path: Path) -> None:
    from PIL import ImageCms

    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    source_path = tmp_path / "icc.png"
    gradient().save(source_path, format="PNG", icc_profile=profile)
    destination = tmp_path / "out.jpg"

    convert_image(source_path, destination, SaveSettings(target="jpeg"), max_pixels=MAX_PIXELS)
    with Image.open(destination) as image:
        assert image.info.get("icc_profile")


def test_exif_orientation_is_applied_to_pixels(tmp_path: Path) -> None:
    source_path = tmp_path / "rotated.jpg"
    exif = Image.Exif()
    exif[0x0112] = 6  # rotate 90 degrees clockwise for display
    Image.new("RGB", (40, 20), (20, 40, 60)).save(source_path, format="JPEG", exif=exif.tobytes())
    probe = probe_image(source_path, max_pixels=MAX_PIXELS)
    assert probe.orientation == 6

    destination = tmp_path / "upright.png"
    convert_image(source_path, destination, SaveSettings(target="png"), max_pixels=MAX_PIXELS)
    with Image.open(destination) as image:
        assert image.size == (20, 40)


def test_pixel_limit_is_enforced_before_decoding(tmp_path: Path) -> None:
    source_path = make_source(tmp_path, "png")
    with pytest.raises(ConversionFailed) as caught:
        probe_image(source_path, max_pixels=100)
    assert caught.value.code == "FILE_TOO_LARGE"


def test_corrupt_file_is_rejected(tmp_path: Path) -> None:
    source_path = tmp_path / "broken.png"
    source_path.write_bytes(b"\x89PNG\r\n\x1a\n" + b"not really a png" * 10)
    with pytest.raises(ConversionFailed) as caught:
        probe_image(source_path, max_pixels=MAX_PIXELS, corrupt_code="FILE_TYPE_REJECTED")
    assert caught.value.code == "FILE_TYPE_REJECTED"


def test_container_mismatch_is_rejected(tmp_path: Path) -> None:
    source_path = make_source(tmp_path, "png")
    with pytest.raises(ConversionFailed) as caught:
        probe_image(source_path, max_pixels=MAX_PIXELS, expected_format="jpeg")
    assert caught.value.code == "FILE_TYPE_REJECTED"


def test_verification_catches_a_wrong_container(tmp_path: Path) -> None:
    source_path = make_source(tmp_path, "png")
    source = probe_image(source_path, max_pixels=MAX_PIXELS)
    destination = tmp_path / "out.jpg"
    convert_image(source_path, destination, SaveSettings(target="jpeg"), max_pixels=MAX_PIXELS)

    with pytest.raises(ConversionFailed) as caught:
        verify_output(destination, source=source, target="png", max_pixels=MAX_PIXELS)
    assert caught.value.code == "OUTPUT_MISMATCH"


def test_sixteen_bit_png_stays_sixteen_bit_in_png_and_tiff(tmp_path: Path) -> None:
    source_path = tmp_path / "deep.png"
    image = Image.new("I;16", (16, 16))
    image.putdata([value * 200 for value in range(256)])
    image.save(source_path, format="PNG")
    probe = probe_image(source_path, max_pixels=MAX_PIXELS)
    assert probe.bit_depth == 16

    for target in ("png", "tiff"):
        destination = tmp_path / f"deep_out.{target}"
        convert_image(source_path, destination, SaveSettings(target=target), max_pixels=MAX_PIXELS)
        output = verify_output(destination, source=probe, target=target, max_pixels=MAX_PIXELS)
        assert output.bit_depth == 16


def test_conversion_never_upscales(tmp_path: Path) -> None:
    source_path = tmp_path / "small.png"
    Image.new("RGB", (10, 7), (1, 2, 3)).save(source_path)
    destination = tmp_path / "out.webp"
    convert_image(source_path, destination, SaveSettings(target="webp"), max_pixels=MAX_PIXELS)
    with Image.open(destination) as image:
        assert image.size == (10, 7)
