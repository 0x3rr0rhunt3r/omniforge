# OmniForge — Universal Media & File Toolkit
## Implementation Plan (Planning Deliverable, v1.0)

**Status:** Draft for approval — no implementation has started.
**Date:** 2026-10-20
**Target workspace:** `D:\Universal toolkit` (currently empty)
**Author role:** software architecture / media processing / security / delivery planning

---

## 0. Executive summary

OmniForge is a self-hosted web workbench for **converting, inspecting, compressing and downloading** media and documents. It is built as a **two-service system**: a Next.js 15 / TypeScript front end and a FastAPI / Python processing API with dedicated queue workers that drive FFmpeg, libvips, LibreOffice, Pandoc and archive tooling.

The product's differentiator is **honest quality reporting**. Every job records what actually happened (stream copy vs re-encode, lossless vs lossy, what metadata survived) and shows a before/after comparison. The application never labels a conversion "lossless" unless the processing path is provably sample-exact, and it never upscales or silently drops streams without telling the user.

Security is treated as a first-class feature, not a checklist: the conversion workers run with **no network access**, uploads are validated by content (not filename), URL fetching is protected against SSRF/DNS rebinding at connection time, and every archive/SVG/office input is handled under hard resource caps.

**Recommended MVP:** image conversion + audio/video processing with true stream-copy paths + job queue with progress/cancel/retry + metadata comparison + local storage + anonymous sessions. Downloader, documents and archives follow in post-MVP increments (§18).

---

## 1. Workspace inspection (done before planning)

| Check | Result | Implication |
|---|---|---|
| `D:\Universal toolkit` exists | Yes | Target directory is valid |
| Contents | **Empty (0 entries)** | No existing project, no framework assumed, nothing to preserve |
| `PLAN.md` present | No | Safe to create a plan document |
| Git repo | No (`.git` absent) | Phase 1 must `git init` |
| Path contains a space | Yes | See decision D-01 |
| OS / arch | Windows (win32) | Native ffmpeg/libvips not installed |
| Node.js | **v26.3.1** | Satisfies Next.js 15 requirement |
| npm | 11.16.0 (only via `npm.cmd`) | `npm.ps1` blocked by ExecutionPolicy |
| pnpm | missing | Must be enabled (`corepack enable pnpm`) |
| Python | **3.12.0** (`py -3.12`) | Matches FastAPI/uv tooling |
| pip | not on PATH | Use `uv` or `python -m pip` |
| Git | **missing** | Prerequisite install |
| Docker / Docker Compose | **missing** | Prerequisite install (blocking for parity + testcontainers) |
| FFmpeg / ffprobe | **missing** | Prerequisite (Docker image, or winget for native fallback) |
| ImageMagick / libvips | missing | Deliberately avoided for untrusted input (§2.1) |
| LibreOffice | missing | Only in worker container |
| Package managers | `winget` available; no choco/scoop | Use `winget` for host prerequisites |
| Hardware | 8 logical CPUs, 16 GB RAM | Concurrency budget in §14 |
| `D:\` free space | ~63.6 GB | Enough for scratch + fixtures; not for a large media library |
| Other drives | C, D, F present | Scratch should stay on D, not OneDrive-synced C |

**Note:** syncing a working tree inside a OneDrive-synced folder (e.g. `<user-home>\OneDrive\...`) alongside `node_modules` and temporary media files is a known source of file-lock and hydration problems. Keeping the workspace on a local non-synced drive avoids those issues.

**No files were created or modified during this inspection.**

---

## 2. Product definition

### 2.1 Name and description

**Name:** **OmniForge** — "One workbench for every file."
Alternatives if the name is taken: `Transmute`, `Format Forge`, `Switchyard`.

**One-line description:** A self-hosted conversion and media workbench that converts files between formats, extracts and inspects media metadata, compresses with explainable presets, and downloads permitted public media — with truthful quality reporting at every step.

**Portfolio positioning:** demonstrates media engineering (FFmpeg filter graphs, stream mapping, colour/metadata preservation), distributed job processing, threat modelling for hostile file input, and end-to-end TypeScript/Python product delivery.

### 2.2 Feature roadmap

| Horizon | Features |
|---|---|
| **MVP** | Anonymous sessions; drag-and-drop + chunked upload; image conversion (PNG/JPEG/WebP/AVIF/GIF/BMP/TIFF/ICO); audio conversion (MP3/WAV/FLAC/AAC/M4A/OGG/Opus/AIFF); video conversion with stream-copy detection (MP4/MKV/WebM/MOV/AVI); metadata before/after; size comparison; job queue with progress, cancel, retry; individual + batch (ZIP) download; TTL cleanup; dark/light; keyboard accessible |
| **v1.0** | URL downloader via adapter (yt-dlp) behind a consent gate; document conversion (PDF/TXT/MD/HTML/DOCX/EPUB/RTF/CSV/XLSX); archive repack; HEIC/HEIF; SVG rasterisation; presets editor; SSE live updates; OpenAPI docs UI |
| **v1.5** | Optional accounts (magic link) with persistent history and quotas; S3/R2 storage backend; per-format advanced options (color profile, bit depth, frame rate); watermark/trim/crop; OCR-lite text extraction |
| **v2.0** | Multi-worker autoscaling; hardware encoders (NVENC/QSV/VAAPI) with capability detection; OCR; subtitle conversion; audio normalisation/loudness (EBU R128); API keys + rate-tiered public API; shareable expiring links |

**Explicit non-goals:** DRM circumvention, private/paid content access, upscaling, guaranteed bit-exactness for lossy sources, a media library/streaming server, mobile apps, multi-tenant SaaS billing.

---

## 3. Architecture options compared

### Option A — Next.js-only monolith (Route Handlers + BullMQ)
One language (TS), one deployable, Next.js handles UI + API + queue workers in Node.

| | |
|---|---|
| **Pros** | Single language/toolchain; simplest deploy; shared types free; fastest path to first screen |
| **Cons** | Node is the wrong runtime for media: no mature PDF/office/archive stack; `sharp` handles images but not video/audio/documents; long CPU-bound jobs inside the web process hurt latency; BullMQ + Redis still required; FFmpeg still a system dependency, so "one language" is partly illusory |
| **Verdict** | Rejected as the primary architecture. Acceptable only for an image-only product. |

### Option B — Next.js front end + FastAPI API + Python workers (**recommended**)
Next.js (App Router, TS, Tailwind, shadcn/ui) for UI and upload/download UX; FastAPI for the domain API; a separate worker process typing FFmpeg/libvips/LibreOffice/Pandoc; Valkey/Redis for the queue; PostgreSQL for state.

| | |
|---|---|
| **Pros** | Each format family gets its best-in-class tool; Python has the whole stack (Pillow, pyvips, pikepdf, openpyxl, pandoc/LO via subprocess, yt-dlp); workers scale independently of the web tier; natural network isolation boundary (workers have no egress, downloader has egress but no converter tools); OpenAPI gives the front end free typed clients |
| **Cons** | Two languages; 5–6 processes in compose; slightly slower iteration; type sharing needs codegen from OpenAPI |
| **Verdict** | **Selected.** The complexity is real but it is the complexity the problem actually has, and it is exactly the kind of system design a portfolio should show. |

### Option C — Python-only monolith (FastAPI + Jinja + HTMX)
| | |
|---|---|
| **Pros** | Fewest moving parts; one process; excellent for a solo dev; server-rendered, fast to build |
| **Cons** | Weaker signal for modern front-end work; drag-and-drop/progress UX needs hand-rolled JS anyway; harder to grow into a real SPA |
| **Verdict** | Rejected for portfolio reasons, but it is a defensible choice — if UI polish matters less than backend depth, choose C and save ~6 dev-days. |

### Option D (post-MVP scaling variant, not now)
Keep B, but move workers to a managed batch platform (Modal/Cloud Run jobs) and storage to S3. Worth designing for (storage abstraction + queue contract), not worth building before the local version is solid.

---

## 4. Recommended stack (with reasons and licences)

> Licence notes are accurate as of planning time; **re-verify with `pip-licenses` / `npm ls` at pin time** and record results in `docs/third-party.md`.

### 4.1 Application tier

| Layer | Choice | Reason | Licence |
|---|---|---|---|
| UI | Next.js 15 (App Router), React 19, TypeScript | SSR for fast first paint, file upload UX, mature ecosystem | MIT |
| Styling | Tailwind CSS v4 | Design tokens → light/dark without duplicated CSS | MIT |
| Components | shadcn/ui + Radix primitives | Accessible (WAI-ARIA) primitives we own, not a black-box kit | MIT |
| Data fetching | TanStack Query + native `fetch` | Cache/invalidate job state, retry semantics | MIT |
| Forms/validation | react-hook-form + Zod | Shared schema shape, good error UX | MIT |
| API | FastAPI + Pydantic v2 | Async, OpenAPI generation, strong validation | MIT |
| ORM/migrations | SQLAlchemy 2.0 + Alembic | Postgres-ready, typed | MIT |
| Queue | **arq** (Redis-based, asyncio) | Far less operational weight than Celery for one worker class; native async; simple retry/backoff | MIT |
| Broker | **Valkey 8** (Redis-compatible) | BSD-3 fork avoids Redis RSAL/SSPL licensing ambiguity | BSD-3 |
| DB | PostgreSQL 16 | JSONB for job options, `LISTEN/NOTIFY` available, boring and correct | PostgreSQL Licence |
| Files (dev) | Local FS behind `StorageBackend` | Zero setup, streamed reads | — |
| Files (later) | S3-compatible (R2/B2/MinIO) | Presigned URLs, off-box durability | — |

*Celery alternative:* choose Celery + Redis if you want the more recognisable name on a CV and can accept ~1 extra day of configuration (routing, result backend, beat). Recommendation stays arq for a solo build.

### 4.2 Media toolchain

| Category | Primary | Why | Licence | Notes |
|---|---|---|---|---|
| Video/audio transcode | **FFmpeg 7** (`libx264`, `libx265`, `libsvtav1`, `libvpx`, `libopus`, `libmp3lame`) | The only realistic option; filter graphs, stream mapping, metadata, progress protocol | FFmpeg core **LGPL-2.1+**; builds with `--enable-gpl` (needed for x264/x265) are **GPL-2.0+**. `libfdk_aac` is **non-free** — do not ship | Run as a subprocess (separate program) — keeps it at arm's length from our code; document GPL compliance and offer the exact build recipe |
| Metadata probing | **ffprobe** | Same project, authoritative stream/format data, JSON output | as FFmpeg | Validate duration, streams, pix_fmt, channels after every job |
| Raster images | **libvips** via `pyvips` | Streaming, low-memory, fast, excellent ICC/EXIF/alpha handling | LGPL-2.1 | Preferred over Pillow for production paths |
| Raster images (simple ops) | **Pillow** | EXIF read/write, ICO, small fixes, easy tests | MIT-CMU (HPND) | Not for large images (memory) |
| AVIF | libavif (AOM / SVT-AV1) via libvips | Modern, royalty-free-ish codec | BSD-2 / BSD-3 | Encoding is CPU-heavy; cap concurrency |
| HEIC/HEIF | **libheif** + libde265 (decode) | Only practical open decoder | LGPL-3.0 | **HEVC patent licensing is unsettled** — see §18 R-02. Encode support = opt-in flag |
| SVG | **resvg** (Rust) or librsvg | Safe rasterisation without a browser; no script execution | MPL-2.0 / LGPL-2.1+ | Sanitise + render in the no-network worker; strict size/DPI caps |
| PDF read/manipulate | **pypdfium2** (render), **pikepdf**/qpdf (structure), **pypdf** (text/merge) | BSD-friendly stack with no AGPL exposure | BSD-3 / MPL-2.0 / BSD | Avoid Ghostscript (AGPL-3.0) in the service path |
| Office documents | **LibreOffice headless** (`--convert-to`) | Only realistic DOCX/XLSX/PPTX/ODF → PDF/HTML/TXT with layout fidelity | MPL-2.0 | ~700 MB image, 2–5 s cold start, one profile dir per worker, network disabled |
| Markup/text | **Pandoc** | Best-in-class MD/HTML/RTF/EPUB/DOCX(light)/TXT interchange | GPL-2.0+ | Separate process, no linking |
| HTML → PDF | **Playwright + Chromium** (or `weasyprint` for lightweight HTML/CSS) | Real layout engine; WeasyPrint is LGPL and much smaller but weaker on modern CSS | Apache-2.0 / BSD | Untrusted HTML: JS disabled, network blocked, 30 s cap |
| Spreadsheets/CSV | `openpyxl` + stdlib `csv` | Deterministic, no macros | MIT | Force `data_only=True`, reject `xlsm` macros in MVP |
| Archives | **libarchive** (`libarchive-c`) or system `7z` | Read/write ZIP/7Z/TAR/GZ with a single API | BSD-2 / LGPL-2.1+ (`unRAR` restriction) | Never extract to a path derived from entry names |
| Downloading | **yt-dlp** behind an adapter | Actively maintained, per-site extractors, format listing | Unlicense | Legality/ToS caveats, §11 |
| MIME sniffing | `python-magic`/libmagic or pure-Python `filetype` | Content-based type detection | Apache-2.0 / MIT | Never trust `Content-Type` or extension |

**Rejected / demoted:** ImageMagick (CVE history with MVG/SVG delegates, Ghostscript coupling, permissive-policy footguns) — available only as an optional post-MVP add-on behind a hardened `policy.xml`; `wkhtmltopdf` (archived/dead); QuickTime/AVFoundation (platform-bound); cloud transcode APIs (cost + secrets).

### 4.3 Dev environment recommendation

**Primary:** install **WSL2 + Ubuntu 24.04**, develop inside it, run Docker Desktop for Linux containers. Reasons: apt gives ffmpeg/libvips/pandoc/libreoffice in minutes, paths have no spaces, line endings are sane, and dev matches the Linux production image.
**Fallback (native Windows):** `winget install Gyan.FFmpeg`, `winget install Git.Git`, Docker Desktop, `corepack enable pnpm`; accept Windows-vs-Linux divergence and pin `--ffmpeg` paths via env.

---

## 5. System architecture

```mermaid
flowchart LR
    U[Browser] -->|HTTPS| WEB[Next.js web :3000]
    WEB -->|REST /api/v1| API[FastAPI api :8000]
    WEB -.->|SSE job events| API

    API -->|enqueue| Q[(Valkey queue)]
    API -->|read/write state| DB[(PostgreSQL)]
    API -->|read/write blobs| ST[(Storage volume / S3)]

    Q --> W1[Worker: image]
    Q --> W2[Worker: audio/video]
    Q --> W3[Worker: document/archive]
    Q --> W4[Worker: downloader]

    W1 --> ST
    W2 --> ST
    W3 --> ST
    W4 --> ST

    W1 --> VIPS[[libvips / Pillow]]
    W2 --> FF[[ffmpeg / ffprobe]]
    W3 --> LO[[LibreOffice / Pandoc / pdfium / libarchive]]
    W4 --> YT[[yt-dlp]]

    W4 -->|egress: allowlisted, validated| NET((Public internet))
    W1 -.->|no egress| X1(( ))
    W2 -.->|no egress| X2(( ))
    W3 -.->|no egress| X3(( ))

    SW[Sweeper: TTL + quota] --> DB
    SW --> ST
```

### 5.1 Data flow (upload → delivery → cleanup)

1. **Upload** — browser requests `POST /uploads/init` (filename, size, declared MIME, sha256 optional) → API checks size/quota, returns `upload_id` + chunk plan. Chunks `PUT /uploads/{id}/parts/{n}` (8 MiB). `POST /uploads/{id}/complete` assembles into `incoming/{uuid}`.
2. **Validation** — magic-byte sniff, container parse with the *real* decoder (ffprobe / vips / pdfium / libarchive listing), extension↔content agreement, page/frame/entry/duration caps. Reject → `422` + machine-readable reason. Nothing reaches a converter before this passes.
3. **Job creation** — API validates `(detected_type → target_format)` against `capabilities.yaml`, writes `job` row (`queued`), enqueues `{job_id}` only.
4. **Processing** — worker claims job (`running`, `worker_id`, heartbeat), builds a **fixed argv array** from a validated option model, runs the tool under cgroup/ulimit caps with a wall-clock timeout, streams progress (`-progress pipe:1` parsed → throttled 1/s → `job_events`).
5. **Output validation** — probe output (dimensions/duration/streams/readability), decode the first and last frames/bytes, compare expected invariants, compute sha256 + size. Failure → `failed` with a safe error code; partial files deleted.
6. **Delivery** — `GET /jobs/{id}/download` streams from storage with `Range`, `Content-Disposition: attachment`, `nosniff`. Batch = on-the-fly ZIP stream (no double storage).
7. **Cleanup** — sweeper marks `expired`, deletes blobs, deletes `job_events`, keeps a redacted audit row for 30 days. Orphan scan reconciles storage vs DB.

### 5.2 Design principles worth stating explicitly

- **Capabilities are data, not code.** One `capabilities.yaml` (formats, codecs, presets, limits, losslessness class) is the single source of truth: API validates against it, worker builds argv from it, UI renders selectors from it, docs are generated from it. New format = one YAML entry + one adapter function.
- **The worker trusts nothing from the queue.** It re-reads the job, re-validates options, and refuses unknown enum values.
- **Progress is measured, never simulated.** No timer-based fake progress anywhere in the UI.
- **Every claim is derived.** "Lossless" comes from a field in the capability entry, not from a UI string.

---

## 6. Repository structure

```
Universal toolkit/            (recommend renaming to: omniforge/ — see D-01)
├── apps/
│   ├── web/                        # Next.js 15
│   │   ├── app/
│   │   │   ├── (marketing)/page.tsx
│   │   │   ├── convert/image/page.tsx
│   │   │   ├── convert/video/page.tsx
│   │   │   ├── convert/audio/page.tsx
│   │   │   ├── convert/document/page.tsx
│   │   │   ├── downloader/page.tsx
│   │   │   ├── jobs/page.tsx
│   │   │   ├── jobs/[id]/page.tsx
│   │   │   └── settings/page.tsx
│   │   ├── components/{ui,tools,jobs,layout}/
│   │   ├── lib/{api-client,upload,capabilities,sse}/
│   │   ├── e2e/                    # Playwright
│   │   └── tests/                  # Vitest
│   └── api/                        # FastAPI
│       ├── app/
│       │   ├── main.py
│       │   ├── api/v1/{uploads,jobs,downloads,capabilities,health}.py
│       │   ├── core/{config,security,errors,logging,ratelimit}.py
│       │   ├── models/             # SQLAlchemy
│       │   ├── schemas/            # Pydantic
│       │   ├── services/{storage,jobs,validation}.py
│       │   └── workers/tasks/{image,video,audio,document,archive,download}.py
│       ├── converters/             # pure, testable adapters
│       │   ├── base.py             # Converter protocol: probe(), plan(), run(), verify()
│       │   ├── image/{vips_codec,pillow_codec,svg,raster}.py
│       │   ├── av/{ffmpeg_plan,ffmpeg_run,probe}.py
│       │   ├── document/{libreoffice,pandoc,pdf}.py
│       │   ├── archive/{libarchive_pack,guards}.py
│       │   └── download/{base,ytdlp_adapter,http_adapter}.py
│       ├── capabilities.yaml       # single source of truth
│       └── tests/{unit,integration,security,fixtures}/
├── packages/
│   └── api-types/                  # generated from OpenAPI (openapi-typescript)
├── infra/
│   ├── docker/{web,api,worker-image,worker-av,worker-doc}/Dockerfile
│   ├── compose.yaml
│   ├── compose.override.dev.yaml
│   └── caddy/Caddyfile
├── docs/
│   ├── architecture.md  threat-model.md  quality-policy.md
│   ├── formats.md  api.md  deployment.md  testing.md
│   ├── third-party.md  known-limitations.md  decisions/ADR-*.md
├── fixtures/                       # licence-clean, generated by script
├── scripts/{make-fixtures.py,check-env.sh,smoke.sh}
├── .env.example  .editorconfig  .gitignore
├── PLAN.md  README.md  LICENSE  CONTRIBUTING.md
```

---

## 7. Data model and job lifecycle

### 7.1 Schema (PostgreSQL; SQLite-compatible subset for quick dev)

```mermaid
erDiagram
    SESSIONS ||--o{ ASSETS : owns
    SESSIONS ||--o{ JOBS : owns
    JOBS ||--o{ ASSETS : "input/output"
    JOBS ||--o{ JOB_EVENTS : emits

    SESSIONS {
      uuid id PK
      timestamptz created_at
      timestamptz last_seen_at
      text ip_hash
      bigint quota_bytes
      bigint used_bytes
    }
    ASSETS {
      uuid id PK
      uuid session_id FK
      uuid job_id FK
      text role "input|output"
      text storage_key
      text original_filename
      text detected_mime
      bigint size_bytes
      text sha256
      jsonb probe_json
      timestamptz expires_at
    }
    JOBS {
      uuid id PK
      uuid session_id FK
      text kind "convert|download|archive|probe"
      text category "image|video|audio|document|archive"
      text status
      text target_format
      text preset
      jsonb options
      smallint progress
      smallint attempts
      text worker_id
      text error_code
      text error_message
      timestamptz created_at
      timestamptz started_at
      timestamptz finished_at
      timestamptz expires_at
    }
    JOB_EVENTS {
      bigserial id PK
      uuid job_id FK
      timestamptz ts
      text level
      text code
      text message
      smallint progress
    }
```

Key constraints/indexes: `jobs(session_id, created_at desc)`, `jobs(status) where status in ('queued','running')`, partial unique index preventing two active jobs for the same `input_asset_id`, `assets(storage_key) unique`, `assets.expires_at` btree for the sweeper. `used_bytes` updated in the same transaction as asset insert (quota enforcement cannot race).

### 7.2 Job state machine

```mermaid
stateDiagram-v2
    [*] --> queued
    queued --> validating: worker claims
    validating --> running: input + options valid
    validating --> failed: invalid input/options
    running --> verifying: tool exit 0
    running --> failed: tool error / timeout
    running --> canceled: cancel flag observed
    verifying --> succeeded: invariants pass
    verifying --> failed: invariants fail
    failed --> queued: retry (attempts < max, transient)
    succeeded --> expired: TTL sweeper
    failed --> expired: TTL sweeper
    canceled --> expired: TTL sweeper
    expired --> [*]
```

Rules: retries only for `transient` error codes (worker crash, storage blip, tool OOM); **never** retry validation failures or unsupported conversions. Cancellation is cooperative: set `cancel_requested_at`, worker polls between phases, then kills the child **process group** (SIGTERM → 5 s grace → SIGKILL) and marks the job canceled. A job is `expired` only after its blobs are deleted — never claim expiry while bytes still exist.

---

## 8. API specification

Base `/api/v1`. Session auth via `of_session` cookie (HttpOnly, Secure, SameSite=Lax) issued on first mutation; all mutations require `X-CSRF-Token` (double-submit). Machine-readable errors: `{ "error": { "code": "...", "message": "...", "field": "...", "trace_id": "..." } }`.

| Method | Path | Purpose |
|---|---|---|
| GET | `/capabilities` | Formats, codecs, presets, limits, losslessness classes (drives the whole UI) |
| POST | `/uploads/init` | Begin upload, quota + size check |
| PUT | `/uploads/{id}/parts/{n}` | Chunk upload (idempotent) |
| POST | `/uploads/{id}/complete` | Assemble + content-validate → `asset_id` |
| GET | `/uploads/{id}` | Upload status (resumable) |
| POST | `/jobs` | Create conversion job from `asset_id` |
| GET | `/jobs` | List (filter `status`, `category`, cursor pagination) |
| GET | `/jobs/{id}` | Job detail incl. input/output metadata |
| GET | `/jobs/{id}/events` | Progress/event log |
| GET | `/jobs/stream` | SSE multiplexed events for this session |
| POST | `/jobs/{id}/cancel` | Request cancellation |
| POST | `/jobs/{id}/retry` | Requeue failed (transient) job |
| GET | `/jobs/{id}/download` | Stream single output (`Range` supported) |
| GET | `/jobs/download?ids=…` | Stream ZIP of several outputs |
| DELETE | `/jobs/{id}` | Delete job + blobs now |
| POST | `/downloads/probe` | URL → platform, title, thumbnail, duration, formats |
| POST | `/downloads` | Create download job (`url`, `format_id`, consent flag) |
| GET | `/downloads/sources` | Enabled adapters + capability notes |
| GET | `/health/live`, `/health/ready` | Liveness / readiness (DB, broker, storage, ffmpeg present) |
| GET | `/metrics` | Prometheus (internal only) |

### 8.1 Examples

`POST /uploads/init`
```json
{ "filename": "holiday.mov", "size_bytes": 184320000, "declared_mime": "video/quicktime" }
```
```json
{ "upload_id": "up_01J...", "chunk_size": 8388608, "parts": 22,
  "expires_at": "2026-10-20T18:55:00Z", "limits": { "max_bytes": 2147483648 } }
```

`POST /jobs`
```json
{ "input_asset_id": "as_01J...", "target_format": "mp4",
  "preset": "balanced",
  "options": { "video_codec": "h264", "crf": 23, "audio_codec": "aac", "audio_bitrate_kbps": 128,
               "scale": "source", "preserve_metadata": true } }
```
```json
{ "id": "job_01J...", "status": "queued", "category": "video",
  "plan": { "mode": "transcode", "losslessness": "lossy",
            "audio_mode": "copy", "warnings": ["Subtitle tracks will be dropped for MP4"] },
  "estimated": { "duration_ms": 98000, "size_bytes": null } }
```
> The `plan` object is computed **before** work starts and returned to the UI, so the user sees "video re-encode, audio stream copy" up front instead of after the fact. This is the key UX/honesty mechanism.

`GET /jobs/{id}` (excerpt)
```json
{ "id": "job_01J...", "status": "succeeded", "progress": 100,
  "input":  { "mime": "video/quicktime", "size_bytes": 184320000, "video": { "codec": "h264", "width": 1920, "height": 1080, "fps": 29.97 }, "audio": [{ "codec": "aac", "channels": 2, "sample_rate": 48000 }] },
  "output": { "mime": "video/mp4", "size_bytes": 94123000, "video": { "codec": "h264", "width": 1920, "height": 1080, "fps": 29.97 }, "audio": [{ "codec": "aac", "channels": 2, "sample_rate": 48000 }] },
  "result": { "size_delta_pct": -48.9, "losslessness_achieved": "lossy", "warnings": [] },
  "outputs": [{ "asset_id": "as_01K...", "label": "holiday.mp4" }] }
```

`POST /downloads/probe`
```json
{ "url": "https://example.com/watch?v=…" }
```
```json
{ "platform": "youtube", "adapter": "ytdlp", "supported": true,
  "title": "…", "duration_s": 214, "thumbnail": "https://…",
  "formats": [{ "id": "137", "container": "mp4", "vcodec": "h264", "height": 1080, "fps": 30, "has_audio": false, "approx_bytes": 88000000 }],
  "requires_merge": true,
  "notice": "Only download content you own or are permitted to download." }
```

Error example: `422 { "error": { "code": "UNSUPPORTED_CONVERSION", "message": "HEIC → SVG is not supported.", "trace_id": "req_…" } }`

Error codes are a closed enum (`UNSUPPORTED_CONVERSION`, `FILE_TOO_LARGE`, `FILE_TYPE_REJECTED`, `FILE_CORRUPT`, `PROCESSING_TIMEOUT`, `QUOTA_EXCEEDED`, `RATE_LIMITED`, `URL_BLOCKED_PRIVATE`, `URL_UNSUPPORTED_PLATFORM`, `SOURCE_UNAVAILABLE`, `CANCELED`, `INTERNAL`). The UI maps codes to recovery guidance; raw tool output never reaches the client.

---

## 9. Supported-format compatibility matrix

Legend — **L** lossless from source · **N** no *additional* loss (re-wraps already-lossy data) · **R** lossy re-encode · **C** stream copy / remux (no re-encode) · **—** not supported · `*` caveat below.

### 9.1 Images (output columns)

| from ↓ / to → | JPG | PNG | WebP | AVIF | HEIC | TIFF | GIF | BMP | ICO | SVG |
|---|---|---|---|---|---|---|---|---|---|---|
| JPG | R | N | N | R | R | N | R | N | R | — |
| PNG | R* | L | L* | R | R | L | R* | L* | R* | — |
| WebP | N | N | L/R | R | R | N | N | N | R | — |
| AVIF | N | N | N | R | R | N | R | N | R | — |
| HEIC | N | N | N | R | R | N | R | N | R | — |
| TIFF | N | L* | N | R | R | L* | R | N | R | — |
| GIF | N | N | L* | R | R | N | L | N | R | — |
| BMP | N | L | N | R | R | L | R | L | R | — |
| ICO | N | N | N | R | R | N | R | N | L* | — |
| SVG | R* | R* | R* | R* | R* | R* | R* | R* | R* | L* |

`*` caveats:
- **Raster → JPG** flattens alpha (composite on white or user-chosen colour, warned in `plan`).
- **PNG → WebP** uses lossless WebP mode (large files) — lossy mode is offered as an explicit opt-in.
- **→ GIF** quantises to 256 colours and reduces alpha to 1 bit; for animation, warn about size.
- **→ ICO** requires ≤ 256 px; larger sources are downscaled (reported).
- **→ SVG** only from vector sources (sanitise/re-serialise); raster→vector tracing is post-MVP.
- **TIFF → PNG** is L for 8/16-bit RGB/Grey; CMYK and multi-page need conversion (first page only, warned).
- **BMP** alpha is preserved only as 32-bit BGRA; some viewers ignore it (warn).
- **SVG → raster** is a *render*, not a lossless transform; choose DPI/width explicitly.

Extras planned: `-auto-orient` handling for EXIF orientation (bake or preserve toggle), ICC profile preservation (`keep_icc`), EXIF strip/keep toggle (GPS must default to **strip**), animation (GIF/WebP/APNG) frame policy = preserve or first-frame-only, colour depth (8/16-bit), chroma subsampling for JPEG (4:4:4 for High preset).

### 9.2 Video (output columns)

| from ↓ / to → | MP4 H.264 | MP4 H.265 | MKV | WebM VP9 | WebM AV1 | MOV | AVI | GIF | MP3 | WAV |
|---|---|---|---|---|---|---|---|---|---|---|
| MP4 H.264 | C/R | R | C* | R | R | C | C* | R* | R | R |
| MP4 H.265 | R | C/R | C* | R | R | C* | — | R* | R | R |
| MOV H.264 | C | R | C | R | R | C | C* | R* | R | R |
| MKV H.264 | C* | R | C | R | R | C | C* | R* | R | R |
| WebM VP9 | R | R | C | C/R | R | R | — | R* | R | R |
| WebM AV1 | R | R | C | R | C/R | R | — | R* | R | R |
| AVI (MPEG-4) | R | R | C | R | R | R | C | R* | R | R |
| WMV / FLV | R | R | R | R | R | R | R | R* | R | R |
| MPEG-2 | R | R | C | R | R | R | C* | R* | R | R |
| 3GP / M4V | C | R | C | R | R | C | C* | R* | R | R |

`*` caveats:
- **C\*** = container/stream incompatibility: MKV→MP4 must drop or convert subtitles (SRT→mov_text) and may drop chapters/tags; MP4 tag space is limited (`-movflags use_metadata_tags`).
- **→ AVI** with H.264 is technically legal but broadly unsupported by players — offer MPEG-4 Part 2 instead, or warn.
- **→ GIF** requires re-encode, a short duration cap (MVP: ≤ 15 s) and reduced resolution; expect 5–20× larger files. Always warn.
- **Multi-stream sources** (2 audio tracks, 3 subtitle tracks): default = keep all compatible, else drop with explicit `plan.warnings`; MVP may default to first video + first audio + all audio tracks that fit the container.
- **HDR / 10-bit**: MVP preserves only with compatible codec (x265, AV1, VP9 Profile 2); HDR→SDR tone mapping is post-MVP (would be lossy and must be flagged).
- **VFR sources** normalised only when a target requires it (reported).

### 9.3 Audio (output columns)

| from ↓ / to → | MP3 | WAV | FLAC | AAC/M4A | OGG Vorbis | Opus | AIFF | WMA |
|---|---|---|---|---|---|---|---|---|
| MP3 | R | N | N* | R | R | R | N | R |
| WAV (PCM) | R | L | **L** | R | R | R | L | R |
| FLAC | R | **L** | L | R | R | R | L | R |
| AAC/M4A | R | N | N | C/L | R | R | N | R |
| OGG Vorbis | R | N | N | R | C | R* | N | R |
| Opus | R | N | N | R | R* | C | N | R |
| AIFF | R | L | **L** | R | R | R | L | R |
| WMA | R | N | N | R | R | R | N | R |

`*` notes: MP3→FLAC/WAV stores the already-lossy signal — **N**, never "lossless from source". Vorbis↔Opus always re-encodes (different bitstream) — R. Opus is internally 48 kHz; other sample rates are resampled (report it). Channel counts preserved by default (mono/stereo/5.1 where the target allows); downmix requires explicit opt-in.

### 9.4 Documents and archives

| from ↓ / to → | PDF | DOCX | TXT/MD | HTML | RTF | EPUB | XLSX | CSV | Images |
|---|---|---|---|---|---|---|---|---|---|
| PDF | L* | — (MVP) | N* | R | — | — | — | — | R* |
| DOCX | R* | L | R | R | R | R | — | — | — |
| TXT / MD | R | R | L | R | R | R | — | — | — |
| HTML | R* | — | R | L | R | R | — | — | — |
| RTF | R | R | R | R | L | — | — | — | — |
| EPUB | R* | — | R | R | — | L | — | — | — |
| XLSX | — | — | R | — | — | — | L | N* | — |
| CSV | — | — | R | R | — | — | L | L | — |
| ZIP/7Z/TAR | — | — | — | — | — | — | — | — | repack → ZIP/7Z/TAR (L*) |
| Images | R* | — | — | — | — | — | — | — | L/N (image matrix) |

`*` caveats: **PDF→\*** structural ops (merge, split, linearise, rotate, metadata edit) are lossless with pikepdf/qpdf and are MVP-adjacent; PDF→DOCX is explicitly **out of MVP** (fidelity is poor without commercial tools). PDF→TXT is text extraction (layout lost; scanned PDFs need OCR → post-MVP). PDF→image is a render at chosen DPI. Images→PDF is *lossless* for JPEG sources via `img2pdf` (embed without re-encode). DOCX→PDF uses LibreOffice, so layout is close but never identical (fonts, spacing, page breaks) — this is a re-layout, hence R. HTML→PDF uses Chromium with JS disabled.

**HTTP API matrix:** `GET /capabilities` returns this data machine-readably, including `losslessness` per pair, `requires: ["ffmpeg","libx265"]`, and `availability: available | degraded | disabled` so the UI can grey out options with an explanation instead of erroring after upload.

---

## 10. Conversion engine and quality policy

### 10.1 Engine design

```python
class Converter(Protocol):
    category: str
    def available(self) -> Availability: ...          # tools present + licence flags
    def probe(self, path: Path) -> ProbeResult: ...   # ffprobe / vips / pdfium
    def plan(self, probe, target: Format, preset: Preset, opts) -> Plan: ...
    def command(self, plan, src: Path, dst: Path) -> list[list[str]]: ...  # argv arrays only
    def run(self, plan, src, dst, on_progress) -> None: ...
    def verify(self, plan, src, dst) -> VerifyResult: ...
```

`plan()` is pure and returns the object shown to the user **before** work starts: `mode` (`copy` | `remux` | `transcode` | `render` | `repack`), `losslessness`, `warnings[]`, `requires[]`, `estimated`. `command()` returns **argv arrays** built from validated enums and integers only — never a shell string, never a user-supplied token inside an argument position.

Decision order (the "no unnecessary re-encode" ladder):
1. **Container-only change and streams already compatible?** → `-c copy` (remux). Video MP4→MKV is a pure remux; it is *lossless* and takes seconds.
2. **Same codec, different container/profile with no re-encode possible?** → copy + fix container flags.
3. **Video copy, audio re-encode** (or vice versa) where only one track needs changing — always prefer partial re-encode.
4. **Full re-encode** with the highest-quality preset the user chose.
5. **Lossless re-encode** (FFV1 in MKV, FLAC, PNG/TIFF, WebP-lossless) — offered when the target supports it, with honest size expectations.
6. **Refuse** when the pair is unsupported or would silently destroy the only copy of important data.

### 10.2 Losslessness vocabulary (used consistently in UI, API, docs)

| Label | Meaning | Example |
|---|---|---|
| `lossless` | Output is sample-exact (or bit-exact for already-compressed passthrough) relative to input | WAV→FLAC, FLAC→WAV, PNG→PNG, TIFF→PNG, MP4→MKV `-c copy`, ZIP→TAR |
| `no_additional_loss` | Re-encoded/decoded but no *new* lossy step imposed | MP3→WAV, JPG→PNG, lossy-WebP→PNG |
| `lossy` | A new lossy encode happened; quality is now bounded by this step | PNG→JPG, MP4 H.264→VP9, FLAC→MP3 |
| `destructive` | Lossy **and** resolution/frame-rate/channels/alpha/timebase changed | →GIF, →ICO with downscale, downmix, resize |

The UI must never render the word "lossless" unless the plan says `losslessness === "lossless"`. A source that is already lossy can never regain information; the app states this in the plan for the MP3→FLAC case.

### 10.3 Quality presets

| Preset | Images | Video | Audio (lossy targets) |
|---|---|---|---|
| **Original** | Only shown when a `lossless` path exists: recompress PNG (lossless), TIFF→PNG, WebP-lossless, 4:4:4. No resize, ICC + EXIF preserved | `-c copy` remux; if impossible, preset disabled with reason | FLAC/WAV/PCM, or `-c copy`; no resample |
| **Lossless** (explicit) | FFV1-like equivalents: PNG/WebP-lossless/TIFF-deflate | FFV1 + FLAC in MKV (huge, warned) | FLAC, WAV |
| **High** | JPEG q=92 4:4:4 / WebP q=90 m=6 / AVIF q≈63 s=4 / keep ICC | x264 CRF 18 preset `slow`, x265 CRF 20 `slow`, SVT-AV1 CRF 24 preset 4; AAC 192k or Opus 160k; audio **copy** when already compatible | MP3 256k CBR/V0, AAC 192k, Opus 128k |
| **Balanced** | JPEG q=82 4:2:0 / WebP q=80 / AVIF q≈50 | x264 CRF 23 `medium`, x265 CRF 25, AV1 CRF 30; AAC 128k, Opus 96k | MP3 192k, AAC 128k, Opus 96k |
| **Small** | JPEG q=70 / WebP q=65 / AVIF q≈38 | x264 CRF 28 `faster` + `-tune stillimage`? no: `-preset veryfast`; optional max-height cap (explicit opt-in, default **off** — no silent downscale) | MP3 128k, AAC 96k, Opus 64k |

Cross-cutting preset rules: never upscale; never change aspect ratio (pad only with explicit letterbox option); keep frame rate unless the user picks a cap; keep audio channels unless downmix is chosen; keep sample rate unless the target requires otherwise; two-pass only when a target bitrate is explicitly requested (otherwise CRF).

### 10.4 Validation after every job

| Check | Tool | Fail action |
|---|---|---|
| Output decodes, container parses | `ffprobe -v error -show_format -show_streams` | fail `OUTPUT_UNREADABLE` |
| Full-file decode of first and last 2 s | `ffmpeg -v error -i out -t 2 -f null -` and `-sseof -2` | fail `OUTPUT_CORRUPT` |
| Dimensions equal to plan (or planned resize) | ffprobe / vips | fail `OUTPUT_MISMATCH` |
| Duration within ±1 frame (or ±200 ms for audio) | ffprobe | warn or fail (configurable) |
| Expected stream set (video/audio/subtitle counts) | ffprobe | fail if planned stream missing |
| Alpha channel present when expected | vips `has_alpha` | fail |
| ICC profile present when `keep_icc` was requested | vips `get_blob("icc-profile-data")` | warn |
| Audio channels + sample rate per plan | ffprobe | warn |
| Image decodes fully (pixel pass) | `vips avg` / full decode | fail |
| PDF structure valid | `qpdf --check` | fail |
| Archive integrity + no path escapes | libarchive full read + entry guard | fail |
| Size delta sanity (e.g. output > 3× input with `Small` preset) | arithmetic | warn in UI, still succeed |
| SHA-256 recorded | hashlib | always |

Invariants are **derived from the plan**, so "preserve 1920×1080" is checked as a fact rather than assumed.

---

## 11. Downloader: adapter design and constraints

### 11.1 Design

```
DownloadAdapter (Protocol)
  name, platforms[], requires_network = True
  supports(url) -> bool
  probe(url, ctx) -> MediaInfo | Unsupported
  formats(media) -> [FormatChoice]
  download(media, choice, ctx, on_progress) -> Path
  capabilities() -> PlatformNotes   # auth needed? DRM? geo? ToS notes
```

Adapters: `YtDlpAdapter` (primary, generic), `HttpDirectAdapter` (direct media URLs with strict SSRF rules), `OfficialApiAdapter` (interface reserved; not implemented — e.g. Vimeo/YouTube Data API return metadata only, and that is documented honestly). Adapter registry is config-driven: `DOWNLOADS_ENABLED_ADAPTERS=ytdlp` — if an adapter breaks or a platform changes, it is disabled without touching the rest of the app.

### 11.2 Platform constraints (stated in the UI, not buried in docs)

| Platform | Realistic path | Constraint |
|---|---|---|
| Direct HTTP(S) media (`.mp4`, `.mp3`, HLS/DASH manifest) | `HttpDirectAdapter` | SSRF rules; no auth-walled content; HLS needs FFmpeg |
| YouTube | `yt-dlp` (Innertube) | **ToS: downloading is not permitted except where the platform allows it** (own uploads, licensed content, platform-offered downloads). Frequently breaks. Official Data API v3 gives metadata only — no media |
| Vimeo / Dailymotion / SoundCloud | `yt-dlp` extractors | Same ToS posture; some require authentication/OAuth for full quality |
| Instagram / TikTok / X | `yt-dlp` extractors, frequently broken | Login walls, geo-blocks, aggressive anti-bot; treat as *degraded*, never promised |
| Netflix / Spotify / Audible / any DRM service | **Not supported, by design** | Bypassing DRM/access controls is prohibited — no adapter, no plugin hook |

Product stance: a first-run **consent + responsibility gate** (checkbox, recorded per session) that states: use only for content you own or are permitted to download; the operator of a self-hosted instance is responsible for compliance; the feature can be disabled entirely with one env var. Default in the shipped README: **downloader disabled** until the operator enables it.

Implementation notes: `yt-dlp` invoked as a subprocess with `--no-playlist` (default), `--max-filesize`, `--socket-timeout`, `--retries 2`, `--no-progress` + `--newline`/`--progress-template` for parsing, `-f` built from **our** validated format list (never a raw user string), output to a job-scoped directory, metadata written to our own `probe_json` (not trusted back). Pin the version, run a weekly smoke test, and log extractor failures by platform for the "known limitations" page.

---

## 12. Security threat model and mitigations

Assumption: every uploaded byte is hostile; every URL is an attack; the service is internet-facing; the operator is a solo developer with limited incident-response capacity.

### 12.1 Threats → mitigations → verification

| # | Threat | Mitigation | Verified by |
|---|---|---|---|
| T1 | Malicious/malformed file exploits a parser (FFmpeg, libheif, pdfium, LO) | Content sniffing before dispatch; run every converter in a container with read-only rootfs, non-root uid, dropped caps, `no-new-privileges`, seccomp default, memory/CPU/pids caps, wall-clock timeout; keep parsers pinned & patched; RCE impact contained to an ephemeral container with no network and no durable secrets | Fuzz-style corpus in CI; container escape checklist review |
| T2 | MIME/extension spoofing (`invoice.pdf.exe`, real PDF named `.png`) | Detect by magic bytes **and** by successful parse with the intended decoder; extension is only a hint; store with a UUID name and **no extension**; serve with `Content-Type` from our own detection + `X-Content-Type-Options: nosniff` + `Content-Disposition: attachment` | Security tests with 20+ spoofed fixtures |
| T3 | Path traversal / unsafe filenames | Disk path = `{storage_root}/{job_uuid}/{asset_uuid}` — user input never touches a path. Original filename stored in DB only, NFC-normalised, control chars stripped, ≤ 120 chars; emitted via RFC 5987 `filename*=UTF-8''…` | Unit tests with `../../etc/passwd`, `CON`, `..\\`, NUL bytes, 10k-char names, RTL overrides |
| T4 | Archive bombs / zip-slip | Entry count ≤ 1,000; total uncompressed ≤ 2 GiB; per-entry ratio ≤ 100:1; total ratio ≤ 50:1; depth ≤ 2; reject absolute paths, `..`, symlinks, hardlinks, devices, encrypted entries; extract **only** into the job dir with `dir_fd`-relative opens; stream entries rather than trusting headers | Generated bomb fixtures (small file, 10 GB declared), slip fixtures |
| T5 | Oversized upload / memory exhaustion | Size checked at init *and* enforced during chunk write; per-session quota; streaming to disk (never `await file.read()`); image ≤ 100 MP, video ≤ 2 GB / ≤ 3 h, doc ≤ 100 MB / 500 pages; hard `Content-Length` + counted bytes; request body cap at the proxy | Load test: 10 GB body rejected at byte 2 GB+1 |
| T6 | Malicious SVG (XXE, external refs, JS, huge render) | Parse with entity expansion disabled; strip `<script>`, `<foreignObject>`, `on*`, external `<image href>`; renderer container has **no network** and no filesystem access beyond the source; raster dimension cap (8,000 px longest edge, 50 MP); timeout 15 s | XXE fixture (`file:///etc/passwd`, billion-laughs), remote-image fixture, 100k-path SVG |
| T7 | Malicious HTML/office | HTML→PDF via Chromium with JS disabled, `--disable-web-security` off, network blocked at container level; LibreOffice with per-job `UserInstallation` profile, macro security = very high, network-less container | Fixtures with `<img src=http://169.254.169.254>`, macro-enabled docs (reject `.docm/.xlsm` in MVP) |
| T8 | SSRF via URL download | Scheme allowlist (http/https); resolve hostname; **reject** if *any* resolved IP is loopback, private (10/8, 172.16/12, 192.168/16), link-local (169.254/16 incl. metadata), CGNAT 100.64/10, ULA fc00::/7, multicast, reserved, or IPv4-mapped equivalent; **connect to the validated IP** (pin DNS) with correct Host/SNI; `allow_redirects=False` and re-validate **every** hop (max 5); re-resolve and re-check on each hop; block non-standard ports (allow 80/443 only, plus adapter-declared); bytes + seconds caps; block `file:`, `ftp:`, `gopher:`, `data:` | SSRF test suite against a local server + `169.254.169.254` + redirect chains + a rebinding simulator |
| T9 | DNS rebinding (TTL flip between check and connect) | Validate-to-connect on the **same resolved IP**; no re-resolution between validation and TCP connect; refuse if resolution differs from the pinned set; downloader only in a container with an egress-restricted proxy if the deployment allows | Integration test with a toggling resolver |
| T10 | Command injection | No `shell=True`, ever. argv arrays from validated enums/ints. User strings are never placed in argument positions (input/output paths come from UUIDs; format names from an enum allowlist). `-nostdin`, `-hide_banner`, `-loglevel error`. Subprocess env is an allowlist | Static grep gate in CI: `shell=True|os.system|subprocess.*shell` fails the build |
| T11 | Insecure temp files | One directory per job under a dedicated volume, mode 0700, no world-readable shared `/tmp`; cleaned by the sweeper and by `try/finally`; names are UUIDs; no predictable paths | Review + cleanup test |
| T12 | Cross-user access / IDOR | Every query filtered by `session_id`; unguessable UUIDv7 ids; ownership checked before streaming; no "public" output URLs in MVP (delivery is authenticated); `403`/`404` indistinguishable | API tests: session B requesting session A's job ids |
| T13 | XSS | React auto-escaping; no `dangerouslySetInnerHTML`; CSP `default-src 'self'; img-src 'self' data: blob:; object-src 'none'; frame-ancestors 'none'`; filenames rendered as text, never HTML; download origin separated by path + `nosniff` | Playwright test with a filename containing `<img src=x onerror=…>` |
| T14 | CSRF / CORS | SameSite=Lax cookie + double-submit CSRF header on all mutations; `Origin` checked server-side; CORS allowlist = the web origin only; no credentials on wildcard | API tests with absent/foreign origin |
| T15 | Auth/session abuse | MVP is anonymous but session-scoped: HttpOnly cookie, rotation on first write, per-session quota; no accounts means no password attack surface (explicitly documented as a limitation) | Session tests |
| T16 | Resource exhaustion / DoS | Per-IP and per-session rate limits (Redis token bucket), global queue depth cap → `429` + `Retry-After`; worker concurrency caps; per-job timeouts; proxy body limits; fail-closed when the queue is saturated | Load test; 429 behaviour test |
| T17 | Secrets/dependency exposure | `.env` never committed; `gitleaks` pre-commit; `pip-audit` + `npm audit --omit=dev` in CI; Dependabot/Renovate; pinned lockfiles; images rebuilt weekly | CI gates |
| T18 | Information disclosure | Error responses carry `code` + `trace_id` only; raw stderr goes to logs with the job id, never to the client; `/metrics` internal-only; health endpoints reveal no versions or paths; no directory listing | Response-schema tests asserting no `path`/`stack` fields |
| T19 | Log/PII leakage | Structured logs: `job_id`, `code`, durations, sizes; filenames hashed by default (`log_filenames=false`), URLs logged as scheme+host only; 14-day retention | Log review checklist |
| T20 | Supply-chain in converter images | Digest-pinned base images, minimal packages, no compilers in runtime layer, `docker scout`/`trivy` scan in CI | CI scan report |

### 12.2 Resource limits (MVP defaults, tunable via env)

| Limit | Value | Rationale |
|---|---|---|
| Max upload per file | image 50 MB · audio 500 MB · video 2 GB · doc 100 MB · archive 500 MB | Fits 16 GB host with 4 image / 1 video worker |
| Max image pixels | 100 MP | Decode memory ≈ 400 MB at 8-bit RGBA |
| Max video duration | 3 h | Keeps worst-case transcode bounded |
| Max pages (PDF/office) | 500 | LO/pdfium time |
| Max archive entries / uncompressed | 1,000 / 2 GiB | Bomb resistance |
| Session quota | 5 GB total, 50 jobs/day, 20 uploads/hour | Abuse control |
| Concurrent jobs per session | 3 | Fairness on one host |
| Global queue depth | 500 | Fail fast before DB/disk melt |
| Job timeout | image 60 s · audio 10 min · video 30 min · doc 180 s · download 20 min | Hard kill via process group |
| Download cap | 2 GB, 1,500 MB/min, 5 redirects | SSRF + abuse |
| Output TTL | 24 h (configurable) | Storage hygiene |
| Upload chunk | 8 MiB | Resume + proxy friendliness |

Host budget (8 vCPU / 16 GB): web 1 GB, API 1 GB, Valkey 512 MB, Postgres 1 GB, workers ≈ 2.5 GB image + 4 GB video + 2 GB doc (with `-threads 4` for video, 2 for image). Leave ≥ 2 GB headroom; never co-schedule two video transcodes on this box.

---

## 13. UI / UX plan

### 13.1 Routes

| Route | Content |
|---|---|
| `/` | Dashboard: dropzone, quick actions (Convert / Download / Inspect), recent jobs, storage usage |
| `/convert/image`, `/convert/video`, `/convert/audio`, `/convert/document` | Tool pages: dropzone → detected file cards → format/preset/options → queue |
| `/downloader` | URL input, source badge, media card (thumb, duration, format table), consent gate |
| `/jobs` | Queue table with filters (active / done / failed), batch select, batch ZIP download, clear-all |
| `/jobs/[id]` | Detail: plan, progress, metadata before/after, size comparison, warnings, download/delete/retry |
| `/settings` | Theme, default preset, auto-delete TTL, (later) account + API key |
| `/docs` | Rendered OpenAPI (Scalar) + link to `docs/formats.md` |

### 13.2 Reusable components

`FileDropzone` (drag, paste, picker, keyboard "Choose files" button — never drag-only) · `UploadProgressList` · `DetectedFileCard` (icon, name, type badge, size, remove) · `FormatSelect` (grouped, disabled options explained by tooltip) · `PresetSelector` (radio cards with losslessness badge) · `AdvancedOptions` (collapsible: codec, CRF/bitrate, resolution, fps, channels, metadata toggles) · `PlanSummary` ("Video re-encode · Audio copy · 2 warnings") · `JobCard` / `JobQueueTable` · `StatusBadge` · `DeterminateProgress` (from real events only) · `SizeComparisonBar` · `MetadataPanel` (tabs: Video/Audio/Image/Document) · `WarningList` · `ErrorBanner` (code → guidance + retry) · `DownloadButton` (single + ZIP) · `DeleteDialog` (typed confirm) · `EmptyState` · `UrlInput` + `SourceBadge` · `ConsentGate` · `ThemeToggle` · `LiveRegion` (aria-live for status changes).

### 13.3 Key flows

1. **Convert (happy path):** drop → 200 ms upload start → detected card with real type → target format preselected from "best lossless-compatible" → preset → `PlanSummary` preview → Create job → optimistic queue row → SSE progress → output card flips to Ready with size delta → download.
2. **Heavy video:** drop → warn "2 GB, ~6 min at Balanced" → job queued with position → live progress (fps, speed, ETA from FFmpeg) → can navigate away (job continues, badge in header) → cancel → confirm → status `Canceled`, partial file deleted.
3. **Impossible request:** user picks a disabled target → explanation inline ("HEIC encoding needs a patent-licensed codec and is disabled on this instance") — no dead-end upload.
4. **Failure + recovery:** `PROCESSING_TIMEOUT` → banner with the limit hit, suggested lower preset, Retry button; raw logs behind "details" link (job id + trace id).
5. **Downloader:** paste URL → validation spinner → platform badge → format table → consent gate (once) → download → same job UX as conversion.
6. **Cleanup:** delete one → confirm → row disappears, bytes freed; "Delete all" clears queue + storage; TTL countdown visible on each output.

### 13.4 UX rules

- Progress is `DeterminateProgress` only from backend events; before the first event, show "Queued — waiting for a worker" (no fake 30 %).
- Every destructive action is reversible where possible (soft delete 24 h? MVP: hard delete with typed confirm) and always confirmed.
- Format/preset selector shows **why** something is disabled — never a silent no-op.
- No animation longer than 150 ms; respect `prefers-reduced-motion`; no spinners where a skeleton works.
- Empty states explain the next action in one sentence + primary button.
- Accessible: full keyboard path (dropzone → picker → format → preset → submit), visible focus rings, labelled controls, `aria-live="polite"` on job status, 4.5:1 contrast in both themes, 44 px minimum touch targets, responsive from 360 px.
- Honest microcopy: "No additional quality loss" vs "Lossless" vs "Re-encoded" — the words are computed, not chosen by a designer.

### 13.5 Wireframe notes (text)

- **Dashboard:** header (logo, theme, job badge) → 2-column hero (left: dropzone + accepted-types line; right: 3 quick-action cards) → "Recent" table (4 rows) → footer with limits and a short honesty note.
- **Image page:** left column = files + settings stack; right column = sticky "Plan" card with summary, Create button, and limits. Collapses to single column < 1024 px, Plan card becomes a bottom sheet.
- **Job detail:** top = status + progress + actions; middle = before/after metadata tables side by side (stacked on mobile); bottom = warnings + event log (collapsed).

---

## 14. Performance and reliability

| Concern | Design |
|---|---|
| Uploads | 8 MiB chunked, resumable, sequential (parallel chunks add complexity for little gain on a single host); streaming writes; no full-body buffering |
| Downloads | `FileResponse`-style streaming with `Range`; ZIP built on the fly; never load a whole blob in memory |
| Long jobs | All conversion is queued; HTTP requests stay < 1 s; SSE heartbeats every 15 s; polling fallback 2 s |
| Progress | FFmpeg `-progress pipe:1` → parse `out_time_ms`/`speed`/`fps` → throttle to 1 write/s (avoid DB spam); image/doc = phase-based steps |
| Cancellation | Flag + process-group kill; cancellable during `queued` (immediate) and `running` (≤ 6 s) |
| Retries | Transient only, max 2, exponential backoff 5 s/30 s, jitter; retry counter visible |
| Concurrency | Per-category semaphores: image 4, audio 3, video 1 (2 if hardware encoder detected), doc 2, download 3; also global queue cap |
| Threads | `ffmpeg -threads 4` video / 2 image; libvips honours `VIPS_CONCURRENCY=2`; LibreOffice serialised per container |
| Health | `/health/ready` checks DB, broker, storage write+read, ffmpeg binary, libvips import, disk free ≥ 5 GB |
| Metrics | `omniforge_jobs_total{category,status}`, `job_duration_seconds` histogram, `queue_depth`, `storage_bytes`, `conversion_failures_total{code}`, `worker_busy` |
| Logs | JSON lines, `trace_id` propagated from HTTP → queue → worker; job-scoped duration/size/code |
| Failure modes | DB down → 503 with retry advice; broker down → uploads still accepted but jobs stay `queued` with banner; disk < 5 GB → refuse new jobs, keep downloads working; worker crash → job re-queued after visibility timeout |
| Sweeper | Every 10 min: expire TTL blobs, recompute `used_bytes`, delete orphan files, log counts |

Tuning formula (documented in `docs/deployment.md`): `video_workers = max(1, floor((cores − 2) / 4))`, `image_workers = max(2, cores − 2 * video_workers)`, worker memory ≈ 1.5 GB × video_workers + 350 MB × image_workers. On this 8-core host: 1 video + 4 image.

---

## 15. Testing and acceptance criteria

### 15.1 Pyramid

| Level | Scope | Tooling |
|---|---|---|
| Unit | `plan()` decisions for every matrix pair (property-based where possible), preset→argv mapping, filename sanitiser, archive guards, URL validator/IP classifier, error-code mapping | pytest + Hypothesis |
| Integration | Each converter against real fixtures (image, audio, video, doc, archive, SSRF server) inside containers | pytest + testcontainers (or compose-based runner) |
| Contract | API schemas vs OpenAPI; front-end client generated and type-checked | `openapi-typescript` + `tsc --noEmit`; Schemathesis for fuzzed API calls |
| Frontend | Component tests: dropzone, format disablement, plan rendering, error mapping, a11y | Vitest + React Testing Library + `vitest-axe` |
| E2E | Upload→convert→download; cancel; retry; delete; downloader consent gate; theme; mobile viewport; keyboard-only run | Playwright |
| Security | Spoofed types, traversal names, zip bombs/slip, XXE SVG, HTML beacon, SSRF (loopback/metadata/redirect/rebinding), oversized, rate limit, IDOR, CSRF, XSS filename | pytest security suite + OWASP ZAP baseline (post-MVP) |
| Performance | 100 MB upload, 10-min video transcode, 20 concurrent image jobs, memory ceiling assertion | locust/k6 script |

### 15.2 Fixtures (licence-clean)

Generated by `scripts/make-fixtures.py` using FFmpeg/libvips primitives (sine tones, `testsrc2`, gradients, multi-track MKV, VFR clip, 10-bit clip, alpha PNG, animated GIF/WebP, 16-bit TIFF, ICC-tagged JPEG, EXIF-rotated JPEG) — **no third-party media needed**. Plus CC0/CC-BY samples where realism matters (Big Buck Bunny — CC-BY 3.0, attribution recorded in `docs/third-party.md`). Hostile fixtures generated locally (bomb archives with declared-but-uncompressed headers, XXE SVG, polyglot PDF/PNG).

### 15.3 Acceptance criteria (excerpt)

| Feature | Acceptance |
|---|---|
| Upload | 2 GB file succeeds with 8 MiB chunks; interrupted upload resumes; oversize rejected at byte N+1; spoofed `.png` containing ELF/PDF rejected with `FILE_TYPE_REJECTED` |
| Image convert | PNG(alpha)→WebP preserves alpha (verified with vips); EXIF-rotated JPEG honors orientation; ICC profile retained when requested; no upscaling |
| Video convert | MP4→MKV is `mode: copy`, produces byte-identical streams (sha256 of packets), duration within 1 frame; MP4→WebM re-encodes and reports `lossy` |
| Audio convert | WAV→FLAC→WAV round-trips **bit-identical** (sha256 of PCM); reported as `lossless` |
| Plan honesty | UI never renders "Lossless" unless API says so (asserted in E2E for 10 pairs) |
| Jobs | Progress monotonic; cancel within 6 s; retry only for transient codes; no job stuck > timeout + 60 s |
| Delivery | Range request returns 206; ZIP of 3 outputs is valid and streamed (`unzip -t`) |
| Cleanup | After TTL, blob gone, DB `expired`, `used_bytes` decremented |
| Downloader | Private/loopback URL blocked before any connection; DRM platform returns `UNSUPPORTED_PLATFORM`; consent required once per session |
| Security | No response contains a filesystem path or stack trace; all 40+ security fixtures handled without a 500 |
| A11y | Keyboard-only E2E passes; axe reports zero serious issues on 6 pages; both themes at 4.5:1 |

---

## 16. Phases, deliverables, DoD

Estimates assume **one experienced developer**, ideal days, no unrelated interruptions. Multiply by ~1.4 for calendar reality.

### Phase 0 — Discovery and architecture decisions (2–3 d)
**Deliverables:** repo init + `PLAN.md` committed; ADRs (D-01…D-08 from §18); `capabilities.yaml` v1 (image + AV only); `docs/threat-model.md` v1; `docs/quality-policy.md` v1; dev environment working (WSL2 or native, ffmpeg/vips present, `docker compose` up).
**Deps:** none. **DoD:** `docker compose config` valid, `ffmpeg -version` and `python -c "import pyvips"` succeed, decisions recorded.
**Risks:** toolchain install time on Windows; GPL/HEIC licensing clarity.
**Verify:** `git log --oneline`, `ffprobe -version`, `docker compose config -q`, `python -m pytest --collect-only`.

### Phase 1 — Foundation and basic UI (5–7 d)
**Deliverables:** monorepo skeleton; FastAPI app with settings/logging/error envelope/health; Next.js shell with theme + layout + dashboard + empty states; OpenAPI client generation; compose (web, api, valkey, postgres); Alembic baseline; CI (lint, typecheck, unit tests, `shell=True` gate).
**Deps:** Phase 0. **DoD:** `docker compose up` serves a themed dashboard that talks to `/capabilities`; CI green; `/health/ready` reports all green.
**Risks:** over-engineering the design system early. **Verify:** `pnpm -C apps/web build`, `uv run ruff check .`, `pytest -q`, `curl localhost:8000/health/ready`.

### Phase 2 — Upload pipeline + image conversion (6–8 d)
**Deliverables:** chunked upload + resume; magic-byte detection; storage abstraction (local); job model/queue/worker for images; vips + Pillow adapters; presets for images; metadata + size comparison; SSE progress; download/delete; sweeper; image tests + security fixtures.
**Deps:** Phase 1. **DoD:** all image matrix pairs return correct `losslessness`; alpha/ICC/EXIF tests pass; cancel + retry + expiry work; 100 MB upload stable.
**Risks:** vips option mapping per format; ICC/EXIF edge cases. **Verify:** `pytest tests/integration/test_images.py -q`, `scripts/smoke.sh`, manual: 3 formats round-trip.

### Phase 3 — Audio/video (7–9 d)
**Deliverables:** ffprobe probe model; plan/command builder (copy vs transcode ladder); FFmpeg runner with progress + process-group kill + timeouts; multi-stream mapping; subtitle/chapter handling; verification suite; presets; worker image with pinned FFmpeg; batch ZIP.
**Deps:** Phase 2 (job infra). **DoD:** MP4→MKV remux is `copy` and packet-identical; WAV→FLAC→WAV bit-identical; 10-min 1080p job completes within budget & memory cap; cancel kills child process; output always verified.
**Risks:** FFmpeg argv correctness across containers; HDR/10-bit edge cases; GPL build documentation. **Verify:** `pytest -m av`, `ffprobe -show_streams` assertions, 20-job soak test.

### Phase 4 — URL downloader (5–7 d)
**Deliverables:** adapter protocol + registry; SSRF-hardened HTTP client (pinned IP, redirect re-validation, port allowlist); `yt-dlp` adapter with format listing; probe → select → download; consent gate; per-platform notes; egress-restricted container; SSRF test suite.
**Deps:** Phase 3 (progress/verification reuse). **DoD:** blocked-host suite (loopback, 10/8, 169.254.169.254, redirect chain, rebinding sim) all pass; a direct MP4 URL downloads end-to-end; DRM/unsupported platforms fail cleanly; feature disable-able by env.
**Risks:** ToS/legal, extractor breakage, false sense of permanence. **Verify:** `pytest -m security`, `pytest -m downloader` (network-marked, skipped in CI), manual smoke.

### Phase 5 — Documents and archives (6–8 d)
**Deliverables:** PDF (pikepdf/qpdf/pdfium) ops; LibreOffice worker; Pandoc conversions; CSV/XLSX; archive pack/unpack with guards; image→PDF (lossless JPEG embed); document matrix + UI page; heavy container image.
**Deps:** Phase 3 (worker patterns). **DoD:** DOCX→PDF works offline in ≤ 180 s for 50 pages; PDF merge/split lossless; archive guard suite passes; no macro execution.
**Risks:** LibreOffice weight/flakiness; PDF→DOCX expectations must be **refused**, not faked. **Verify:** `pytest -m docs`, `qpdf --check` on outputs, container size budget check.

### Phase 6 — Hardening, security, observability (6–8 d)
**Deliverables:** full threat-model tests; rate limiting + quotas; CSP/CORS/CSRF verification; structured logs + Prometheus metrics + dashboards-lite; `pip-audit`/`npm audit`/trivy in CI; error-code audit; load test; accessibility audit; ADR updates.
**Deps:** Phases 2–5. **DoD:** zero high findings in dependency scans; 40+ security fixtures all handled; load test meets p95 targets; axe clean.
**Risks:** discovering architectural flaws late — mitigate by testing security in each phase, not only here. **Verify:** `uv run pip-audit`, `npm audit --omit=dev`, `trivy image …`, `pytest -m security`, k6 report.

### Phase 7 — Deployment, docs, portfolio polish (4–5 d)
**Deliverables:** production compose + Caddy TLS + volumes + backups; `README.md` with screenshots/GIF; `docs/*` complete; format matrix page generated from YAML; demo script + 4 screenshots; CV bullets written from verified behaviour; known-limitations page; licence/attribution.
**Deps:** Phase 6. **DoD:** fresh VPS deploy from README in < 30 min; docs match reality (every claim checked); demo video recorded.
**Risks:** scope creep in polish. **Verify:** clean-VM deploy dry run, link-check, `docs` build.

---

## 17. Deployment and operations

**Compose services:** `web` (Next standalone), `api` (uvicorn, 2 workers), `worker-image`, `worker-av`, `worker-doc` (LibreOffice/pandoc/pdfium), `worker-download` (only service with egress), `valkey`, `postgres`, `caddy` (TLS + body limits + rate limit at edge), optional `minio` for S3-mode testing.

**Production target (recommended):** one Linux VPS, 4 vCPU / 8 GB / 80 GB SSD (Hetzner CPX31 ≈ €15/mo) for a demo instance; storage on a mounted volume; daily `pg_dump` + volume snapshot; 24 h output TTL keeps disk small. Scaling path: second host for `worker-av`, then S3 + managed Postgres.

**Hardening:** reverse proxy body cap (2 GB video / 50 MB default), timeouts, `X-Forwarded-*` trust configured explicitly, containers non-root + read-only rootfs + `tmpfs` for scratch, only `caddy` publishes ports, internal network for DB/broker, no secrets in images, `.env` on host (0600).

**Backups/retention:** DB daily + PITR via WAL if desired; blobs are ephemeral by design (documented); audit rows 30 days; logs 14 days.

---

## 18. Risks, assumptions, unresolved decisions

| ID | Risk / decision | Impact | Mitigation / recommendation |
|---|---|---|---|
| R-01 | **FFmpeg GPL** build required for x264/x265 | Distribution obligations | Ship as separate process; publish the exact build recipe + source link; document in `third-party.md`. Acceptable for a portfolio/self-hosted app |
| R-02 | **HEVC/HEIC patents** unsettled | Legal ambiguity if encoding | **Decode-only by default**; encoding behind `ENABLE_HEIC_ENCODE=false`; note it on the format page |
| R-03 | LibreOffice image size (~700 MB) + flakiness | Build/pull time, CI cost | Separate worker image, only pulled when documents are enabled; per-job profile dir; serialise conversions |
| R-04 | YouTube/IG/TikTok breakage + ToS | Feature credibility/legal | Adapter isolation, disable-by-default, "known limitations" page, never promise availability, consent gate |
| R-05 | No Docker/Git/FFmpeg installed | Blocks Phase 0 | Install prerequisites first (§4.3); verify in Phase 0 DoD |
| R-06 | Windows + path with space | Path bugs, WSL/Docker friction | Develop in WSL2 or rename folder to `omniforge` (D-01) |
| R-07 | Solo-dev scope creep | Never ships | MVP gate (§19); phases have hard DoD; defer features to v1.0 list |
| R-08 | Host resource contention (16 GB, 8 cores) | Failed jobs, bad demos | Concurrency caps + timeouts; 1 video worker; document tuning |
| R-09 | Parser 0-days (ffmpeg/libheif/pdfium) | RCE → container breach | No-network workers, read-only FS, non-root, weekly rebuild, caps |
| R-10 | Anonymous-only auth | No history/quota per person | Accept for MVP; document; v1.5 adds magic-link accounts |
| R-11 | Quality claims could be wrong | Credibility (core value) | Claims are computed from `plan()` and verified in `verify()`; test asserts UI never overstates |
| R-12 | SQLite-vs-Postgres divergence | Rework at deploy | Use Postgres from day 1 in compose; SQLite only for throwaway unit tests |

**Assumptions:** single operator/self-hosted; English UI (Bangla/other locales post-MVP); Linux containers in production; no payment/ads; copyrighted-media downloading is the operator's responsibility and disabled by default; the app is not a long-term file host (24 h TTL).

**Open decisions requiring your approval:** D-01…D-08 in §21.

---

## 19. Effort and MVP scope

| Phase | Ideal days | Cumulative |
|---|---|---|
| 0 Discovery/decisions | 2–3 | 3 |
| 1 Foundation + UI shell | 5–7 | 10 |
| 2 Upload + images | 6–8 | 18 |
| 3 Audio/video | 7–9 | 27 |
| 4 Downloader | 5–7 | 34 |
| 5 Documents/archives | 6–8 | 42 |
| 6 Hardening/observability | 6–8 | 50 |
| 7 Deploy/docs/polish | 4–5 | 55 |

**MVP (≈27 ideal days / 6–7 calendar weeks part-time):** Phases 0–3 + a reduced Phase 6 (security fixtures for images/AV, rate limits, logs, CI scans) + a minimal Phase 7 (README, screenshots, one-host deploy). Delivers the differentiating story — *honest, high-quality image and AV conversion with a real job system* — without the highest-risk/lowest-value parts (downloader legality, LibreOffice weight).

**Post-MVP order:** documents → downloader → accounts → S3 → hardware encoders → OCR.

---

## 20. Deliverables checklist (docs)

`README.md` (what/why, screenshots, quickstart, limits) · `docs/architecture.md` (diagrams from §5, data flow) · `docs/decisions/ADR-00x.md` · `docs/formats.md` (generated from `capabilities.yaml`) · `docs/quality-policy.md` (§10) · `docs/threat-model.md` (§12) · `docs/api.md` (+ live `/docs`) · `docs/deployment.md` (§17 + tuning formula) · `docs/testing.md` (§15) · `docs/known-limitations.md` (honest list) · `docs/third-party.md` (licences, attributions, FFmpeg build recipe) · `.env.example` · `LICENSE` (MIT for our code; third-party noted) · portfolio blurb + CV bullets **written only after features are verified** (template: "Built a self-hosted media conversion workbench (Next.js, FastAPI, FFmpeg, libvips) with a queue-based job system, verified stream-copy lossless remuxing, and an SSRF-hardened downloader; 40+ hostile-input tests in CI").

---

## 21. Decisions I need from you before implementation

| ID | Decision | Options | My recommendation |
|---|---|---|---|
| D-01 | Folder name | keep `D:\Universal toolkit` (space) · rename to `D:\omniforge` | **Rename to `D:\omniforge`** — spaces complicate Docker/WSL/CLI paths |
| D-02 | Dev environment | WSL2 Ubuntu · native Windows | **WSL2** for Linux parity |
| D-03 | Architecture | B (Next + FastAPI + workers) · A (Next only) · C (Python only) | **B** |
| D-04 | Queue | arq · Celery · RQ | **arq** |
| D-05 | Database | Postgres in compose · SQLite | **Postgres** |
| D-06 | Scope now | MVP (P0–P3 + light P6/P7) · full P0–P7 | **MVP first** |
| D-07 | Downloader | include in v1.0 · defer to v1.5 · exclude | **Defer to v1.0+, disabled by default** |
| D-08 | HEIC / AVIF / LibreOffice | all in MVP · AVIF in, HEIC decode + LO later · none | **AVIF in, HEIC decode-only, LibreOffice in v1.0** |
| D-09 | Auth | anonymous sessions · magic-link accounts | **Anonymous for MVP** |
| D-10 | Licence | MIT · AGPL-3.0 | **MIT** for our code |

---

## 22. Next prompt (start Phase 1 only after approval)

> Switch to Build mode, then run: **"Begin Phase 1 of PLAN.md. Create the monorepo foundation only: `apps/web` (Next.js 15 + TS + Tailwind + shadcn shell with dashboard route and theme), `apps/api` (FastAPI with settings, structured logging, error envelope, `/health/live`, `/health/ready`, `/api/v1/capabilities` served from `capabilities.yaml`), Alembic baseline, `infra/compose.yaml` (web, api, valkey, postgres) plus `.env.example`, and a CI workflow with ruff, mypy, pytest, eslint, tsc, and a `shell=True` guard. Do not implement uploads or conversion yet. Definition of done: `docker compose up` serves the dashboard reading `/capabilities`, `/health/ready` is green, and CI passes. Report any deviations from the plan before proceeding."**
