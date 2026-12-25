# Known limitations

Honest list of what this build does **not** do. Every item is a deliberate scope decision or a
verified environmental gap, not an oversight.

## Phase 3 (current)

### Scope

- **Images, audio and video.** Documents, archives and the downloader remain declared with
  `available: false` and a reason; the API rejects them. There is no LibreOffice, Pandoc, OCR,
  libarchive or downloader integration.
- **Audio formats:** MP3, WAV, FLAC, M4A/AAC, OGG (Opus), Opus and AIFF. **Video formats:** MP4,
  MOV, MKV, WebM and AVI. FFmpeg and ffprobe are required; if they are absent, the API disables
  both categories at runtime instead of advertising unusable conversions.
- **OGG is Opus-in-Ogg on this build.** The verified FFmpeg 8.0.1 build has no `libvorbis`; the
  capability label and note say `OGG (Opus)`. It is still a valid `audio/ogg` file, but it is not
  Vorbis. Production can install a build with Vorbis if Vorbis output is required.
- **H.264 depends on the local encoder.** This workstation uses `libopenh264` because the build has
  no `libx264`/`libx265`. Set `OMNIFORGE_FFMPEG_H264_ENCODER` to the encoder actually installed;
  the allowlist rejects arbitrary names.
- **Lossless audio is limited to 24-bit samples.** WAV and AIFF targets use 24-bit PCM and FLAC
  preserves up to 24-bit. A 32-bit or float source is downgraded to `no_additional_loss` with an
  explicit warning; it is not called sample-exact. Lossless paths are additionally checked by
  hashing a 32-bit decode of both source and output.
- **Stream copy is format-pair policy, not codec negotiation.** MP4/MOV/MKV, MOV/MKV, WebM to MKV
  and AVI to MKV copy streams. If a source codec is not valid in the target container, the job
  fails rather than silently re-encoding. MP4/MOV keep only the first audio track; subtitles are
  copied only to MKV.
- **SVG is disabled.** Rasterising SVG safely needs a dedicated engine; it is not shipped.
- **HEIC is decode-only.** Converting *to* HEIC is rejected (`decode_only`). Decoding uses the
  libheif bundled with pillow-heif.
- **Animation and multi-page inputs lose everything but the first frame.** GIF/WebP animation and
  multi-page TIFF are flattened to one frame; the plan says so explicitly.
- **BMP has no alpha.** Transparency is composited onto a background and reported as a warning.
- **ICO is capped at 256×256.** Larger sources are downscaled inside the ICO encoder only.
- **No batch processing.** One file per upload and one job per input asset. There is no ZIP
  multi-download; each result is downloaded individually.
- **Metadata is stripped by default.** EXIF/GPS, container tags and chapters are not copied unless
  the request opts in. ICC colour profiles are preserved. EXIF orientation is applied to image
  pixels before stripping.

### Runtime and storage

- **Local disk only.** No S3/object-store backend; `OMNIFORGE_STORAGE_ROOT` must be a writable
  local path. Stored objects are unencrypted at rest; protect the host and volume.
- **Per-session quotas only.** Upload size, session quota, hourly upload count, daily job count and
  concurrent jobs are enforced per anonymous session. There is no global admission control or
  per-IP rate limit in front of the API.
- **Anonymous sessions.** No accounts, login, sharing or cross-device access. Access is a cookie;
  clearing cookies or switching browsers loses the session and its jobs.
- **Sessions and jobs expire.** Uploads expire after one hour, sessions after 30 days, and
  finished jobs after their TTL. Expired outputs are deleted by the sweeper.
- **The queue needs Valkey/Redis.** **Valkey is unavailable on this workstation**, so the arq
  transport, real retries and the cron scheduler have not been executed end to end. Without a
  broker, the API still accepts jobs: they remain `queued`, the response carries a warning, and
  the reconciler re-enqueues them once a broker is reachable.
- **No Docker or CI execution.** Docker/Compose and Git are absent here. The compose stack,
  Dockerfiles and GitHub Actions workflow are written and reviewed but were never run.
- **No 100 MB media upload test.** Image cap is 50 MiB, audio 500 MiB and video 2 GiB, with a
  3-hour video duration cap. Tests use small generated fixtures and reduced chunks.
- **No OS-level sandbox around the converter.** Each conversion is a separate process with an
  allowlisted environment, a hard timeout and an output check. FFmpeg/ffprobe run the same way.
  That bounds crashes and hangs, but a native decoder exploit would still run with the worker
  user's privileges. Run the worker in a container (read-only root, `cap_drop: ALL`,
  no-new-privileges) for defence in depth.
- **No antivirus or content moderation.** Files are decoded, not scanned for malware.
- **Images are bounded by pixels, not by decoded memory.** `max_image_pixels` is 100 MP and Pillow's
  own decompression-bomb limit is disabled so the capability document is the single policy. A
  pathological 100 MP image can still consume hundreds of MB in the child process. AV memory use is
  bounded by file size, duration and the process timeout, not by frame count.

### Interface

- **The converter UI polls, it does not use SSE.** The API implements `GET /api/v1/jobs/stream`
  (tested), and the page refreshes job state every 1.5 s while a job is active. This is deliberate:
  the stream emits active jobs only, so a final state still needs a fetch, and polling survives
  proxies that buffer event streams.
- **Hand-written API types.** The web app mirrors the Phase 3 response models manually instead of
  generating them from OpenAPI. Drift is caught by contract tests and review, not by codegen.
- **English only.**

### Toolchain advisories

- The full `npm audit` reports five high-severity advisories in the ESLint toolchain
  (`@next/eslint-plugin-next` → `fast-glob` → `micromatch` → `braces@3.0.3`). No patched `braces`
  release exists, and the suggested fix downgrades Next's ESLint config to 14.x. Development only;
  `npm audit --omit=dev` is clean.
- Alembic emits a benign `SAWarning` about the `assets` ↔ `jobs` foreign-key cycle when sorting
  tables. `alembic check` reports no pending operations.

## Product-level limitations (permanent or long-term)

- A lossy source can never regain quality. MP3 → FLAC is stored losslessly but remains lossy
  relative to the original recording; the API reports this as `no_additional_loss`.
- "Lossless" is only claimed when the method is sample/bit exact (WAV/FLAC/AIFF up to
  24-bit, PNG, and MP4-MKV stream copy). Container changes for lossy data are `copy`,
  not `lossless from source`. A 32-bit source is downgraded to `no_additional_loss`
  because the targets store 24-bit samples.
- Raster→vector conversion is not a thing; it is reported as `unsupported`.
- Re-encoding a JPEG (even at quality 100) is lossy. The plan exposes this instead of hiding it.
- DOCX→PDF re-lays out the document; output is never pixel-identical to Word. PDF→DOCX is not
  offered.
- Downloading from streaming platforms is subject to their terms and may break at any time. DRM
  and paywalls are never bypassed.
