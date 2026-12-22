"""Readiness checks for the services the app depends on.

`/health` only says the API process is up, which is what the container
healthcheck needs. `/health/ready` also checks that Postgres, Redis and Qdrant
answer and that OpenRouter accepts the API key, for use after a start or deploy.
It is not polled by Docker: a check every 30 seconds would keep the Neon compute
awake and spend Upstash requests.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable

from redis.asyncio import Redis
from sqlalchemy import text

from app.core.config import settings
from app.db.session import engine
from app.services import qdrant_service
from app.services.openrouter_client import get_openrouter_client

logger = logging.getLogger(__name__)

CHECK_TIMEOUT_SECONDS = 5.0
# Repeated requests within this window reuse the last result, so the public
# endpoint cannot be used to hammer the managed services.
CACHE_SECONDS = 30.0


async def _check_database() -> None:
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))


async def _check_redis() -> None:
    client = Redis.from_url(settings.REDIS_URL, socket_connect_timeout=CHECK_TIMEOUT_SECONDS)
    try:
        await client.ping()
    finally:
        await client.aclose()


async def _check_qdrant() -> None:
    await qdrant_service.get_client().get_collections()


async def _check_openrouter() -> None:
    """An expired key breaks answers and ingestion while everything else looks fine."""
    await get_openrouter_client().check_key()


CHECKS: dict[str, Callable[[], Awaitable[None]]] = {
    "database": _check_database,
    "redis": _check_redis,
    "qdrant": _check_qdrant,
    "openrouter": _check_openrouter,
}

_cache: tuple[float, dict[str, str]] | None = None
_lock = asyncio.Lock()


async def _run_check(name: str, check: Callable[[], Awaitable[None]]) -> str:
    try:
        await asyncio.wait_for(check(), timeout=CHECK_TIMEOUT_SECONDS)
    except Exception as exc:  # noqa: BLE001 - any failure means "unavailable"
        # Details stay in the server log; the public response only says which failed.
        logger.warning("Readiness check %s failed: %s: %s", name, type(exc).__name__, exc)
        return "unavailable"
    return "ok"


async def check_dependencies() -> dict[str, str]:
    """Return "ok" or "unavailable" for each dependency, cached briefly."""
    global _cache
    async with _lock:
        now = time.monotonic()
        if _cache is not None and now - _cache[0] < CACHE_SECONDS:
            return _cache[1]
        names = list(CHECKS)
        results = await asyncio.gather(*(_run_check(name, CHECKS[name]) for name in names))
        checks = dict(zip(names, results, strict=True))
        _cache = (now, checks)
        return checks


def reset_cache() -> None:
    global _cache
    _cache = None
