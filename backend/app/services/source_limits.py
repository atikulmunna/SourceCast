"""Limits on the sources a user may ingest.

A source's length is not always known when it is added: yt-dlp gives no duration
for many direct audio links, and none when YouTube blocks the metadata request.
So the limit is checked wherever the length becomes known: at preview (which
create also runs), from YouTube caption timestamps, and with ffprobe right after
the audio is downloaded, before any paid transcription.
"""

from __future__ import annotations

import math

from app.core.config import settings


class SourceTooLongError(Exception):
    """The source is longer than MAX_SOURCE_DURATION_MINUTES."""

    error_code = "SOURCE_TOO_LONG"


def max_duration_sec() -> int | None:
    """The limit in seconds, or None when MAX_SOURCE_DURATION_MINUTES is 0."""
    minutes = settings.MAX_SOURCE_DURATION_MINUTES
    return minutes * 60 if minutes > 0 else None


def _minutes_label(minutes: int) -> str:
    hours, rest = divmod(minutes, 60)
    if hours == 0:
        return f"{minutes} min"
    if rest == 0:
        return f"{hours} hour" if hours == 1 else f"{hours} hours"
    return f"{hours} h {rest} min"


def format_length(seconds: float) -> str:
    """A length, to the nearest minute (at least one)."""
    return _minutes_label(max(1, round(seconds / 60)))


def format_wait(seconds: float) -> str:
    """A wait, rounded up, so nobody is told to come back too early."""
    return _minutes_label(max(1, math.ceil(seconds / 60)))


def check_duration(duration_sec: float | None) -> None:
    """Raise SourceTooLongError if the source is known to be over the limit."""
    limit = max_duration_sec()
    if limit is None or duration_sec is None or duration_sec <= limit:
        return
    # To the nearest minute, but never shown as within the limit: a source a few
    # seconds over three hours reads "3 h 1 min", not "3 hours".
    minutes = max(round(duration_sec / 60), limit // 60 + 1)
    raise SourceTooLongError(
        f"This source is {_minutes_label(minutes)} long. SourceCast takes sources "
        f"up to {format_length(limit)}, so try a shorter episode or a clip."
    )
