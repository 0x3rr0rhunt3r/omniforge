# Deploying OmniForge as a Public Website

This guide deploys OmniForge on a single public domain with automatic HTTPS,
same-origin mobile-safe cookies, per-IP rate limiting, and container resource
caps.

## Requirements

- A Linux VPS (recommended minimum: 2 vCPU, 4 GB RAM, 40+ GB SSD) with Docker
  and Docker Compose v2 installed.
- A domain name (for example `convert.example.com`) with its `A` (and optional
  `AAAA`) DNS record pointing to the server IP.
- Ports `80` and `443` open in your firewall.

## 1. Configure production environment

```bash
cp .env.prod.example .env
```

Edit `.env` and replace:
- `OMNIFORGE_DOMAIN` with your domain (no `https://` prefix).
- `POSTGRES_PASSWORD` with a strong random secret (`openssl rand -hex 24`).
- `OMNIFORGE_IP_HASH_SALT` with a random secret (`openssl rand -hex 24`).

> The API refuses to start in `prod` mode if the default development password
> (`omniforge_dev_only`) is left in place.

## 2. Build and start the stack

```bash
docker compose -f infra/compose.yaml -f infra/compose.prod.yaml up -d --build
```

## 3. Run database migrations

```bash
docker compose -f infra/compose.yaml -f infra/compose.prod.yaml exec api alembic upgrade head
```

## 4. Verify live health

```bash
# Public liveness (served through Caddy HTTPS)
curl -fsS https://convert.example.com/health/live

# Internal readiness (including PostgreSQL, Valkey, storage, FFmpeg)
docker compose -f infra/compose.yaml -f infra/compose.prod.yaml exec api \
  python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/health/ready').read().decode())"
```

Confirm:
- `https://convert.example.com` loads over HTTPS with a valid certificate.
- `https://convert.example.com/dev` and `https://convert.example.com/docs` return `404`.
- Uploading and converting an image, audio, or video works on both desktop and mobile browsers (including iOS Safari).

## Security protections enabled in this setup

- **Single-origin HTTPS (Caddy):** Web and `/api/*` share one domain so session and CSRF cookies stay strictly same-origin with `Secure`, `HttpOnly`, and `SameSite=Lax`.
- **Per-IP + per-session rate limiting:** FastAPI enforces per-IP sliding-window limits on uploads, job creation, and writes (extracting the real client IP only from trusted proxy CIDRs) alongside per-session PostgreSQL quotas.
- **Hardened HTTP headers:** HSTS, CSP, `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff`, `Cross-Origin-Opener-Policy: same-origin`, `Permissions-Policy`, and `Referrer-Policy: no-referrer`.
- **Container isolation & caps:** `api`, `worker`, and `web` run with read-only root filesystems, `cap_drop: ALL`, `no-new-privileges`, and hard memory/CPU/PID limits.
- **Hidden dev surfaces:** `/dev`, `/docs`, `/openapi.json`, and `/health/ready` are disabled in production and blocked at the reverse proxy.
