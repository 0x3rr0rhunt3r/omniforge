# OmniForge

An open-source, self-hosted web workbench for converting, inspecting, and compressing media files — built around one rule: **never claim more quality than the processing method actually preserved.**

OmniForge converts **images, audio, and video** directly in the browser with no user accounts, mobile-friendly responsive controls, automatic file expiration, and strict defense-in-depth security.

---

## Features

| Area | Status | Details |
|---|---|---|
| **Image conversion** | Live | PNG, JPEG, WebP, AVIF, TIFF, GIF, BMP, ICO; **HEIC/HEIF decode-only** (e.g., HEIC → JPEG/PNG/WebP) |
| **Audio conversion** | Live | MP3, WAV, FLAC, M4A/AAC, OGG (Opus), Opus, AIFF; lossless paths are PCM-hash verified |
| **Video conversion** | Live | MP4, MOV, MKV, WebM, AVI; stream copy (remux) where safe, otherwise H.264/VP9/MPEG-4 |
| **Honest quality planning** | Live | Single-source [`capabilities.yaml`](apps/api/capabilities.yaml) reports `lossless`, `copy`, `no_additional_loss`, `lossy`, or `destructive` before running |
| **Chunked resumable uploads** | Live | Init/status/part/complete flow with resume, magic-byte sniffing, full decode check, and cleanup on rejection |
| **Mobile-first Web UI** | Live | Responsive desktop + phone UI with thumb-friendly mobile nav, 44px touch targets, and `/privacy` retention & terms page |
| **Automatic disk cleanup** | Live | Scheduled TTL sweeper removes expired uploads (1h), expired assets/outputs (24h), and orphaned `work/` + `.tmp` files |
| **Documents, archives, downloader** | Planned | Deliberately disabled (`available: false`) in Phase 3; see [Known limitations](docs/known-limitations.md) |

---

## Architecture

```text
Browser (Desktop / Mobile)
   │  HTTPS (same-origin via Caddy in production)
   ▼
Caddy Reverse Proxy (infra/Caddyfile)
   ├── /*       ──> Next.js 16 (apps/web)
   └── /api/*   ──> FastAPI (apps/api)
                       ├──> PostgreSQL 16       (sessions, uploads, jobs, events)
                       ├──> Valkey / Redis      (arq job queue + multi-worker IP rate limits)
                       ├──> Local Storage       (extensionless UUID blobs, atomic writes)
                       └──> arq Worker          (isolated child Pillow & FFmpeg/ffprobe processes)
```

- **Frontend (`apps/web`)** — Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS v4.
- **API (`apps/api`)** — FastAPI, Pydantic v2, SQLAlchemy 2 (async), Alembic.
- **Capability Contract (`apps/api/capabilities.yaml`)** — Drives API validation, worker argv, losslessness classifications, and UI selectors.
- **Worker (`apps/api/app/worker/main.py`)** — `arq` worker that spawns isolated converter child processes (Pillow/`pillow-heif` and FFmpeg/`ffprobe`) with argv-only execution, hard timeouts, cancellation polling, output verification, and scheduled TTL/orphan cleanup.

Full architecture plan: [PLAN.md](PLAN.md).

---

## Key Security Features

- **Content-verified uploads:** Files are identified by magic bytes and fully decoded before job creation — never trusted by filename or client MIME type.
- **Safe storage isolation:** Blobs are stored under UUID-generated, extensionless keys with path-traversal rejection, prefix-guarded deletes, and atomic writes (`os.replace`).
- **No-shell subprocess execution:** Pillow and FFmpeg/ffprobe run as isolated child processes with argv-only flags, an allowlisted environment, and hard timeouts. [`scripts/check_no_shell.py`](scripts/check_no_shell.py) enforces zero `shell=True`, `os.system`, or `child_process.exec` calls.
- **Session & CSRF protection:** Anonymous `HttpOnly` + `SameSite=Lax` (`Secure` in production) session cookies paired with double-submit `X-CSRF-Token` validation and strict `Origin` allowlist checks.
- **Multi-worker rate limiting & quotas:** Valkey/Redis-backed atomic Lua sliding-window per-IP rate limiting (with trusted-proxy CIDR extraction and safe in-memory fallback) alongside per-session PostgreSQL upload, job, and storage quotas.
- **Hardened HTTP headers & production gates:** CSP, HSTS, `Cross-Origin-Opener-Policy: same-origin`, `Permissions-Policy`, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, and `Content-Disposition: attachment` on downloads. In `prod`, `/docs`, `/openapi.json`, and `/dev` are disabled and the API refuses to boot with default development database credentials.
- **Automated disk safety & privacy:** Metadata (EXIF/GPS, container tags) is stripped by default unless opted in. Expired uploads, outputs, and orphaned temp/work files are swept automatically, and users can delete jobs immediately.
- **Structured, redacted logging:** JSON logs with an explicit field allowlist (`trace_id`, `job_id`, `code`, `exc_type`, `attempts`, `worker_id`) that drops PII/secrets and omits stack traces in production.
- **Container hardening:** Production Compose runs `api`, `worker`, and `web` with `read_only: true`, `cap_drop: ALL`, `no-new-privileges: true`, and hard memory/CPU/PID limits.

---

## Quickstart

### 1. Local Docker Setup (Recommended)

Requires Docker and Docker Compose v2.

```bash
cp .env.example .env
docker compose -f infra/compose.yaml up --build -d
docker compose -f infra/compose.yaml exec api alembic upgrade head
```

Open **http://localhost:3000** (use `localhost`, not `127.0.0.1`, so browser session cookies match the API host):

- Dashboard: `http://localhost:3000`
- Image converter: `http://localhost:3000/convert/image`
- Audio converter: `http://localhost:3000/convert/audio`
- Video converter: `http://localhost:3000/convert/video`
- Privacy & terms: `http://localhost:3000/privacy`
- API docs (dev only): `http://localhost:8000/docs`
- Readiness check: `http://localhost:8000/health/ready`

### 2. Public Website Production Deployment (HTTPS)

OmniForge ships with a single-origin production overlay ([`infra/compose.prod.yaml`](infra/compose.prod.yaml) + [`infra/Caddyfile`](infra/Caddyfile)) featuring automatic Let's Encrypt HTTPS, mobile-safe same-origin `/api/*` cookies, Redis-backed per-IP rate limiting, internal-only service ports, and container RAM/CPU/PID caps.

```bash
cp .env.prod.example .env
# Edit .env: set OMNIFORGE_DOMAIN and generate strong POSTGRES_PASSWORD / OMNIFORGE_IP_HASH_SALT
docker compose -f infra/compose.yaml -f infra/compose.prod.yaml up -d --build
docker compose -f infra/compose.yaml -f infra/compose.prod.yaml exec api alembic upgrade head
```

See the full step-by-step production guide in **[docs/deploy-public-web.md](docs/deploy-public-web.md)**.

### 3. Native Local Development (Without Docker)

1. Start PostgreSQL 16 (or use the optional local helper `python scripts/dev_pg.py`, which writes a local URI to `var/dev-pg-uri.txt`).
2. Configure `.env` from `.env.example` (set `OMNIFORGE_DATABASE_URL`, `OMNIFORGE_STORAGE_ROOT`, and optionally `OMNIFORGE_FFMPEG_PATH` / `OMNIFORGE_FFPROBE_PATH`).
3. Run migrations and start the API:
   ```bash
   cd apps/api
   alembic upgrade head
   uvicorn app.main:app --host 127.0.0.1 --port 8000
   ```
4. Start the worker (requires Valkey/Redis at `OMNIFORGE_REDIS_URL`):
   ```bash
   cd apps/api
   arq app.worker.main.WorkerSettings
   ```
5. Start the Next.js frontend:
   ```bash
   cd apps/web
   npm install
   npm run dev -- --hostname 127.0.0.1 --port 3000
   ```

Additional local development details: [docs/deployment.md](docs/deployment.md).

---

## Verification

```bash
# Backend (from apps/api)
pytest
ruff check .
ruff format --check .
mypy
pip-audit -r requirements.txt

# Frontend (from apps/web)
npm run typegen
npm run lint
npm run typecheck
npm run test
npm run build
npm audit --omit=dev

# Repository security guard (from repo root)
python scripts/check_no_shell.py --root .
```

---

## Repository Layout

```text
apps/api/          FastAPI API, capabilities.yaml, Alembic migrations, arq worker, tests
apps/web/          Next.js 16 responsive web UI, converter pages, /privacy, tests
infra/             Dockerfiles, compose.yaml, compose.prod.yaml, Caddyfile
scripts/           No-shell CI guard, local disposable PostgreSQL helper
docs/              Public deploy guide, deployment reference, limitations, ADRs, licences
.env.example       Local development environment template
.env.prod.example  Public production environment template
```

---

## License

MIT License for OmniForge's original source code — see [LICENSE](LICENSE). Third-party codecs and media tools (Pillow/`pillow-heif`, FFmpeg, etc.) keep their own licenses; see [docs/third-party.md](docs/third-party.md) before redistributing binaries or container images.
