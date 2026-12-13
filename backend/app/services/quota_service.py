"""Per-user daily ingestion quota: sources and audio minutes in the last 24 hours.

Counted from `ingestion_usage`, which keeps a row per source added even after
the source is deleted. A rolling 24-hour window avoids time zone questions and
lets the message say exactly when the user can add more.

The audio minutes count the length known when a source is added. A source whose
length was unknown then counts once the worker has measured it, so a user can go
over the minutes limit by that one source, at most MAX_SOURCE_DURATION_MINUTES.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.exceptions import TooManyRequestsException
from app.models.ingestion_usage import IngestionUsage
from app.models.user import User
from app.services.source_limits import format_length, format_wait

WINDOW = timedelta(hours=24)


def _wait_seconds(free_at: datetime, now: datetime) -> int:
    return max(int((free_at - now).total_seconds()), 60)


def _refuse(message: str, free_at: datetime, now: datetime) -> TooManyRequestsException:
    wait = _wait_seconds(free_at, now)
    return TooManyRequestsException(
        f"{message} You can add more in {format_wait(wait)}.", retry_after_seconds=wait
    )


async def check_ingestion_quota(
    db: AsyncSession,
    user_id: uuid.UUID,
    duration_sec: int | None,
    now: datetime | None = None,
) -> None:
    """Raise TooManyRequestsException if adding this source goes over the quota.

    Locks the user's row until the caller commits, so two sources added at the
    same moment cannot both pass the check.
    """
    source_limit = settings.DAILY_SOURCE_LIMIT
    minutes_limit = settings.DAILY_AUDIO_MINUTES_LIMIT
    if source_limit <= 0 and minutes_limit <= 0:
        return
    now = now or datetime.now(timezone.utc)

    await db.execute(select(User.id).where(User.id == user_id).with_for_update())
    rows = (
        await db.execute(
            select(IngestionUsage.created_at, IngestionUsage.audio_seconds)
            .where(IngestionUsage.user_id == user_id, IngestionUsage.created_at > now - WINDOW)
            .order_by(IngestionUsage.created_at)
        )
    ).all()

    if source_limit > 0 and len(rows) >= source_limit:
        # Enough of the oldest must age out to leave room for one more.
        free_at = rows[len(rows) - source_limit].created_at + WINDOW
        raise _refuse(
            f"You have added {len(rows)} sources in the last 24 hours, the most allowed.",
            free_at,
            now,
        )

    if minutes_limit <= 0:
        return
    limit_sec = minutes_limit * 60
    used = sum(row.audio_seconds or 0 for row in rows)
    new = duration_sec or 0
    if used < limit_sec and used + new <= limit_sec:
        return
    if new > limit_sec:
        raise TooManyRequestsException(
            f"This source is {format_length(new)} long, more than the daily limit of "
            f"{format_length(limit_sec)} of audio."
        )
    remaining = used + new
    free_at = now + WINDOW
    for row in rows:
        remaining -= row.audio_seconds or 0
        if remaining <= limit_sec and (new or remaining < limit_sec):
            free_at = row.created_at + WINDOW
            break
    if new:
        message = (
            f"This source is {format_length(new)} long, and you have added "
            f"{format_length(used)} of audio in the last 24 hours; the limit is "
            f"{format_length(limit_sec)}."
        )
    else:
        message = (
            f"You have added {format_length(used)} of audio in the last 24 hours, "
            "the most allowed."
        )
    raise _refuse(message, free_at, now)


def record_ingestion(
    db: AsyncSession, user_id: uuid.UUID, source_id: uuid.UUID, duration_sec: int | None
) -> None:
    """Add the usage row in the caller's transaction, next to the source."""
    db.add(IngestionUsage(user_id=user_id, source_id=source_id, audio_seconds=duration_sec))


async def set_audio_seconds(db: AsyncSession, source_id: uuid.UUID, seconds: int) -> None:
    """Replace the preview's length with the measured one (the caller commits)."""
    await db.execute(
        update(IngestionUsage)
        .where(IngestionUsage.source_id == source_id)
        .values(audio_seconds=seconds)
        .execution_options(synchronize_session=False)
    )
