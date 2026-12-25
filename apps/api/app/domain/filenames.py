"""Filename hygiene.

User-supplied names never touch the filesystem: blobs are stored under
UUID-derived keys. The original name is kept for display and for the
``Content-Disposition`` header only, so the job here is to make it safe to
store and to quote, not to make it path-safe (that is guaranteed structurally
by never using it in a path).

Rules (PLAN.md T3):
* NFC-normalise;
* drop control/format characters, including bidi overrides;
* reduce to the final path component on both separators;
* refuse Windows reserved device names by prefixing ``_``;
* strip trailing dots/spaces that Windows silently discards;
* cap at 120 characters while preserving the extension.
"""

from __future__ import annotations

import re
import unicodedata
from urllib.parse import quote

MAX_FILENAME_LENGTH = 120

_WINDOWS_RESERVED = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{index}" for index in range(1, 10)}
    | {f"LPT{index}" for index in range(1, 10)}
)

_ASCII_FALLBACK = re.compile(r"[^A-Za-z0-9._-]")


def sanitize_filename(raw: str, *, fallback: str = "upload") -> str:
    """Return a display-safe version of ``raw`` (never empty)."""
    name = unicodedata.normalize("NFC", raw or "")
    # Treat both separators as path separators regardless of host platform.
    name = name.replace("\\", "/").rsplit("/", 1)[-1]

    kept: list[str] = []
    for character in name:
        category = unicodedata.category(character)
        if category in {"Cc", "Cf", "Cs", "Co", "Cn"}:
            continue
        kept.append(character)
    name = "".join(kept).strip().strip(".").strip()

    if not name:
        return fallback

    stem = name.split(".", 1)[0]
    if stem.upper() in _WINDOWS_RESERVED:
        name = f"_{name}"

    return _truncate(name, MAX_FILENAME_LENGTH)


def _truncate(name: str, limit: int) -> str:
    if len(name) <= limit:
        return name
    stem, dot, extension = name.rpartition(".")
    if dot and stem and 1 <= len(extension) <= 16:
        keep = limit - len(extension) - 1
        if keep > 0:
            return f"{stem[:keep]}.{extension}"
    return name[:limit]


def content_disposition(filename: str, *, inline: bool = False) -> str:
    """Build an RFC 6266/5987 header value with an ASCII fallback."""
    disposition = "inline" if inline else "attachment"
    safe_name = sanitize_filename(filename, fallback="download")
    encoded = quote(safe_name, safe="")
    fallback = _ASCII_FALLBACK.sub("_", safe_name.encode("ascii", "ignore").decode("ascii"))
    fallback = fallback[:MAX_FILENAME_LENGTH] or "download"
    return f"{disposition}; filename=\"{fallback}\"; filename*=UTF-8''{encoded}"
