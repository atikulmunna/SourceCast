"""The arq queue, over one Redis connection pool shared by the whole process.

Opened on first use, not at startup: the API can then start, and serve
everything that needs no queue, while Redis is down. Closed on shutdown.
"""

from __future__ import annotations

import asyncio
import uuid

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings

from app.core.config import settings

_pool: ArqRedis | None = None
_lock = asyncio.Lock()


async def _get_pool() -> ArqRedis:
    global _pool
    async with _lock:
        if _pool is None:
            _pool = await create_pool(RedisSettings.from_dsn(settings.REDIS_URL))
        return _pool


async def enqueue_ingestion(
    job_id: uuid.UUID, source_id: uuid.UUID, user_id: uuid.UUID
) -> str | None:
    """Queue an ingestion job for the worker; returns arq's own task ID."""
    pool = await _get_pool()
    task = await pool.enqueue_job("ingest_source", str(job_id), str(source_id), str(user_id))
    return task.job_id if task else None


async def close_queue() -> None:
    global _pool
    pool, _pool = _pool, None
    if pool is not None:
        await pool.aclose()
