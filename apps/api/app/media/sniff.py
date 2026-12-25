"""Magic-byte detection.

The extension and the client-supplied MIME type are hints only. A file is
accepted when its bytes match a known container **and** the matching decoder
can parse it (the parse check lives in :mod:`app.media.image_ops`).

Detection intentionally covers only formats the capability document can offer;
anything else is rejected before a parser sees it.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.media.codecs import MIME_BY_FORMAT

HEADER_BYTES = 4096


@dataclass(frozen=True)
class Sniffed:
    format_id: str
    mime: str


_PNG = b"\x89PNG\r\n\x1a\n"
_HEIF_BRANDS = {b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1"}
_AVIF_BRANDS = {b"avif", b"avis"}
_MP4_BRANDS = {
    b"isom",
    b"iso2",
    b"iso5",
    b"iso6",
    b"mp41",
    b"mp42",
    b"avc1",
    b"dash",
    b"M4V ",
    b"MSNV",
}
_M4A_BRANDS = {b"M4A ", b"M4B ", b"M4P "}


def sniff_bytes(head: bytes) -> Sniffed | None:
    if head.startswith(b"\xff\xd8\xff"):
        return _result("jpeg")
    if head.startswith(_PNG):
        return _result("png")
    if head[:6] in {b"GIF87a", b"GIF89a"}:
        return _result("gif")
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return _result("webp")
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return _result("wav")
    if head[:4] == b"RIFF" and head[8:12] == b"AVI ":
        return _result("avi")
    if head[:4] == b"FORM" and head[8:12] in {b"AIFF", b"AIFC"}:
        return _result("aiff")
    if head[:2] == b"BM":
        return _result("bmp")
    if head[:4] in {b"II*\x00", b"MM\x00*"}:
        return _result("tiff")
    if head[:4] == b"\x00\x00\x01\x00":
        return _result("ico")
    if head.startswith(b"fLaC"):
        return _result("flac")
    if head.startswith(b"OggS"):
        return _result("opus" if b"OpusHead" in head[:128] else "ogg")
    if head.startswith(b"\x1aE\xdf\xa3"):
        return _result("webm" if b"webm" in head[:128].lower() else "mkv")
    if head.startswith(b"ID3") or (len(head) >= 2 and head[0] == 0xFF and (head[1] & 0xE0) == 0xE0):
        return _result("mp3")
    if len(head) >= 12 and head[4:8] == b"ftyp":
        brand = _iso_bmff_brand(head)
        if brand is not None:
            return _result(brand)
    if _looks_like_svg(head):
        return _result("svg")
    return None


def _result(format_id: str) -> Sniffed:
    return Sniffed(
        format_id=format_id, mime=MIME_BY_FORMAT.get(format_id, "application/octet-stream")
    )


def _iso_bmff_brand(head: bytes) -> str | None:
    """Distinguish AVIF/HEIC from other ISO-BMFF files by brand box contents."""
    brands: set[bytes] = set()
    # Major brand plus the compatible-brand list inside the ftyp box.
    box_size = int.from_bytes(head[0:4], "big")
    end = min(len(head), box_size if box_size >= 16 else 64)
    brands.add(head[8:12])
    for offset in range(16, max(16, end - 3), 4):
        brands.add(head[offset : offset + 4])
    if brands & _AVIF_BRANDS:
        return "avif"
    if brands & _HEIF_BRANDS:
        return "heic"
    if brands & _M4A_BRANDS:
        return "m4a"
    if b"qt  " in brands:
        return "mov"
    if brands & _MP4_BRANDS:
        return "mp4"
    return None


def _looks_like_svg(head: bytes) -> bool:
    text = head.lstrip(b"\xef\xbb\xbf \t\r\n")
    lowered = text[:2048].lower()
    if lowered.startswith(b"<svg"):
        return True
    if lowered.startswith((b"<?xml", b"<!--", b"<!doctype")):
        return b"<svg" in lowered
    return False
