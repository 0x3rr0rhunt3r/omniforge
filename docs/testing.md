# Testing

## What runs today (Phase 3)

| Suite | Command | Covers |
|---|---|---|
| API unit + contract + integration | `cd apps/api && .\.venv\Scripts\python.exe -m pytest` | filenames, sniffing, plans, state machine, storage, image ops, AV probe/argv/real conversions, subprocess runner, capabilities, errors, health, uploads, jobs, worker |
| Integration only | `pytest -m integration` | real PostgreSQL (pgserver): migrations, session/CSRF, chunked upload and resume, quota/rate limits, job lifecycle, SSE, Range download, deletion, retries, sweeper, reconcile |
| Unit only | `pytest -m "not integration"` | no database required |
| Python lint / types | `ruff check .`, `ruff format --check .`, `mypy` | style plus `S` security rules; strict typing of `app/` |
| Shell guard | `python scripts/check_no_shell.py --root .` | `shell=True`, `os.system`, `child_process.exec`, `execSync` |
| Web unit | `cd apps/web && npm run test` | formatting, category summaries, components, browser API client (CSRF, credentials, error mapping, 204) |
| Web types / lint / build | `npm run typecheck`, `npm run lint`, `npm run build` | strict TS with `noUncheckedIndexedAccess`; Next.js rules; production build |
| Dependency audits | `pip-audit -r requirements.txt -r requirements-dev.txt`, `npm audit --omit=dev` | known advisories (see below) |

Last verified result: **239 Python tests pass** (unit + integration), **18 web tests pass**,
Ruff/Ruff-format/mypy/ESLint/TypeScript/Next build all exit 0, both Python requirement files
report no known vulnerabilities, and the runtime npm audit reports 0 vulnerabilities. The one
pytest warning is the benign Starlette/httpx `TestClient` deprecation notice.

### Manual browser review (local preview)

Start the stack with the commands in [Deployment](deployment.md#native-development-the-verified-path),
then open **http://localhost:3000**. Do not mix `localhost` and `127.0.0.1` between the page and
the API: the anonymous session cookie is host-scoped.

- `/` — live capability dashboard; check the API-offline panel by stopping the API.
- `/convert/image` — select a small PNG, upload, and verify the job reaches `queued` with the
  broker warning when Valkey is absent. Cancel the queued job, confirm it becomes `canceled`, then
  delete it. A transient `failed` job shows **Retry**; retrying requeues it and the broker warning
  remains honest. The UI never invents progress or a successful result.
- `/convert/audio` and `/convert/video` — upload a small generated WAV and MP4, choose a lossless
  target and confirm the job reaches `queued` with the broker warning. On this workstation, because
  no broker exists, the queued jobs were then run through the same `execute_job` function directly
  with an offline-queue stub. The browser saw `Done` and downloaded both outputs. The FLAC decode
  hash matched the WAV, and the MP4→MKV copy produced identical video and audio packet MD5s. This
  is a real conversion, but it is **not** an arq/broker flow.
- `/dev` — only with `NEXT_PUBLIC_OMNIFORGE_DEV_DASHBOARD=1` and a loopback `Host`. Refresh
  re-runs readiness and re-reads the verification snapshot. A non-loopback Host returns 404.
- `/docs` and `/health/ready` on port 8000 exercise the API directly.

Real queue transport, retries and scheduled jobs remain unverified until a real broker is available. Real conversions themselves are covered by the integration tests and the manual FFmpeg matrix.
Use [the Valkey/arq verification checklist](valkey-verification.md) when one is available.
Screenshots require a visibly focused desktop window; if unavailable, record the DOM text and
network/console results instead.

### Integration harness

`tests/integration/conftest.py` starts a disposable PostgreSQL 16 server with `pgserver` (bundled
binaries; no Docker), applies `alembic upgrade head`, truncates tables between tests, and supplies
a `RecordingQueue` in place of arq so queue calls are observable. Worker tests call
`execute_job` on the application's own event loop through `TestClient.portal`; that keeps the
process-global SQLAlchemy engine bound to one loop.

Test capabilities are written to `tmp_path` with small limits (chunk sizes, quotas, concurrency)
and passed to a fresh application instance. Production defaults are covered by the capability
tests and by end-to-end tests that use the real document.

### Test fixtures

All image fixtures are generated in memory with Pillow (`png_bytes`, `jpeg_bytes`, …). Audio and
video fixtures are generated with Python's `wave` module and the installed FFmpeg image2 encoder;
the manual matrix uses the same generated WAV/FLAC/AIFF and MP4/MOV/MKV/WebM/AVI files. No
downloaded or scraped media is used. Corrupt, truncated and wrong-container fixtures are built
byte-wise so the security tests are deterministic.

## Deliberate gaps

- **No browser E2E.** Playwright is not installed; the converter page is covered by unit tests
  for its API client and by manual verification. The API-side flow (upload → job → download) is
  covered end to end by integration tests.
- **Valkey is untested.** No broker is available on this workstation. arq enqueue/dequeue, real
  worker retries and the cron scheduler are exercised only through the `RecordingQueue` fake and
  direct calls. The queue adapter compiles and its failure path is tested (jobs stay `queued`).
- **Docker and CI have never executed.** `docker compose` and GitHub Actions are unavailable here;
  the compose file is syntax-reviewed but not run.
- **No 100 MB media load test.** Image cap is 50 MiB, audio 500 MiB and video 2 GiB. Chunking and
  resume are tested with lowered chunk sizes and small generated AV fixtures to keep runs fast.
- **No fuzzing or property tests.** Malformed image and AV handling is covered by targeted corrupt,
  truncated, wrong-container and oversized fixtures, not by a fuzzer.
- **No accessibility automation.** `vitest-axe` is not installed; the UI uses semantic elements
  and labels that are reviewed manually.
- **No real HEIC fixture.** HEIC decoding depends on the bundled libheif; tests assert the
  capability and decode-only policy, not an actual HEIC conversion.
- **FFmpeg build variance.** The verified local build has no libx264, libx265 or libvorbis. H.264
  tests use libopenh264 and Ogg output uses Opus; those fallback paths are tested, but a production
  build with libx264/libx265/libvorbis has not been exercised on this host. VP9/Opus WebM output is
  tested with the installed libvpx-vp9/libopus.

## Audits

- `pip-audit` was installed as a dev tool in `apps/api/.venv` (2.10.1) and run against both
  requirement files. Pillow 11.3.0 / pillow-heif 0.22.0 / pytest 8.4 were flagged, so the project
  moved to Pillow 12.3.0, pillow-heif 1.8.1, pytest 9.1.1 and pytest-asyncio 1.4.0. A later audit
  found 34 advisories against Pillow 12.3.0, so the runtime floor is now Pillow 13.0.0; both
  requirement files audit clean with that version.
- `npm audit --omit=dev` is clean. The full audit still reports five high-severity advisories in
  the ESLint toolchain (`@next/eslint-plugin-next` → `fast-glob` → `micromatch` → `braces@3.0.3`,
  GHSA-vfj7-8cjw-p6xm). No patched `braces` release exists and the suggested "fix" downgrades
  `eslint-config-next` to 14.x, which is incompatible with Next 16 and ESLint 9. This is
  development-only tooling; no runtime dependency is affected.

## Reproducing a failure

Every API error response includes a `trace_id`, echoed in the `X-Trace-Id` header and in
structured logs. Quote it when reporting an issue — never raw converter output.
