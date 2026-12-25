"""Filename hygiene and download headers."""

from __future__ import annotations

import pytest

from app.domain.filenames import MAX_FILENAME_LENGTH, content_disposition, sanitize_filename


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("photo.png", "photo.png"),
        ("../../etc/passwd", "passwd"),
        ("..\\..\\windows\\system32\\evil.dll", "evil.dll"),
        ("  spaced name .png  ", "spaced name .png"),
        ("CON", "_CON"),
        ("con.txt", "_con.txt"),
        ("name.", "name"),
        ("...", "upload"),
        ("", "upload"),
        ("\x00null\x1fbyte.png", "nullbyte.png"),
        ("photo\u202egnp.exe", "photognp.exe"),
        ("caf\u0065\u0301.png", "caf\u00e9.png"),  # NFC normalisation
    ],
)
def test_sanitize_filename(raw: str, expected: str) -> None:
    assert sanitize_filename(raw) == expected


def test_long_name_is_truncated_but_keeps_the_extension() -> None:
    name = sanitize_filename("a" * 500 + ".jpeg")
    assert len(name) == MAX_FILENAME_LENGTH
    assert name.endswith(".jpeg")


def test_long_extension_is_not_treated_as_an_extension() -> None:
    name = sanitize_filename("a" * 200 + "." + "b" * 40)
    assert len(name) == MAX_FILENAME_LENGTH


def test_unicode_names_survive() -> None:
    assert sanitize_filename("\u5199\u771f.png") == "\u5199\u771f.png"


def test_content_disposition_has_ascii_fallback_and_utf8_form() -> None:
    header = content_disposition("caf\u00e9 100%.png")
    assert header.startswith("attachment; filename=")
    assert "filename*=UTF-8''" in header
    assert "caf%C3%A9%20100%25.png" in header
    fallback = header.split('filename="', 1)[1].split('"', 1)[0]
    assert '"' not in fallback
    assert "\r" not in fallback and "\n" not in fallback


def test_content_disposition_cannot_inject_a_header() -> None:
    header = content_disposition('evil"\r\nX-Injected: 1.png')
    assert "\r" not in header
    assert "\n" not in header
    assert "X-Injected" not in header or "X-Injected" in header.split("filename*=")[-1]
