# ADR-007 — Phase 2 image pipeline, uploads and queue semantics

- **Status:** Accepted (2026-10-20)
- **Scope:** Phase 2 implementation choices; complements ADR-002 (arq/Valkey) and ADR-006
  (Next.js 16)
- **Dependency update (2026-10-22):** the runtime floor is Pillow 13.0.0 after a later audit
  found 34 advisories against 12.3.0. The version references below are historical.

## Context

Phase 2 delivers the first real conversion path: chunked uploads, image conversion jobs, a worker,
progress and results. PLAN.md assumed FFmpeg/libvips, a Docker-based development stack and
testcontainers. The actual environment has no Docker, WSL, Git or Valkey, and the image engine had
to fit the "one source of truth" rule without dragging in native build tooling.

## Decisions

### 1. Pillow + pillow-heif, isolated in a child process

Pillow 12.3.0 handles all raster formats (PNG, JPEG, WebP, AVIF, TIFF, GIF, BMP, ICO);
pillow-heif 1.8.1 adds HEIC/HEIF **decoding**. No libvips, ImageMagick, Sharp or FFmpeg is used.

Each job runs `python -m app.media.convert_cli` with argv-only flags and an allowlisted
environment. The parent enforces a hard timeout, polls a cancellation event, kills and reaps the
child on failure, then verifies the output (format, dimensions, non-empty, decodable) before it is
registered as an asset. A decoder crash or OOM costs one process, not the worker.

Alternatives rejected: in-process Pillow (a crash takes the worker down), libvips/Sharp (extra
native dependency and a second policy surface), ImageMagick (CVE history and delegate coupling).

### 2. The capability document is the only policy

`capabilities.yaml` defines formats, presets, limits, alpha/animation support, decode-only rules
and pairwise losslessness. The API builds the plan before accepting a job; the worker **re-derives**
it from the same document. A persisted plan is for display/audit only and cannot loosen policy.
Startup validates that every advertised Pillow format can actually be saved, so a stale document
fails loudly.

### 3. Uploads trust the disk, not the client

`init` reserves quota and returns `chunk_size`/`parts`. Parts are written to generated UUID paths
and never trust client-provided sizes. Received parts are derived by stat-ing the part files, so a
crashed or resumed client converges. `complete` enforces the declared size, sniffs magic bytes,
decodes fully, enforces the category limit and only then creates an asset row.

Content rejections (wrong type, corrupt, oversize, disabled format) delete the assembled blob and
all parts and mark the upload `failed`; transient failures (storage, quota, DB) keep the parts so
a retry can succeed. This was tightened after a test showed rejected uploads left part files
behind.

### 4. Queue failures never lose jobs

A job row is committed before enqueueing. If Valkey is unreachable, the response is still `202`
with `status: queued` and a warning; the job is retried by a reconcile cron with the deterministic
arq id `convert:<uuid>`. Only transient error codes are retried automatically (`INTERNAL`,
`PROCESSING_TIMEOUT`, `STORAGE_UNAVAILABLE`, `WORKER_CRASHED`, `OUT_OF_MEMORY`); validation and
output failures are terminal. The sweeper deletes expired uploads, assets and finished-job outputs
every 10 minutes.

### 5. Anonymous cookie sessions with double-submit CSRF

Phase 2 has no accounts. `GET /api/v1/session` creates/returns an anonymous session, a CSRF token
and the session limits. Unsafe requests require `X-CSRF-Token` matching the readable `of_csrf`
cookie; the first session-creating request may bootstrap without a token, but `Origin` is checked
whenever present. This keeps the API usable from the browser without inventing auth, while blocking
cross-site writes.

### 6. Frontend calls the API directly and polls

The web app uses `NEXT_PUBLIC_API_BASE_URL` with `credentials: "include"` and the CSRF header. The
API implements SSE (`/api/v1/jobs/stream`, tested server-side), but the page polls job state every
1.5 s. The stream reports active jobs only, so a final fetch is still required, and polling is
robust behind buffering proxies. API types are hand-written; generating them from OpenAPI is a
follow-up that avoids adding a build-time dependency now.

### 7. Real PostgreSQL in tests without Docker

`pgserver` ships PostgreSQL binaries as a wheel. Integration tests run the real migrations and SQL
against a disposable server in `tmp_path`, with `alembic upgrade head` and per-test truncation.
Valkey has no such wheel, so the queue is replaced by a `RecordingQueue` and the arq transport,
real retries and cron scheduling remain unverified. This is an explicit gap, not a silent
substitution of the production queue.

### 8. Security-driven dependency upgrades

`pip-audit` flagged Pillow 11.3.0, pillow-heif 0.22.0 and pytest 8.4.x. The project moved to
Pillow 12.3.0, pillow-heif 1.8.1, pytest 9.1.1 and pytest-asyncio 1.4.0, and upgraded the web test
toolchain to Vitest 5.0.5 / Vite 8.3.4 / plugin-react 5.2.0 to clear the previous toolchain
advisories. Runtime npm dependencies have 0 known vulnerabilities.

## Consequences

- All 215 Python tests and 14 web tests pass; Ruff, mypy, ESLint, TypeScript and the production
  build are clean; both Python audit files are clean.
- HEIC is decode-only; HEIC/AVIF encoding limitations are advertised in the capability document.
- Animated GIF/WebP and multi-page TIFF keep the first frame only; BMP flattens alpha. Plans warn
  before the job runs.
- The queue transport is untested end to end (no Valkey), and Docker/CI were never executed.
- The ESLint toolchain carries a dev-only advisory in `braces@3.0.3`; no patched release exists.
- Alembic reports a benign FK-cycle warning between `assets` and `jobs`; `alembic check` is clean.

## Verification (2026-10-20)

`pytest` 215 passed · Ruff check/format clean · mypy clean (48 files) · `alembic upgrade head`,
`alembic check`, downgrade/re-upgrade and offline SQL exit 0 · pip-audit clean (runtime and dev) ·
shell guard clean · web typegen/lint/typecheck/14 tests/build pass · `npm audit --omit=dev` 0
vulnerabilities.
