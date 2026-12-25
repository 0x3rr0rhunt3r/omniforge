# Closing the Valkey/arq verification gap

Phase 3 has working PostgreSQL-backed image, audio and video pipelines, but the real queue
transport cannot be exercised on this workstation because no Valkey/Redis-compatible broker is
installed. Do **not** substitute SQLite, an in-process queue or a downloaded binary for
verification: those would hide the failure modes the queue contract exists to catch.

This checklist is for a machine where a real broker is already available.

## 1. Point the API and worker at the same broker

Use a loopback broker for local work:

```powershell
$env:OMNIFORGE_REDIS_URL = "redis://127.0.0.1:6379/0"
```

Start the API with the same database and storage settings used for the PostgreSQL preview, then
start one worker in another shell:

```powershell
cd apps\api
.\.venv\Scripts\python.exe -m arq app.worker.main.WorkerSettings
```

`GET /health/ready` should change the `broker` check from `Degraded` to `OK`. The worker must use
the same `OMNIFORGE_DATABASE_URL` and `OMNIFORGE_STORAGE_ROOT` as the API.

## 2. Record the baseline

Before uploading, record:

- readiness output, including the broker check;
- API uptime/version;
- worker startup log (no connection errors);
- `GET /api/v1/capabilities` version and image limits.

## 3. Exercise the real lifecycle

Open `http://localhost:3000/convert/image` (not `127.0.0.1` while the API is on `localhost`) and:

1. Upload a small PNG and choose WebP.
2. Confirm the job moves `queued -> validating -> running -> verifying -> succeeded`.
3. Download the output and confirm the bytes are a valid WebP with the expected dimensions.
4. Confirm progress is derived from worker events, not a client-side timer.
5. Upload again, cancel while `running`, and confirm the worker stops at a phase boundary. The job
   must end `canceled`, not `succeeded`.
6. Trigger a transient worker failure in a disposable test environment (for example, stop the
   worker mid-run or use the existing retry integration fixture), then use **Retry** in the UI and
   confirm the job returns to `queued` and eventually succeeds.
7. Wait for or invoke the sweeper/reconcile cron. Confirm expired uploads/assets/outputs are
   removed and stale queued jobs are re-enqueued at most within the configured retry budget.

## 4. Acceptance checklist

- [ ] `/health/ready` reports `broker: ok`.
- [ ] One worker consumes one job and no duplicate output is produced.
- [ ] Progress and final state come from the API/worker, not invented UI values.
- [ ] Cancel during `running` kills the child process and reaches `canceled`.
- [ ] Retry of a transient failure reaches `succeeded`.
- [ ] Non-transient failures are not retried automatically.
- [ ] Sweeper removes expired files; reconciler re-enqueues eligible queued jobs.
- [ ] Logs include job id and trace id, and contain no secrets or absolute user paths.
- [ ] The queue-outage path still leaves jobs `queued` with an honest warning.

## 5. What to record

Append the commands, timestamps and results to
`apps/web/data/dev-verification.json`, then open `/dev` and press **Refresh status**. Update
`docs/testing.md` if the test counts or manual-review steps change.

This checklist covers the queue contract shared by image, audio and video jobs. The image flow is
the smallest smoke test; repeat step 3 on `/convert/audio` and `/convert/video` when validating
FFmpeg work through the real broker. Documents, archives and the downloader are outside this
checklist.
