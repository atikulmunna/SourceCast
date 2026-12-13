from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.ingestion_job import IngestionJob
from app.models.source import Source

# A job can be claimed by the worker or cancelled only while it is still waiting.
# Both use this guard in an atomic UPDATE, so whichever commits first wins.
WAITING_JOB_STATUSES = ("PENDING", "QUEUED")

ACTIVE_JOB_STATUSES = {
    "DOWNLOADING",
    "TRANSCRIBING",
    "SEGMENTING",
    "CHUNKING",
    "EMBEDDING",
    "INDEXING",
    "CLEANING_UP",
}

STALE_ERROR_CODE = "WORKER_HEARTBEAT_EXPIRED"
STALE_ERROR_MESSAGE = "Worker heartbeat expired. Retry the job to continue processing."
STALE_CURRENT_STEP = "Worker heartbeat expired"

# The frontend keeps polling a source list while any source is in one of these.
_IN_PROGRESS_SOURCE_STATUSES = ("PENDING", "PROCESSING")


def _stale_after(stale_after_seconds: int | None) -> timedelta:
    return timedelta(seconds=stale_after_seconds or settings.JOB_STALE_TIMEOUT_SECONDS)


async def _fail_in_progress_sources(db: AsyncSession, source_ids: Iterable[uuid.UUID]) -> None:
    """Mark the sources of stale jobs FAILED, as a worker failure does.

    Otherwise a source stays PROCESSING after its job stops, and the source list
    keeps polling it forever. A retry sets it back to PROCESSING.
    """
    ids = [source_id for source_id in source_ids if source_id is not None]
    if not ids:
        return
    await db.execute(
        update(Source)
        .where(Source.id.in_(ids), Source.status.in_(_IN_PROGRESS_SOURCE_STATUSES))
        .values(status="FAILED")
        .execution_options(synchronize_session=False)
    )


async def mark_stale_if_needed(
    db: AsyncSession,
    job: IngestionJob,
    stale_after_seconds: int | None = None,
) -> bool:
    """Mark an active job stale when its worker heartbeat has expired."""
    if job.status not in ACTIVE_JOB_STATUSES:
        return False

    last_seen = job.heartbeat_at or job.updated_at or job.created_at
    if last_seen is None:
        return False

    if datetime.now(timezone.utc) - last_seen <= _stale_after(stale_after_seconds):
        return False

    job.status = "STALE"
    job.error_code = STALE_ERROR_CODE
    job.error_message = STALE_ERROR_MESSAGE
    job.current_step = STALE_CURRENT_STEP
    await _fail_in_progress_sources(db, [job.source_id])
    await db.commit()
    return True


async def sweep_stale_jobs(
    db: AsyncSession,
    stale_after_seconds: int | None = None,
) -> list[uuid.UUID]:
    """Mark every active job whose heartbeat expired STALE, and return their ids.

    `mark_stale_if_needed` only runs when someone polls a job. This catches jobs
    nobody is watching, such as one whose worker died while its user was away.
    One UPDATE does the check and the change, so a job whose worker heartbeats
    in the meantime is left alone.
    """
    cutoff = datetime.now(timezone.utc) - _stale_after(stale_after_seconds)
    last_seen = func.coalesce(
        IngestionJob.heartbeat_at, IngestionJob.updated_at, IngestionJob.created_at
    )
    result = await db.execute(
        update(IngestionJob)
        .where(IngestionJob.status.in_(sorted(ACTIVE_JOB_STATUSES)), last_seen < cutoff)
        .values(
            status="STALE",
            error_code=STALE_ERROR_CODE,
            error_message=STALE_ERROR_MESSAGE,
            current_step=STALE_CURRENT_STEP,
        )
        .returning(IngestionJob.id, IngestionJob.source_id)
        .execution_options(synchronize_session=False)
    )
    stale = result.all()
    await _fail_in_progress_sources(db, [row.source_id for row in stale])
    await db.commit()
    return [row.id for row in stale]
