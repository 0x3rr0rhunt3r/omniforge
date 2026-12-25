"""Per-IP sliding-window rate limiters (Valkey/Redis + bounded in-memory fallback).

Anonymous cookie sessions already enforce per-session quotas in PostgreSQL, but
a public deployment also needs per-IP rate limiting so callers cannot bypass
quotas simply by clearing cookies.

* ``HybridIpRateLimiter`` uses an atomic Redis/Valkey Lua sliding-window script
  when configured so limits are shared across multiple API worker processes and
  survive restarts.
* When Valkey/Redis is unavailable (e.g. local development without a broker or
  a transient broker outage), it falls back smoothly to the bounded in-memory
  ``IpRateLimiter`` for a cooldown window instead of stalling or dropping
  requests.
"""

from __future__ import annotations

import math
import time
import uuid
from collections import OrderedDict, deque
from dataclasses import dataclass
from typing import Any, Literal, Protocol

import redis.asyncio as aioredis

from app.core.logging import get_logger

logger = get_logger(__name__)

# Atomic sliding-window counter in Redis/Valkey using a sorted set.
# KEYS[1] = rate-limit key
# ARGV[1] = current timestamp in ms
# ARGV[2] = window length in ms
# ARGV[3] = max requests allowed in window
# ARGV[4] = unique member id for this request
# Returns {allowed (1|0), retry_after_seconds, remaining}
_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now_ms = tonumber(ARGV[1])
local window_ms = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]
local cutoff_ms = now_ms - window_ms

redis.call('ZREMRANGEBYSCORE', key, '-inf', cutoff_ms)
local count = redis.call('ZCARD', key)

if count >= limit then
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local retry_ms = window_ms
    if oldest and oldest[2] then
        retry_ms = (tonumber(oldest[2]) + window_ms) - now_ms
    end
    local retry_sec = math.max(1, math.ceil(retry_ms / 1000))
    return {0, retry_sec, 0}
end

redis.call('ZADD', key, now_ms, member)
redis.call('PEXPIRE', key, window_ms + 1000)
local remaining = math.max(0, limit - (count + 1))
return {1, 0, remaining}
"""


@dataclass(frozen=True)
class RateLimitRule:
    bucket: str
    limit: int
    window_seconds: int


@dataclass(frozen=True)
class RateLimitDecision:
    allowed: bool
    retry_after: int
    remaining: int


class AsyncIpRateLimiter(Protocol):
    async def check(self, *, key: str, rule: RateLimitRule) -> RateLimitDecision: ...
    async def close(self) -> None: ...


class IpRateLimiter:
    """In-process sliding-window rate limiter keyed by (bucket, client_ip)."""

    def __init__(self, *, max_keys: int = 20_000) -> None:
        self._max_keys = max(100, max_keys)
        self._hits: OrderedDict[tuple[str, str], deque[float]] = OrderedDict()

    def check(
        self,
        *,
        key: str,
        rule: RateLimitRule,
        now: float | None = None,
    ) -> RateLimitDecision:
        current = time.monotonic() if now is None else now
        cutoff = current - rule.window_seconds
        composite = (rule.bucket, key)

        bucket = self._hits.get(composite)
        if bucket is None:
            if len(self._hits) >= self._max_keys:
                self._evict_oldest(current, rule.window_seconds)
            bucket = deque()
            self._hits[composite] = bucket
        else:
            self._hits.move_to_end(composite)

        while bucket and bucket[0] <= cutoff:
            bucket.popleft()

        if len(bucket) >= rule.limit:
            oldest = bucket[0]
            retry_after = max(1, math.ceil((oldest + rule.window_seconds) - current))
            return RateLimitDecision(allowed=False, retry_after=retry_after, remaining=0)

        bucket.append(current)
        remaining = max(0, rule.limit - len(bucket))
        return RateLimitDecision(allowed=True, retry_after=0, remaining=remaining)

    def reset(self) -> None:
        self._hits.clear()

    def _evict_oldest(self, current: float, window_seconds: int) -> None:
        # Remove up to 10% of the oldest entries to amortise eviction cost.
        target_removals = max(1, self._max_keys // 10)
        removed = 0
        for composite in list(self._hits.keys()):
            if removed >= target_removals:
                break
            entries = self._hits[composite]
            if not entries or entries[-1] <= current - window_seconds:
                self._hits.pop(composite, None)
                removed += 1
        while len(self._hits) >= self._max_keys:
            self._hits.popitem(last=False)


class HybridIpRateLimiter:
    """Valkey/Redis-backed sliding-window limiter with bounded in-memory fallback."""

    def __init__(
        self,
        *,
        backend: Literal["redis", "memory"] = "redis",
        redis_url: str | None = None,
        redis_client: Any = None,
        key_prefix: str = "omniforge:rl",
        cooldown_seconds: float = 30.0,
        socket_timeout: float = 0.25,
        max_memory_keys: int = 20_000,
    ) -> None:
        self._backend = backend
        self._redis_url = redis_url
        self._client: Any = redis_client
        self._owns_client = redis_client is None
        self._key_prefix = key_prefix.rstrip(":")
        self._cooldown_seconds = max(0.0, cooldown_seconds)
        self._socket_timeout = max(0.05, socket_timeout)
        self._fallback = IpRateLimiter(max_keys=max_memory_keys)
        self._redis_retry_after_mono: float = 0.0

    def _ensure_client(self) -> Any:
        if self._client is None and self._redis_url:
            self._client = aioredis.Redis.from_url(
                self._redis_url,
                decode_responses=True,
                socket_connect_timeout=self._socket_timeout,
                socket_timeout=self._socket_timeout,
                retry_on_timeout=False,
            )
            self._owns_client = True
        return self._client

    async def check(
        self,
        *,
        key: str,
        rule: RateLimitRule,
        now_ms: int | None = None,
    ) -> RateLimitDecision:
        if self._backend == "memory":
            return self._fallback.check(key=key, rule=rule)

        now_mono = time.monotonic()
        if now_mono < self._redis_retry_after_mono:
            return self._fallback.check(key=key, rule=rule)

        client = self._ensure_client()
        if client is None:
            return self._fallback.check(key=key, rule=rule)

        redis_key = f"{self._key_prefix}:{rule.bucket}:{key}"
        timestamp_ms = int(time.time() * 1000) if now_ms is None else now_ms
        window_ms = rule.window_seconds * 1000
        member = f"{timestamp_ms}:{uuid.uuid4().hex}"

        try:
            raw = await client.eval(
                _SLIDING_WINDOW_LUA,
                1,
                redis_key,
                timestamp_ms,
                window_ms,
                rule.limit,
                member,
            )
            allowed = bool(int(raw[0]))
            retry_after = int(raw[1])
            remaining = int(raw[2])
            return RateLimitDecision(
                allowed=allowed,
                retry_after=retry_after,
                remaining=remaining,
            )
        except Exception as exc:
            self._redis_retry_after_mono = now_mono + self._cooldown_seconds
            logger.warning(
                "rate_limiter_redis_fallback",
                extra={
                    "bucket": rule.bucket,
                    "exc_type": type(exc).__name__,
                },
            )
            return self._fallback.check(key=key, rule=rule)

    async def close(self) -> None:
        client = self._client
        self._client = None
        if client is None or not self._owns_client:
            return
        try:
            await client.aclose()
        except Exception:  # pragma: no cover - shutdown must never raise
            logger.debug("rate_limiter_close_failed")
