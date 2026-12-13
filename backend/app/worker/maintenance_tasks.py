"""Periodic worker tasks that keep job state honest."""

from __future__ import annotations

import logging

from app.db.session import AsyncSessionLocal
from app.services.job_service import sweep_stale_jobs

logger = logging.getLogger(__name__)


async def sweep_stale_jobs_task(ctx: dict) -> int:
    """Mark jobs whose worker stopped heartbeating STALE, so users can retry them."""
    async with AsyncSessionLocal() as db:
        stale_ids = await sweep_stale_jobs(db)
    if stale_ids:
        logger.warning(
            "Marked %d ingestion job(s) STALE after their heartbeat expired: %s",
            len(stale_ids),
            ", ".join(str(job_id) for job_id in stale_ids),
        )
    return len(stale_ids)
