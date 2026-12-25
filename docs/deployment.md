# Deployment and development environment

## Verified workstation state (Phase 3)

| Tool | State |
|---|---|
| Python | 3.12 (`py -3.12`), virtualenv at `apps/api/.venv` |
| Node.js | 26.3.1, npm 11 (`npm.ps1` is blocked; use `C:\Program Files\nodejs\npm.cmd`) |
| PostgreSQL | not installed system-wide; the test suite and `scripts/dev_pg.py` use a bundled PostgreSQL 16 binary via `pgserver` |
| FFmpeg / ffprobe | 8.0.1 local build (with libopenh264/libvpx-vp9/libopus; no libx264/libx265/libvorbis) |
| Valkey / Redis | **not available** (no Docker, WSL or native Windows build), so the queue transport is untested end to end |
| Docker / Compose | not installed; `infra/compose.yaml` is validated by CI only |
| Git | not installed; the working tree is not under version control |
| Free space | `D:` ~62 GiB at the end of the preview task |

All project data — virtualenv, npm cache, pip cache, temp files, uploads and outputs — lives on
`D:`. The documented `D:\dev-cache\{pip,npm,tmp}` directories are the intended caches:

```powershell
$env:PIP_CACHE_DIR = "D:\dev-cache\pip"
$env:npm_config_cache = "D:\dev-cache\npm"
$env:TMP = "D:\dev-cache\tmp"; $env:TEMP = "D:\dev-cache\tmp"
```

No system software was installed and no Windows execution-policy setting was changed for this
project.

## Native development (the verified path)

The API needs PostgreSQL 16. Point `OMNIFORGE_DATABASE_URL` at a database and apply migrations.
If no system PostgreSQL is available, the optional `pgserver` wheel can run a real local instance
with data on `D:` (development only):

```powershell
# Terminal 1, from the repository root; keep it running
$env:TMP = "D:\dev-cache\tmp"; $env:TEMP = $env:TMP
& "apps\api\.venv\Scripts\python.exe" scripts\dev_pg.py
```

`scripts/dev_pg.py` prints the connection URI and writes `var\dev-pg-uri.txt`. In terminal 2:

```powershell
cd D:\Universal toolkit
$pg = (Get-Content ".\var\dev-pg-uri.txt" -Raw).Trim()
$env:OMNIFORGE_DATABASE_URL = $pg.Replace("postgresql://", "postgresql+asyncpg://")
$env:OMNIFORGE_STORAGE_ROOT = "$PWD\var\storage"
$env:OMNIFORGE_CORS_ORIGINS = "http://localhost:3000"
$env:OMNIFORGE_FFMPEG_PATH = "C:\path\to\ffmpeg\bin\ffmpeg.exe"
$env:OMNIFORGE_FFPROBE_PATH = "C:\path\to\ffmpeg\bin\ffprobe.exe"
$env:OMNIFORGE_FFMPEG_H264_ENCODER = "libopenh264"
cd apps\api
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The API refuses to start if `capabilities.yaml` advertises a Pillow format that the installed
Pillow build cannot implement, so a broken image stack fails loudly at boot.

Run the worker in a second shell (needs Valkey; without it the worker cannot connect and API jobs
remain `queued` with a warning):

```powershell
cd apps\api
.\.venv\Scripts\python.exe -m arq app.worker.main.WorkerSettings
```

The web app runs on the host:

```powershell
cd apps\web
$env:NEXT_PUBLIC_API_BASE_URL = "http://localhost:8000"
$env:API_BASE_URL = "http://localhost:8000"
$env:NEXT_PUBLIC_OMNIFORGE_DEV_DASHBOARD = "1"  # optional local /dev page
& "C:\Program Files\nodejs\npm.cmd" install
& "C:\Program Files\nodejs\npm.cmd" run dev -- --hostname 127.0.0.1 --port 3000
```

Open `http://localhost:3000`, not `127.0.0.1`: the API session cookie is host-scoped, so a page on
`127.0.0.1` calling an API on `localhost` is cross-site and uploads fail with `Upload not found`.
Both processes bind loopback only.

`/dev` is opt-in via `NEXT_PUBLIC_OMNIFORGE_DEV_DASHBOARD=1`. It is disabled in production and for
non-loopback `Host` headers, and exposes no write endpoint. Its refresh button re-runs readiness
and re-reads `apps/web/data/dev-verification.json`; it does not run tests.

Environment variables are read from the repository-root `.env`; copy `.env.example` and edit it.
The explicit exports above are enough for the preview and leave no secret in the tree.

### Tests without a system PostgreSQL

`apps/api/tests/integration/conftest.py` starts a disposable PostgreSQL server with `pgserver`
(bundled binaries, no Docker). Its data directory is created under the pytest `tmp_path`, which is
on `D:` because `TMP`/`TEMP` are redirected there. The server is stopped in a session-scoped
finalizer. Integration tests are marked `integration` and skip if `pgserver` is unavailable.

## Compose stack (not executed here)

```bash
cp .env.example .env
docker compose -f infra/compose.yaml up --build -d
docker compose -f infra/compose.yaml exec api alembic upgrade head
docker compose -f infra/compose.yaml ps
```

Development override (API reload + bind mount; web on the host):

```bash
docker compose -f infra/compose.yaml -f infra/compose.override.dev.yaml up --build
cd apps/web && npm run dev
```

### Services

| Service | Port (loopback) | Health check |
|---|---|---|
| `web` | 3000 | `wget --spider http://127.0.0.1:3000/` |
| `api` | 8000 | `GET /health/live` |
| `worker` | — | no HTTP endpoint; arq logs and job rows are the signal |
| `postgres` | 5432 | `pg_isready` |
| `valkey` | 6379 | `valkey-cli ping` |

All published ports bind to `127.0.0.1`. Nothing is exposed publicly without a reverse proxy.

The API and worker share the `storage-data` volume, so output written by the worker is readable by
the API. The worker runs the same image as the API, with `arq app.worker.main.WorkerSettings` as
its command.

## Environment variables

Every API setting is prefixed `OMNIFORGE_`; `.env.example` is the authoritative reference.

| Variable | Default | Purpose |
|---|---|---|
| `OMNIFORGE_ENVIRONMENT` | `dev` | `dev` / `test` / `prod` |
| `OMNIFORGE_LOG_FORMAT` | `console` | `json` in containers |
| `OMNIFORGE_DATABASE_URL` | local Postgres | asyncpg URL; Alembic reuses it |
| `OMNIFORGE_REDIS_URL` | `redis://localhost:6379/0` | Valkey/Redis for arq |
| `OMNIFORGE_STORAGE_ROOT` | `./var/storage` | uploads, parts, work files and outputs |
| `OMNIFORGE_CORS_ORIGINS` | `http://localhost:3000` | comma-separated browser allowlist |
| `OMNIFORGE_READINESS_REQUIRE_DB` | `true` | `false` for UI-only work |
| `OMNIFORGE_MIN_FREE_DISK_GIB` | `5` | readiness degrades below this |
| `OMNIFORGE_SESSION_TTL_SECONDS` | `2592000` | anonymous session lifetime (30 days) |
| `OMNIFORGE_COOKIE_SECURE` | env-dependent | forced `true`/`false`; defaults to true in `prod` |
| `OMNIFORGE_UPLOAD_TTL_SECONDS` | `3600` | incomplete-upload sweep age |
| `OMNIFORGE_WORKER_CONCURRENCY` | `2` | arq `max_jobs` per worker process |
| `OMNIFORGE_CONVERTER_TIMEOUT_GRACE_SECONDS` | `10` | parent grace after the child timeout |
| `OMNIFORGE_FFMPEG_PATH` | `ffmpeg` | FFmpeg executable; if missing, audio/video categories are disabled |
| `OMNIFORGE_FFPROBE_PATH` | `ffprobe` | ffprobe executable; probed on upload and output |
| `OMNIFORGE_FFPROBE_TIMEOUT_SECONDS` | `30` | ffprobe hard timeout |
| `OMNIFORGE_FFMPEG_H264_ENCODER` | `libx264` | H.264 encoder name; allowlist accepts libx264, libx265, libopenh264 |
| `OMNIFORGE_DOWNLOADER_ENABLED` | `false` | must stay false until the downloader phase |
| `API_BASE_URL` | `http://localhost:8000` | web server-side fetches |
| `NEXT_PUBLIC_API_BASE_URL` | `http://localhost:8000` | **build-time** browser API URL |
| `NEXT_PUBLIC_OMNIFORGE_DEV_DASHBOARD` | `0` | opt in to the local `/dev` page and nav link; still loopback/dev only |

### Cookies across sites

Local development uses `localhost:3000` and `localhost:8000`. Those are the same site, so the
`SameSite=Lax` session cookie is sent on the browser's cross-origin API calls (CORS is still
required and configured).

If the web app and API are deployed on different registrable domains, set
`OMNIFORGE_COOKIE_SECURE=true`, serve both over HTTPS, and terminate TLS in front of the API.
`SameSite=None` is not configurable in this release; put both under one site (for example
`app.example.com` and `api.example.com`) and set `OMNIFORGE_CORS_ORIGINS` accordingly.

## Production shape

One VPS (4 vCPU / 8 GB is realistic for a demo), Caddy or nginx for TLS and request-body limits,
PostgreSQL backed up nightly, output TTL 24 h.

* Put `OMNIFORGE_STORAGE_ROOT` on a data volume with room for at least the session quota
  (5 GiB per session by default) times the expected number of concurrent sessions.
* Set the proxy's body limit above `chunk_size_bytes` (8 MiB) and at least the largest upload
  (image 50 MiB, audio 500 MiB, video 2 GiB), otherwise chunks fail before the API sees them.
* Run at least one API process and one worker process. The sweeper and reconciler are arq cron
  jobs inside the worker; both run every 10 minutes, staggered five minutes apart.
* Image work is CPU-bound. `OMNIFORGE_WORKER_CONCURRENCY` controls parallel jobs per worker;
  each job spawns one child converter process, so leave memory and CPU headroom.
* The image path does not need FFmpeg. Audio/video needs a real FFmpeg/ffprobe install in the API
  and worker containers, with an encoder that matches `OMNIFORGE_FFMPEG_H264_ENCODER`. The verified
  local build uses libopenh264 (H.264) and Ogg Opus; a production build may use libx264/libx265 and
  libvorbis. Never point these settings at an unverified binary.
* Video work is memory- and CPU-heavy. Set the duration cap and worker concurrency with the host's
  CPU/RAM in mind; a single 2 GiB upload can run for the full video timeout.

## Readiness semantics

- `200 ready` — every critical and optional dependency is healthy.
- `200 degraded` — critical checks pass; an optional dependency (FFmpeg, or the broker when
  Valkey is down) is missing. The UI still works and image conversions can still run if the queue
  is reachable.
- `503 not_ready` — a critical dependency failed (database when required, storage, capabilities).

`/health/live` never touches dependencies and is the correct container health check.

A missing broker is deliberately **not** critical: the API accepts jobs and stores them as
`queued`, returns a warning, and the reconciler re-enqueues them when Valkey returns.
