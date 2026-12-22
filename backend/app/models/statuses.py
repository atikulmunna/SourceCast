"""Every status a job or a source can have, in one place.

The members are strings, so they compare equal to what the database and the API
hold, and they are stored and serialized as their value.
"""

from __future__ import annotations

from enum import StrEnum


class JobStatus(StrEnum):
    PENDING = "PENDING"
    QUEUED = "QUEUED"
    DOWNLOADING = "DOWNLOADING"
    TRANSCRIBING = "TRANSCRIBING"
    SEGMENTING = "SEGMENTING"
    CHUNKING = "CHUNKING"
    EMBEDDING = "EMBEDDING"
    INDEXING = "INDEXING"
    CLEANING_UP = "CLEANING_UP"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    STALE = "STALE"
    CANCELLED = "CANCELLED"


# A job can be claimed by the worker or cancelled only while it is still waiting.
# Both use this guard in an atomic UPDATE, so whichever commits first wins.
WAITING_JOB_STATUSES = (JobStatus.PENDING, JobStatus.QUEUED)
RETRYABLE_JOB_STATUSES = (JobStatus.FAILED, JobStatus.STALE)
TERMINAL_JOB_STATUSES = (JobStatus.COMPLETED, JobStatus.CANCELLED, *RETRYABLE_JOB_STATUSES)
# A worker is on it and must keep its heartbeat fresh.
ACTIVE_JOB_STATUSES = tuple(
    status
    for status in JobStatus
    if status not in WAITING_JOB_STATUSES and status not in TERMINAL_JOB_STATUSES
)


class SourceStatus(StrEnum):
    PENDING = "PENDING"
    PROCESSING = "PROCESSING"
    READY = "READY"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


# The frontend keeps polling a source list while any source is in one of these.
IN_PROGRESS_SOURCE_STATUSES = (SourceStatus.PENDING, SourceStatus.PROCESSING)


class TranscriptStatus(StrEnum):
    NOT_STARTED = "NOT_STARTED"
    TRANSCRIBED = "TRANSCRIBED"


class IndexingStatus(StrEnum):
    NOT_STARTED = "NOT_STARTED"
    INDEXED = "INDEXED"
