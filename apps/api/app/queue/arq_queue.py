"""arq/Valkey queue adapter."""

from __future__ import annotations

import uuid

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings

from app.core.errors import QueueUnavailable
from app.core.logging import get_logger

logger = get_logger(__name__)

TASK_NAME = "convert_image_job"


def job_key(job_id: uuid.UUID) -> str:
    return f"convert:{job_id}"


class ArqQueue:
    def __init__(self, redis_url: str, *, queue_name: str = "omniforge") -> None:
        self._redis_url = redis_url
        self._queue_name = queue_name
        self._pool: ArqRedis | None = None

    async def _get_pool(self) -> ArqRedis:
        if self._pool is None:
            try:
                self._pool = await create_pool(
                    RedisSettings.from_dsn(self._redis_url),
                    default_queue_name=self._queue_name,
                )
            except Exception as exc:
                raise QueueUnavailable("the job broker is unreachable") from exc
        return self._pool

    async def enqueue_convert(self, job_id: uuid.UUID) -> bool:
        pool = await self._get_pool()
        try:
            job = await pool.enqueue_job(
                TASK_NAME,
                str(job_id),
                _job_id=job_key(job_id),
                _queue_name=self._queue_name,
            )
        except Exception as exc:
            # Drop the broken pool so the next request reconnects.
            self._pool = None
            raise QueueUnavailable("the job broker rejected the job") from exc
        return job is not None

    async def close(self) -> None:
        pool, self._pool = self._pool, None
        if pool is None:
            return
        try:
            await pool.aclose()
        except Exception:  # pragma: no cover - shutdown must never raise
            logger.debug("queue_close_failed")


def describe_error(exc: BaseException) -> str:
    """Log-safe description (no DSNs, no credentials)."""
    return type(exc).__name__


__all__ = ["TASK_NAME", "ArqQueue", "describe_error", "job_key"]
