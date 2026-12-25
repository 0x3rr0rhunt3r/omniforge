/**
 * Curated development inventory for the local-only /dev dashboard.
 *
 * This is intentionally hand-owned: it describes the repository, not a live
 * protocol. Live service state comes from the API readiness endpoint. Paths are
 * repository-relative and are only rendered when the dashboard's local-only
 * guard passes.
 */

export type FeatureState =
  | "implemented"
  | "partial"
  | "blocked"
  | "not-implemented"
  | "unverified";

export interface DevFeature {
  id: string;
  name: string;
  state: FeatureState;
  summary: string;
  route?: string;
  endpoints?: string[];
  files: string[];
  evidence?: string[];
}

export interface DevLimitation {
  id: string;
  title: string;
  detail: string;
  kind: "infrastructure" | "security" | "scope" | "verification";
}

export const FEATURES: DevFeature[] = [
  {
    id: "dashboard",
    name: "Capability dashboard",
    state: "implemented",
    summary:
      "The home page reads capabilities from the API at request time and shows formats, conversion paths, limits and unavailable categories. It reports an offline API instead of inventing data.",
    route: "/",
    endpoints: ["GET /api/v1/capabilities"],
    files: [
      "apps/web/app/page.tsx",
      "apps/web/components/dashboard/capability-summary.tsx",
      "apps/web/components/dashboard/quick-actions.tsx",
      "apps/web/lib/api.ts",
    ],
    evidence: ["Web unit tests", "Typecheck", "Manual browser check"],
  },
  {
    id: "uploads",
    name: "Chunked uploads and resume",
    state: "implemented",
    summary:
      "Uploads are reserved, split into server-advertised chunks, assembled and validated from the bytes. Resume state is derived from the parts on disk. Quota, hourly upload and size limits are enforced.",
    route: "/convert/image",
    endpoints: [
      "POST /api/v1/uploads/init",
      "PUT /api/v1/uploads/{upload_id}/parts/{index}",
      "GET /api/v1/uploads/{upload_id}",
      "POST /api/v1/uploads/{upload_id}/complete",
    ],
    files: [
      "apps/api/app/api/uploads.py",
      "apps/api/app/storage/local.py",
      "apps/api/app/media/sniff.py",
      "apps/web/lib/api-client.ts",
    ],
    evidence: ["22 upload API integration tests", "Corrupt/oversized/path-traversal fixtures"],
  },
  {
    id: "image-engine",
    name: "Image conversion engine",
    state: "implemented",
    summary:
      "Pillow converts the eight advertised encode targets; HEIC is decode-only. The worker runs the converter as an argv-only child process, then verifies the output format and dimensions.",
    endpoints: ["Worker task: arq convert_image_job"],
    files: [
      "apps/api/app/media/image_ops.py",
      "apps/api/app/media/convert_cli.py",
      "apps/api/app/media/runner.py",
      "apps/api/capabilities.yaml",
    ],
    evidence: ["Image ops and runner unit tests", "All-target integration tests"],
  },
  {
    id: "av-engine",
    name: "Audio/video conversion engine",
    state: "implemented",
    summary:
      "FFmpeg and ffprobe convert the advertised audio/video formats through argv-only subprocesses. The worker re-derives the plan, streams live progress into job events, verifies stream types, duration and codecs, and checks PCM hashes for lossless audio. The local build uses libopenh264 and Ogg Opus because it has no libx264/libx265/libvorbis.",
    endpoints: ["Worker task: arq convert_image_job (AV dispatcher)"],
    files: [
      "apps/api/app/media/av_options.py",
      "apps/api/app/media/av_probe.py",
      "apps/api/app/media/av_runner.py",
      "apps/api/app/media/runner.py",
      "apps/api/app/api/uploads.py",
      "apps/api/app/worker/main.py",
    ],
    evidence: [
      "10 AV unit/real-conversion tests",
      "Audio and video worker integration tests against real PostgreSQL and FFmpeg",
      "Manual matrix: WAV/FLAC/AIFF, MP3/M4A/OGG/Opus, MP4/MOV/MKV/WebM/AVI",
      "Browser uploads downloaded and verified with ffprobe/PCM hashes after direct execute_job",
    ],
  },
  {
    id: "image-ui",
    name: "Image converter UI",
    state: "partial",
    summary:
      "The page supports file selection, drag-and-drop, chunk progress, resume, presets, metadata retention, job polling, retry, downloads and deletion. Real conversion still needs a broker and worker; without them a job correctly stays queued.",
    route: "/convert/image",
    endpoints: [
      "GET /api/v1/capabilities",
      "POST /api/v1/jobs",
      "GET /api/v1/jobs/{job_id}",
      "GET /api/v1/jobs/{job_id}/download",
    ],
    files: [
      "apps/web/app/convert/image/page.tsx",
      "apps/web/lib/api-client.ts",
      "apps/web/lib/types.ts",
    ],
    evidence: [
      "Web unit tests",
      "Manual browser check with a real upload, retry, cancel and delete",
    ],
  },
  {
    id: "av-ui",
    name: "Audio and video converter UI",
    state: "partial",
    summary:
      "The audio/video pages use the same chunked upload and session controls as the image page, show capability-driven targets and warnings, and poll live FFmpeg progress. A queued job stays visibly queued when no broker is running.",
    route: "/convert/audio, /convert/video",
    endpoints: [
      "GET /api/v1/capabilities",
      "POST /api/v1/jobs",
      "GET /api/v1/jobs/{job_id}",
      "GET /api/v1/jobs/{job_id}/download",
    ],
    files: [
      "apps/web/components/convert/media-converter.tsx",
      "apps/web/app/convert/audio/page.tsx",
      "apps/web/app/convert/video/page.tsx",
      "apps/web/lib/types.ts",
    ],
    evidence: ["Typecheck", "ESLint", "Production build", "QuickActions link tests"],
  },
  {
    id: "job-lifecycle",
    name: "Job lifecycle and controls",
    state: "implemented",
    summary:
      "The API implements cancel, retry, delete and an event log. The converter UI exposes download, delete, cancel and retry for failed jobs. Retrying a non-transient failure is rejected by the API with a clear message.",
    endpoints: [
      "POST /api/v1/jobs/{job_id}/cancel",
      "POST /api/v1/jobs/{job_id}/retry",
      "DELETE /api/v1/jobs/{job_id}",
      "GET /api/v1/jobs/{job_id}/events",
    ],
    files: [
      "apps/api/app/api/jobs.py",
      "apps/api/app/domain/state.py",
      "apps/web/app/convert/image/page.tsx",
      "apps/web/components/convert/media-converter.tsx",
    ],
    evidence: [
      "28 jobs API integration tests",
      "State-machine unit tests",
      "Manual browser retry check",
    ],
  },
  {
    id: "progress",
    name: "Progress delivery",
    state: "implemented",
    summary:
      "The API exposes a tested server-sent event stream. Image jobs move from validation to a final result; AV jobs also persist throttled FFmpeg percentages as job events. The browser deliberately polls every 1.5 seconds because a final state still needs a fetch and polling survives buffering proxies.",
    endpoints: ["GET /api/v1/jobs/stream", "GET /api/v1/jobs/{job_id}"],
    files: [
      "apps/api/app/api/jobs.py",
      "apps/api/app/worker/main.py",
      "apps/api/app/media/av_runner.py",
      "apps/web/app/convert/image/page.tsx",
      "apps/web/components/convert/media-converter.tsx",
    ],
    evidence: ["SSE integration test", "AV progress writer", "Manual polling check"],
  },
  {
    id: "metadata",
    name: "Metadata and size reporting",
    state: "implemented",
    summary:
      "Plans warn about metadata stripping, ICC retention, alpha flattening, animation loss, EXIF rotation and ICO downscaling. Results report input/output sizes and the losslessness actually achieved.",
    files: [
      "apps/api/app/domain/plans.py",
      "apps/api/app/media/image_ops.py",
      "apps/web/app/convert/image/page.tsx",
    ],
    evidence: ["Plan unit tests", "Conversion integration tests"],
  },
  {
    id: "sweeper",
    name: "Sweeper and reconciler",
    state: "unverified",
    summary:
      "Expiry sweeping and queued-job reconciliation are implemented as arq cron jobs and their functions are tested. The cron scheduler itself has never run because no broker is available on this host.",
    files: ["apps/api/app/worker/main.py"],
    evidence: ["Sweeper/reconcile integration tests with a recording queue", "Cron schedule unexecuted"],
  },
  {
    id: "queue",
    name: "Real arq/Valkey transport",
    state: "blocked",
    summary:
      "The queue adapter, deterministic job ids, retry rules and reconcile logic exist, but no Valkey/Redis-compatible server is installed. Real enqueue/dequeue, worker execution and scheduled jobs are unverified.",
    files: [
      "apps/api/app/queue/arq_queue.py",
      "apps/api/app/worker/main.py",
      "apps/api/app/queue/base.py",
    ],
    evidence: ["RecordingQueue fake in integration tests only"],
  },
  {
    id: "dev-dashboard",
    name: "Local development status page",
    state: "implemented",
    summary:
      "This page combines live readiness, a feature inventory, recorded verification evidence, limitations and source-file pointers. It is disabled in production and only renders for loopback hosts when explicitly enabled.",
    route: "/dev",
    endpoints: ["GET /health/ready", "GET /api/v1/capabilities"],
    files: [
      "apps/web/app/dev/page.tsx",
      "apps/web/app/dev/refresh-button.tsx",
      "apps/web/lib/dev-inventory.ts",
      "apps/web/data/dev-verification.json",
    ],
    evidence: ["Typecheck", "Lint", "Manual browser check"],
  },
  {
    id: "unavailable-categories",
    name: "Documents and archives",
    state: "not-implemented",
    summary:
      "Document and archive categories are declared with available: false and an explicit reason. The API rejects them; no LibreOffice, Pandoc, OCR or libarchive pipeline is present. Audio and video are implemented in Phase 3.",
    files: ["apps/api/capabilities.yaml", "apps/api/app/domain/plans.py"],
    evidence: ["Capability tests assert the disabled state"],
  },
  {
    id: "auth",
    name: "Accounts and isolation",
    state: "not-implemented",
    summary:
      "Access is an anonymous, cookie-scoped session. There is no login, sharing, role model or multi-tenant isolation; do not expose this build as a shared service.",
    files: ["apps/api/app/api/session.py", "apps/api/app/api/deps.py"],
    evidence: ["IDOR and CSRF tests protect the session boundary, not user accounts"],
  },
  {
    id: "downloader",
    name: "URL downloader",
    state: "not-implemented",
    summary:
      "The downloader is explicitly disabled. No SSRF-hardened fetch pipeline is part of Phase 3.",
    files: ["apps/api/capabilities.yaml", "docs/decisions/ADR-004-downloader-deferred.md"],
  },
  {
    id: "deployment",
    name: "Docker, CI and production verification",
    state: "unverified",
    summary:
      "Compose, Dockerfiles and the GitHub Actions workflow are written and syntax-reviewed. Docker/Compose and Git are absent here, so none of them has executed.",
    files: [
      "infra/compose.yaml",
      "infra/docker/api.Dockerfile",
      "infra/docker/web.Dockerfile",
      ".github/workflows/ci.yml",
    ],
    evidence: ["YAML parse only"],
  },
];

export const LIMITATIONS: DevLimitation[] = [
  {
    id: "broker",
    title: "No Valkey/Redis on this workstation",
    detail:
      "Jobs submitted without a broker stay queued with a warning. The reconciler can re-enqueue them once a broker is reachable. Real arq transport and cron execution remain unverified.",
    kind: "infrastructure",
  },
  {
    id: "anonymous",
    title: "Anonymous sessions, no accounts",
    detail:
      "A cookie is the only credential. There is no login, sharing, role model or multi-tenant isolation. Clearing cookies loses the session and its jobs.",
    kind: "security",
  },
  {
    id: "sandbox",
    title: "Converter isolation is not an OS sandbox",
    detail:
      "The child process has an allowlisted environment, argv-only flags, a hard timeout and an output check, but runs as the worker user. A decoder exploit would not be contained by an OS boundary.",
    kind: "security",
  },
  {
    id: "malware",
    title: "No malware scanning",
    detail:
      "Uploaded images and media are decoded, not scanned for malware. Treat the worker as untrusted-input processing.",
    kind: "security",
  },
  {
    id: "storage",
    title: "Local, unencrypted storage",
    detail:
      "Outputs live on local disk under var/storage. There is no object store, encryption at rest or backup policy in this phase.",
    kind: "scope",
  },
  {
    id: "cookies",
    title: "Cookie scope assumes one site",
    detail:
      "Development works because localhost:3000 and localhost:8000 are the same site. Production on separate registrable domains needs SameSite=None; Secure, which is not configurable here.",
    kind: "security",
  },
  {
    id: "browser-e2e",
    title: "No Playwright or browser E2E suite",
    detail:
      "Pages are covered by unit tests and manual checks. There is no automated browser regression suite.",
    kind: "verification",
  },
  {
    id: "ffmpeg-encoders",
    title: "Local FFmpeg build has no libx264/libx265/libvorbis",
    detail:
      "The verified FFmpeg 8.0.1 build uses libopenh264 for H.264 and Opus for Ogg. Capabilities remain honest: Ogg is labelled OGG (Opus), and H.264 output is available through libopenh264. Production should install an FFmpeg build with the intended codecs and set OMNIFORGE_FFMPEG_H264_ENCODER accordingly.",
    kind: "infrastructure",
  },
  {
    id: "av-limits",
    title: "No 100 MB media upload or browser E2E run",
    detail:
      "Audio is capped at 500 MiB and video at 2 GiB, with a 3-hour video duration limit. Tests use small generated fixtures; a 100 MB upload and Playwright flow have not been run.",
    kind: "verification",
  },
  {
    id: "untested-media",
    title: "No real HEIC fixture",
    detail:
      "HEIC is decode-only and tested at the policy level. Image chunking and resume use reduced chunks in tests.",
    kind: "verification",
  },
  {
    id: "npm-audit",
    title: "Development-only npm advisories",
    detail:
      "The full audit reports five high advisories in the ESLint chain (braces via micromatch/fast-glob). No patched release exists; npm audit --omit=dev is clean.",
    kind: "verification",
  },
];
