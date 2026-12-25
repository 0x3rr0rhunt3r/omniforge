"""Public web security hardening tests: IP rate limits, proxies, HSTS, logging and prod gates."""

from __future__ import annotations

import json
import logging
import math
from collections.abc import Callable
from types import SimpleNamespace
from typing import cast

import pytest
from fastapi import Request
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.logging import JsonFormatter, scrub_sensitive
from app.core.rate_limit import HybridIpRateLimiter, IpRateLimiter, RateLimitRule
from app.core.security import client_address
from app.main import create_app


def _fake_request(peer: str, forwarded: str | None = None) -> Request:
    headers: dict[str, str] = {}
    if forwarded is not None:
        headers["x-forwarded-for"] = forwarded
    return cast(Request, SimpleNamespace(client=SimpleNamespace(host=peer), headers=headers))


class _FakeAsyncRedis:
    """Deterministic in-memory stand-in implementing the sliding-window Lua contract."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.eval_calls = 0
        self._zsets: dict[str, list[tuple[int, str]]] = {}

    async def eval(
        self,
        _script: str,
        _numkeys: int,
        key: str,
        now_ms: int,
        window_ms: int,
        limit: int,
        member: str,
    ) -> list[int]:
        self.eval_calls += 1
        if self.fail:
            raise ConnectionError("broker unreachable")
        cutoff = now_ms - window_ms
        entries = [(ts, m) for ts, m in self._zsets.get(key, []) if ts > cutoff]
        if len(entries) >= limit:
            oldest_ts = min(ts for ts, _ in entries)
            retry_sec = max(1, math.ceil(((oldest_ts + window_ms) - now_ms) / 1000))
            self._zsets[key] = entries
            return [0, retry_sec, 0]
        entries.append((now_ms, member))
        self._zsets[key] = entries
        return [1, 0, max(0, limit - len(entries))]

    async def aclose(self) -> None:
        return None


def test_client_address_ignores_forwarded_header_when_untrusted() -> None:
    req = _fake_request("203.0.113.10", forwarded="198.51.100.42")
    assert client_address(req, trusted_proxies=[]) == "203.0.113.10"
    assert client_address(req, trusted_proxies=["172.16.0.0/12"]) == "203.0.113.10"


def test_client_address_extracts_rightmost_untrusted_ip_from_trusted_proxy() -> None:
    req = _fake_request("172.18.0.5", forwarded="1.2.3.4, 198.51.100.77, 172.18.0.2")
    assert client_address(req, trusted_proxies=["172.16.0.0/12"]) == "198.51.100.77"


def test_ip_rate_limiter_sliding_window() -> None:
    limiter = IpRateLimiter(max_keys=100)
    rule = RateLimitRule(bucket="upload_init", limit=2, window_seconds=60)

    first = limiter.check(key="198.51.100.1", rule=rule, now=100.0)
    second = limiter.check(key="198.51.100.1", rule=rule, now=110.0)
    third = limiter.check(key="198.51.100.1", rule=rule, now=120.0)
    after_window = limiter.check(key="198.51.100.1", rule=rule, now=161.0)

    assert first.allowed is True
    assert second.allowed is True
    assert third.allowed is False
    assert third.retry_after == 40
    assert after_window.allowed is True


@pytest.mark.asyncio
async def test_hybrid_rate_limiter_shares_state_across_workers_via_redis() -> None:
    shared_redis = _FakeAsyncRedis()
    worker_a = HybridIpRateLimiter(backend="redis", redis_client=shared_redis)
    worker_b = HybridIpRateLimiter(backend="redis", redis_client=shared_redis)
    rule = RateLimitRule(bucket="upload_init", limit=2, window_seconds=60)

    r1 = await worker_a.check(key="203.0.113.9", rule=rule, now_ms=100_000)
    r2 = await worker_b.check(key="203.0.113.9", rule=rule, now_ms=110_000)
    r3 = await worker_a.check(key="203.0.113.9", rule=rule, now_ms=120_000)
    r4 = await worker_b.check(key="203.0.113.9", rule=rule, now_ms=161_000)

    assert r1.allowed is True and r1.remaining == 1
    assert r2.allowed is True and r2.remaining == 0
    assert r3.allowed is False and r3.retry_after == 40
    assert r4.allowed is True


@pytest.mark.asyncio
async def test_hybrid_rate_limiter_falls_back_to_memory_when_redis_is_down() -> None:
    broken_redis = _FakeAsyncRedis(fail=True)
    limiter = HybridIpRateLimiter(
        backend="redis",
        redis_client=broken_redis,
        cooldown_seconds=60.0,
    )
    rule = RateLimitRule(bucket="job_create", limit=2, window_seconds=60)

    d1 = await limiter.check(key="198.51.100.5", rule=rule)
    d2 = await limiter.check(key="198.51.100.5", rule=rule)
    d3 = await limiter.check(key="198.51.100.5", rule=rule)

    # First call attempted Redis, then cooldown avoided hammering the broken broker.
    assert broken_redis.eval_calls == 1
    assert d1.allowed is True
    assert d2.allowed is True
    assert d3.allowed is False
    assert d3.retry_after >= 1


def test_json_formatter_emits_safe_operational_fields_and_redacts_secrets() -> None:
    prod_fmt = JsonFormatter(include_exc=False)
    dev_fmt = JsonFormatter(include_exc=True)

    try:
        raise RuntimeError(
            "failed connecting postgresql://user:supersecret@db:5432/app at /var/data/file.bin"
        )
    except RuntimeError:
        import sys

        record = logging.LogRecord(
            name="app.worker.main",
            level=logging.ERROR,
            pathname=__file__,
            lineno=1,
            msg="job_failed",
            args=(),
            exc_info=sys.exc_info(),
        )
        record.job_id = "job-123"
        record.code = "FFMPEG_FAILED"
        record.attempts = 2
        record.transient = False
        record.worker_id = "host:42"
        # Sensitive fields not in allowlist must be dropped.
        record.password = "supersecret"
        record.cookie = "session=secret"
        record.filename = "private-id-card.heic"

    prod_payload = json.loads(prod_fmt.format(record))
    assert prod_payload["job_id"] == "job-123"
    assert prod_payload["code"] == "FFMPEG_FAILED"
    assert prod_payload["attempts"] == 2
    assert prod_payload["transient"] is False
    assert prod_payload["worker_id"] == "host:42"
    assert prod_payload["exc_type"] == "RuntimeError"
    assert "exc_msg" not in prod_payload
    assert "password" not in prod_payload
    assert "cookie" not in prod_payload
    assert "filename" not in prod_payload
    assert "supersecret" not in json.dumps(prod_payload)

    dev_payload = json.loads(dev_fmt.format(record))
    assert dev_payload["exc_type"] == "RuntimeError"
    assert "supersecret" not in dev_payload["exc_msg"]
    assert "/var/data/file.bin" not in dev_payload["exc_msg"]
    assert "***:***@" in dev_payload["exc_msg"]
    assert scrub_sensitive(r"C:\Users\alice\secret.png") == "<path>"


def test_docs_disabled_in_production_by_default(make_client: Callable[..., TestClient]) -> None:
    client = make_client(
        environment="prod",
        database_url="postgresql+asyncpg://omniforge:strong-prod-secret@127.0.0.1:1/omniforge",
        readiness_require_db=False,
    )

    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404
    live = client.get("/health/live")
    assert live.status_code == 200
    assert "max-age=31536000" in live.headers["strict-transport-security"]
    assert live.headers["cross-origin-opener-policy"] == "same-origin"


def test_prod_refuses_default_dev_database_password() -> None:
    settings = Settings(
        environment="prod",
        database_url="postgresql+asyncpg://omniforge:omniforge_dev_only@127.0.0.1:5432/omniforge",
        readiness_require_db=False,
    )
    app = create_app(settings)
    with pytest.raises(RuntimeError, match="default development database password"):
        with TestClient(app):
            pass


def test_ip_rate_limit_middleware_blocks_excess_writes(
    make_client: Callable[..., TestClient],
) -> None:
    client = make_client(
        rate_limit_enabled=True,
        rate_limit_backend="memory",
        ip_writes_per_minute=2,
        readiness_require_db=False,
    )

    # Even rejected mutations count toward the per-IP write bucket.
    first = client.post("/api/v1/does-not-exist")
    second = client.post("/api/v1/does-not-exist")
    third = client.post("/api/v1/does-not-exist")

    assert first.status_code == 404
    assert second.status_code == 404
    assert third.status_code == 429
    assert int(third.headers["retry-after"]) >= 1
    assert third.json()["error"]["code"] == "RATE_LIMITED"
