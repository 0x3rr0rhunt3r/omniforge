# ADR-001 — Two-service architecture (Next.js + FastAPI + workers)

- **Status:** Accepted (2026-10-20)
- **Deciders:** project owner
- **Context:** PLAN.md §3 compared a Next-only monolith, a Python-only monolith and a split
  Next.js/FastAPI design.

## Decision

Split the system:

- `apps/web` - Next.js 16 (App Router, TypeScript) for UI, uploads and job presentation.
  (Planned as Next.js 15; upgraded during Phase 1 to clear a Next-bundled PostCSS advisory — see
  ADR-006.)
- `apps/api` — FastAPI for the domain API, validation, persistence and job orchestration.
- Workers — separate processes (Phase 2+) driving FFmpeg, libvips, Pandoc, LibreOffice and
  archive tooling, communicating through arq on Valkey.

## Rationale

- Media work needs FFmpeg/ffprobe/libvips/LibreOffice/pandoc; the Python ecosystem owns that
  surface. `sharp` covers images only.
- CPU-bound transcodes must not share a process with HTTP request handling.
- A worker boundary is also a **security boundary**: converters run with no network, the
  downloader alone has egress.
- OpenAPI gives the front end a typed contract without a shared runtime.

## Consequences

- Two toolchains, two CI jobs, one compose file. Accepted: the problem genuinely has two halves.
- Types are generated from OpenAPI in Phase 2 rather than shared by construction.
- Deployment is 4+ containers rather than 1.

## Alternatives rejected

- **Next-only + BullMQ:** no credible document/video toolchain in Node; would still shell out.
- **Python-only + HTMX:** simpler, but weaker signal for modern front-end work and harder to
  grow into a richer upload experience.
