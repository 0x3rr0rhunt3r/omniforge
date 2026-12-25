"""Child-process converter entry point.

Invoked as ``python -m app.media.convert_cli <flags>`` by the worker. It is a
separate process on purpose: a decoder crash, an OOM kill or a timeout then
costs one process instead of the whole worker.

The process prints exactly one JSON object on stdout. Error messages never
contain paths or stack traces; details stay in the worker log.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from app.core.errors import ConversionFailed
from app.media.image_ops import convert_image
from app.media.options import TIFF_COMPRESSIONS, SaveSettings


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="omniforge-convert", add_help=False)
    parser.add_argument("--src", required=True)
    parser.add_argument("--dst", required=True)
    parser.add_argument(
        "--target",
        required=True,
        choices=["jpeg", "png", "webp", "avif", "tiff", "gif", "bmp", "ico"],
    )
    parser.add_argument("--max-pixels", type=int, required=True)
    parser.add_argument("--jpeg-quality", type=int, default=82)
    parser.add_argument("--jpeg-subsampling", type=int, choices=[0, 1, 2], default=2)
    parser.add_argument("--webp-quality", type=int, default=80)
    parser.add_argument("--webp-method", type=int, choices=range(0, 7), default=6)
    parser.add_argument("--webp-lossless", action="store_true")
    parser.add_argument("--avif-quality", type=int, default=50)
    parser.add_argument("--avif-speed", type=int, choices=range(0, 11), default=6)
    parser.add_argument("--png-compress-level", type=int, choices=range(0, 10), default=9)
    parser.add_argument(
        "--tiff-compression", choices=sorted(TIFF_COMPRESSIONS), default="tiff_deflate"
    )
    parser.add_argument("--keep-metadata", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    arguments = build_parser().parse_args(argv)
    settings = SaveSettings(
        target=arguments.target,
        jpeg_quality=arguments.jpeg_quality,
        jpeg_subsampling=arguments.jpeg_subsampling,
        webp_quality=arguments.webp_quality,
        webp_method=arguments.webp_method,
        webp_lossless=arguments.webp_lossless,
        avif_quality=arguments.avif_quality,
        avif_speed=arguments.avif_speed,
        png_compress_level=arguments.png_compress_level,
        tiff_compression=arguments.tiff_compression,
        strip_metadata=not arguments.keep_metadata,
    )

    try:
        convert_image(
            Path(arguments.src),
            Path(arguments.dst),
            settings,
            max_pixels=arguments.max_pixels,
        )
    except ConversionFailed as exc:
        print(json.dumps({"ok": False, "code": exc.code, "message": exc.message}))
        return 3
    except Exception:
        # Never leak internals to the parent; the parent logs its own failure.
        print(
            json.dumps(
                {
                    "ok": False,
                    "code": "INTERNAL",
                    "message": "The converter stopped unexpectedly.",
                }
            )
        )
        return 4

    print(json.dumps({"ok": True, "bytes": Path(arguments.dst).stat().st_size}))
    return 0


if __name__ == "__main__":  # pragma: no cover - exercised through the worker
    sys.exit(main())
