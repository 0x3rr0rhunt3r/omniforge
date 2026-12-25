# Third-party components and licences

> Verify at pin time with `pip-licenses`, `npm ls` and `trivy image`. This table records intent,
> not legal advice. Versions are the ones verified in Phase 3.

## Application dependencies (Phase 3)

| Component | Version | Licence | Notes |
|---|---|---|---|
| Next.js / React | 16.4.2 / 19.x | MIT | App Router, standalone output |
| Tailwind CSS | 4.x | MIT | |
| next-themes | 0.4.x | MIT | |
| class-variance-authority, clsx, tailwind-merge | current | MIT | |
| lucide-react | 0.460.x | ISC | Icon set |
| FastAPI | 0.115+ | MIT | |
| Uvicorn | 0.32+ | BSD-3-Clause | |
| Pydantic / pydantic-settings | 2.9+ | MIT | |
| SQLAlchemy / Alembic | 2.0.36+ / 1.14+ | MIT | |
| asyncpg | 0.30+ | Apache-2.0 | |
| arq | 0.26+ | MIT | Queue client/worker on Valkey |
| python-multipart | 0.0.12+ | Apache-2.0 | |
| PyYAML | 6.x | MIT | Capability document |
| **Pillow** | 13.0.0 | MIT-CMU (HPND) | Image decode/encode, AVIF support |
| **pillow-heif** | 1.8.1 | BSD-3-Clause | HEIC/HEIF decoder wrapper; bundles libheif and libde265 (LGPL-3.0). **Decode only.** |
| **FFmpeg / ffprobe** | 8.0.1 (verified local build) | LGPL-2.1+ core; codec components vary | Audio/video conversion and probing. Invoked as a subprocess, never linked into OmniForge. The local build uses libopenh264 and libopus and has no libx264/libx265/libvorbis; a production build may add GPL codecs. |
| PostgreSQL | 16 | PostgreSQL Licence | Permissive |
| Valkey | 8 | BSD-3-Clause | Redis-compatible; avoids Redis RSAL/SSPL |

Pillow wheels bundle the codec libraries they use (libjpeg-turbo, libpng, libtiff, libwebp,
libavif/libaom for AVIF, and so on). Those licences are permissive (BSD/MIT/zlib/Apache-2.0)
except where noted above. The HEIC decoder stack is LGPL-3.0; it is loaded as a shared library,
not statically linked into OmniForge code.

## Development and test tooling

| Component | Licence | Notes |
|---|---|---|
| pytest, pytest-asyncio | MIT | |
| httpx | BSD-3-Clause | Test client transport |
| Ruff | MIT | Lint and format |
| mypy | MIT | |
| pip-audit | Apache-2.0 | Dev tool installed in `apps/api/.venv` |
| pgserver | MIT | Bundles PostgreSQL 16 binaries (PostgreSQL Licence) for integration tests |
| Vitest, Vite, @vitejs/plugin-react | MIT | |
| Testing Library, jest-dom, jsdom | MIT | |
| ESLint, eslint-config-next | MIT | |

These are development-only and are not part of the runtime images.

## Optional production codecs (not present in the verified local build)

| Component | Licence | Constraint |
|---|---|---|
| **FFmpeg with `--enable-gpl`** (libx264, libx265) | **GPL-2.0+** | Container redistribution requires a source offer for that component. Invoked as a subprocess, never linked. The verified local build does **not** include these encoders. |
| **libopenh264** | BSD-2-Clause (Cisco) | H.264 encoder used by the verified local build; review Cisco's patent-licence terms before redistributing. |
| `libvpx` (VP8/VP9) | BSD-3-Clause | WebM video; verified locally. |
| `libopus` | BSD-3-Clause | Ogg/WebM audio; verified locally. The local build has no `libvorbis`. |
| `libfdk_aac` | **non-free** | Never shipped. AAC uses FFmpeg's native encoder. |
| libvips | LGPL-2.1 | Alternative image engine; not used |
| resvg | MPL-2.0 | SVG rasterisation; SVG stays disabled until this exists |
| pdfium (`pypdfium2`) | BSD-3-Clause | Preferred over Ghostscript (AGPL-3.0) |
| pikepdf / qpdf | MPL-2.0 / Apache-2.0 | PDF structure |
| **LibreOffice** | MPL-2.0 | Headless office conversion; deferred |
| **Pandoc** | GPL-2.0+ | Separate process; deferred |
| **yt-dlp** | Unlicense | Downloader only; disabled by default |
| libarchive | BSD-2-Clause | Archive handling |
| openpyxl | MIT | Spreadsheets |

## Deliberately not used

- **ImageMagick** — long CVE history around SVG/MVG delegates and Ghostscript coupling; the
  sandboxing cost is not worth it when Pillow covers the current raster matrix.
- **Ghostscript** — AGPL-3.0 in a network service path.
- **wkhtmltopdf** — archived upstream.
- **Sharp/libvips bindings in Node** — the image pipeline lives in the Python worker so that the
  capability document, conversion and verification share one code path.

## Attribution obligations

- Generated fixtures (`png_bytes` and friends in the test helpers) need no attribution. No
  third-party media is committed.
- If *Big Buck Bunny* or another CC-BY asset is ever added as a fixture, attribute it in the test
  README and keep the licence text alongside it.
