"""Magic-byte detection: content wins over names and declared MIME types."""

from __future__ import annotations

import pytest

from app.media.sniff import sniff_bytes

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
GIF = b"GIF89a" + b"\x00" * 32
WEBP = b"RIFF" + b"\x00\x00\x00\x00" + b"WEBPVP8 " + b"\x00" * 32
BMP = b"BM" + b"\x00" * 32
TIFF_LE = b"II*\x00" + b"\x00" * 32
TIFF_BE = b"MM\x00*" + b"\x00" * 32
ICO = b"\x00\x00\x01\x00" + b"\x00" * 32
WAV = b"RIFF" + b"\x00\x00\x00\x00" + b"WAVEfmt " + b"\x00" * 32
AVI = b"RIFF" + b"\x00\x00\x00\x00" + b"AVI LIST" + b"\x00" * 32
AIFF = b"FORM" + b"\x00\x00\x00\x00" + b"AIFFCOMM" + b"\x00" * 32
FLAC = b"fLaC" + b"\x00" * 32
OGG = b"OggS" + b"\x00" * 32
OPUS = b"OggS" + b"\x00" * 24 + b"OpusHead" + b"\x00" * 16
MKV = b"\x1aE\xdf\xa3" + b"\x00" * 48 + b"matroska" + b"\x00" * 16
WEBM = b"\x1aE\xdf\xa3" + b"\x00" * 48 + b"webm" + b"\x00" * 16
MP3 = b"ID3\x04\x00\x00" + b"\x00" * 32
MP3_FRAME = b"\xff\xfb\x90\x64" + b"\x00" * 32


def _ftyp(major: bytes, compatible: tuple[bytes, ...] = ()) -> bytes:
    body = major + b"\x00\x00\x00\x00" + b"".join(compatible)
    size = len(body) + 8
    return size.to_bytes(4, "big") + b"ftyp" + body


@pytest.mark.parametrize(
    ("head", "expected"),
    [
        (JPEG, "jpeg"),
        (PNG, "png"),
        (GIF, "gif"),
        (WEBP, "webp"),
        (BMP, "bmp"),
        (TIFF_LE, "tiff"),
        (TIFF_BE, "tiff"),
        (ICO, "ico"),
        (_ftyp(b"avif"), "avif"),
        (_ftyp(b"avis"), "avif"),
        (_ftyp(b"heic"), "heic"),
        (_ftyp(b"heix"), "heic"),
        (_ftyp(b"mif1", (b"avif",)), "avif"),
        (_ftyp(b"mif1", (b"heic",)), "heic"),
        (_ftyp(b"isom", (b"mp42",)), "mp4"),
        (_ftyp(b"qt  "), "mov"),
        (_ftyp(b"M4A "), "m4a"),
        (WAV, "wav"),
        (AVI, "avi"),
        (AIFF, "aiff"),
        (FLAC, "flac"),
        (OGG, "ogg"),
        (OPUS, "opus"),
        (MKV, "mkv"),
        (WEBM, "webm"),
        (MP3, "mp3"),
        (MP3_FRAME, "mp3"),
        (b"<svg xmlns='http://www.w3.org/2000/svg'></svg>", "svg"),
        (b"<?xml version='1.0'?><svg></svg>", "svg"),
        (b"\xef\xbb\xbf  <svg></svg>", "svg"),
    ],
)
def test_detects_supported_containers(head: bytes, expected: str) -> None:
    detected = sniff_bytes(head)
    assert detected is not None
    assert detected.format_id == expected


def test_mime_is_derived_from_content_not_from_the_client() -> None:
    assert sniff_bytes(PNG).mime == "image/png"  # type: ignore[union-attr]
    assert sniff_bytes(JPEG).mime == "image/jpeg"  # type: ignore[union-attr]


@pytest.mark.parametrize(
    "head",
    [
        b"",
        b"not an image",
        b"PK\x03\x04" + b"\x00" * 32,  # zip
        b"%PDF-1.7" + b"\x00" * 32,
        b"<html><body>hello</body></html>",
        b"\x00\x00\x00\x18ftyp",  # truncated ftyp
    ],
)
def test_unknown_or_truncated_content_is_not_detected(head: bytes) -> None:
    assert sniff_bytes(head) is None


def test_advice_is_not_a_magic_byte() -> None:
    # A text file that merely mentions a PNG must not be accepted.
    assert sniff_bytes(b"this file contains the bytes \\x89PNG somewhere") is None
