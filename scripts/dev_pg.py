#!/usr/bin/env python3
"""Run a disposable local PostgreSQL for the OmniForge development preview.

This uses the existing optional ``pgserver`` wheel (the same one the integration
tests use) and keeps all database files on the local disk. It is a development
helper, not a production database and not part of the application runtime.

Example (PowerShell):

    cd D:\\Universal toolkit
    .\\apps\\api\\.venv\\Scripts\\python.exe scripts\\dev_pg.py

The connection URI is printed and written to ``var/dev-pg-uri.txt``. Convert it
to an async SQLAlchemy URL with ``.replace("postgresql://", "postgresql+asyncpg://")``.
Press Ctrl+C to stop the server.
"""

from __future__ import annotations

import argparse
import os
import time
from pathlib import Path

import pgserver

REPO_ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data",
        type=Path,
        default=Path(
            os.environ.get("OMNIFORGE_DEV_PG_DATA", REPO_ROOT / "var" / "pgdata")
        ),
        help="PostgreSQL data directory (default: var/pgdata)",
    )
    parser.add_argument(
        "--uri-file",
        type=Path,
        default=REPO_ROOT / "var" / "dev-pg-uri.txt",
        help="Where to write the connection URI (default: var/dev-pg-uri.txt)",
    )
    args = parser.parse_args()

    args.data.mkdir(parents=True, exist_ok=True)
    server = pgserver.get_server(args.data, cleanup_mode="stop")
    uri = server.get_uri()
    args.uri_file.parent.mkdir(parents=True, exist_ok=True)
    args.uri_file.write_text(uri + "\n", encoding="utf-8")

    print(f"PostgreSQL ready: {uri}", flush=True)
    print(f"URI file: {args.uri_file}", flush=True)
    print("Press Ctrl+C to stop.", flush=True)

    try:
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        print("\nStopping PostgreSQL...", flush=True)
    finally:
        server.cleanup()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
