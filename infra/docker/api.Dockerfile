# syntax=docker/dockerfile:1
# Build context: repository root (see infra/compose.yaml)
FROM python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Dependencies first: this layer is cached across application-only changes.
COPY apps/api/requirements.txt ./requirements.txt
RUN pip install --no-cache-dir -r requirements.txt

# FFmpeg/ffprobe are required for Phase 3 audio/video. Debian's package is
# installed at runtime, not linked into the Python process. Verify the encoder
# named by OMNIFORGE_FFMPEG_H264_ENCODER exists in this image before deploying.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

COPY apps/api/ ./

# Least privilege: the API never needs to be root.
RUN adduser --disabled-password --gecos "" --uid 10001 appuser \
    && mkdir -p /data/storage \
    && chown -R appuser:appuser /data /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=3s --start-period=10s --retries=5 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health/live', timeout=2).status == 200 else 1)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
