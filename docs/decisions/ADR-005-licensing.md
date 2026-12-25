# ADR-005 — Licensing: MIT for our code, isolated GPL tooling

- **Status:** Accepted (2026-10-20)

## Decision

- Original code: **MIT** (`LICENSE`).
- Media tooling is **invoked as separate processes**, never linked into the application.
- FFmpeg builds containing `libx264`/`libx265` are **GPL-2.0+** and are documented as such.
- HEIC/HEVC **encoding** stays disabled (`decode_only` in `capabilities.yaml`) because HEVC
  patent licensing is unsettled.
- `libfdk_aac` (non-free) is never shipped; AAC uses FFmpeg's native encoder.

## Rationale

- Invoking a GPL binary as a subprocess keeps the licence boundary defensible and auditable.
- Publishing the exact build recipe (`docs/third-party.md`) satisfies redistribution obligations
  if a container image is ever published.
- Decode-only HEIC still lets users rescue photos from phones without taking an encoding risk.

## Consequences

- Redistributing a container that bundles FFmpeg triggers GPL obligations for **that component**
  (source offer), not for the MIT application.
- H.265/HEVC output is available through FFmpeg but flagged in documentation.
- Anyone deploying this must read `docs/third-party.md` before publishing images.
