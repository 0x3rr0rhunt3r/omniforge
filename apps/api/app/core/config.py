"""Typed application settings, loaded from environment variables.

Every setting is prefixed with ``OMNIFORGE_`` so that unrelated variables in the
host environment cannot silently change behaviour. The repository-root ``.env``
file is read when present; real deployments should inject variables directly.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

API_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = API_DIR.parents[1]
DEFAULT_CAPABILITIES_PATH = API_DIR / "capabilities.yaml"


class Settings(BaseSettings):
    """Runtime configuration. All fields have safe local-development defaults."""

    model_config = SettingsConfigDict(
        env_prefix="OMNIFORGE_",
        env_file=(REPO_ROOT / ".env",),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "OmniForge"
    environment: Literal["dev", "test", "prod"] = "dev"
    log_level: str = "INFO"
    log_format: Literal["json", "console"] = "console"
    log_filenames: bool = False

    cors_origins: str = "http://localhost:3000"

    database_url: str = "postgresql+asyncpg://omniforge:omniforge_dev_only@localhost:5432/omniforge"
    readiness_require_db: bool = True

    redis_url: str = "redis://localhost:6379/0"

    storage_root: str = "./var/storage"
    min_free_disk_gib: float = Field(default=5.0, ge=0)

    capabilities_path: str | None = None

    # Anonymous session cookie. Cookies are never `Secure` in local dev because
    # the dev server is plain HTTP; set OMNIFORGE_COOKIE_SECURE=true to force it.
    session_cookie_name: str = "of_session"
    csrf_cookie_name: str = "of_csrf"
    csrf_header_name: str = "X-CSRF-Token"
    session_ttl_seconds: int = Field(default=2_592_000, gt=0)  # 30 days
    cookie_secure: bool | None = None
    # Optional. When set, the client address is stored as a salted hash; when
    # unset no address-derived data is persisted at all.
    ip_hash_salt: str | None = None

    # Public web hardening.
    # OpenAPI / Swagger UI is disabled in production unless explicitly enabled.
    expose_docs: bool | None = None
    # Comma-separated trusted reverse-proxy IPs/CIDRs (e.g. "127.0.0.1,172.16.0.0/12").
    # X-Forwarded-For is ignored unless the direct peer matches one of these networks.
    trusted_proxies: str = ""
    # Per-IP rate limiting guards anonymous endpoints against cookie-clearing abuse.
    # Enabled automatically outside tests; override explicitly when needed.
    rate_limit_enabled: bool | None = None
    # auto = use Valkey/Redis when reachable with safe in-memory fallback (memory in tests).
    rate_limit_backend: Literal["auto", "redis", "memory"] = "auto"
    rate_limit_redis_cooldown_seconds: float = Field(default=30.0, gt=0)
    ip_uploads_per_hour: int = Field(default=60, gt=0)
    ip_jobs_per_hour: int = Field(default=120, gt=0)
    ip_writes_per_minute: int = Field(default=240, gt=0)
    ip_upload_parts_per_minute: int = Field(default=600, gt=0)

    # Uploads. Chunk size and size caps come from capabilities.yaml; these are
    # operational knobs only.
    upload_ttl_seconds: int = Field(default=3600, gt=0)
    work_file_ttl_seconds: int = Field(default=3600, gt=0)
    max_chunks_per_upload: int = Field(default=10_000, gt=0)

    # Worker. The API only needs the queue name; the worker process reads the
    # rest of these through the same settings object.
    queue_name: str = "omniforge"
    worker_concurrency: int = Field(default=2, ge=1)
    converter_timeout_grace_seconds: int = Field(default=10, ge=0)

    # Audio/video toolchain. Both may be bare command names (resolved through
    # PATH) or absolute paths. They are never passed through a shell.
    ffmpeg_path: str = "ffmpeg"
    ffprobe_path: str = "ffprobe"
    ffprobe_timeout_seconds: int = Field(default=30, gt=0)
    ffmpeg_h264_encoder: str = "libx264"
    ffmpeg_hevc_encoder: str = "libx265"
    ffmpeg_av1_encoder: str = "libaom-av1"

    downloader_enabled: bool = False

    @field_validator("log_level")
    @classmethod
    def _normalise_log_level(cls, value: str) -> str:
        level = value.upper()
        allowed = {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"}
        if level not in allowed:
            raise ValueError(f"log_level must be one of {sorted(allowed)}")
        return level

    @property
    def allowed_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def capabilities_file(self) -> Path:
        if self.capabilities_path:
            candidate = Path(self.capabilities_path)
            return candidate if candidate.is_absolute() else (REPO_ROOT / candidate)
        return DEFAULT_CAPABILITIES_PATH

    @property
    def storage_path(self) -> Path:
        candidate = Path(self.storage_root)
        return candidate if candidate.is_absolute() else (REPO_ROOT / candidate)

    @property
    def trusted_proxy_list(self) -> list[str]:
        return [entry.strip() for entry in self.trusted_proxies.split(",") if entry.strip()]

    @property
    def is_prod(self) -> bool:
        return self.environment == "prod"

    @property
    def docs_enabled(self) -> bool:
        if self.expose_docs is not None:
            return self.expose_docs
        return not self.is_prod

    @property
    def ip_rate_limiting_enabled(self) -> bool:
        if self.rate_limit_enabled is not None:
            return self.rate_limit_enabled
        return self.environment != "test"

    @property
    def effective_rate_limit_backend(self) -> Literal["redis", "memory"]:
        if self.rate_limit_backend == "memory":
            return "memory"
        if self.rate_limit_backend == "redis":
            return "redis"
        return "memory" if self.environment == "test" else "redis"

    @property
    def secure_cookies(self) -> bool:
        """Secure cookies are on by default in production, off in local dev."""
        if self.cookie_secure is not None:
            return self.cookie_secure
        return self.is_prod


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached process-wide settings instance."""
    return Settings()
