import json

from app.models.ingestion_job import IngestionJob
from app.models.statuses import (
    ACTIVE_JOB_STATUSES,
    RETRYABLE_JOB_STATUSES,
    TERMINAL_JOB_STATUSES,
    WAITING_JOB_STATUSES,
    JobStatus,
)


def test_every_job_status_is_waiting_active_or_terminal_exactly_once() -> None:
    """A new status has to be put in a group, or stale sweeps and polling miss it."""
    grouped = [*WAITING_JOB_STATUSES, *ACTIVE_JOB_STATUSES, *TERMINAL_JOB_STATUSES]
    assert sorted(grouped) == sorted(JobStatus)
    assert set(ACTIVE_JOB_STATUSES) == {
        "DOWNLOADING", "TRANSCRIBING", "SEGMENTING", "CHUNKING", "EMBEDDING", "INDEXING", "CLEANING_UP",
    }


def test_statuses_behave_as_their_value() -> None:
    assert JobStatus.STALE == "STALE"
    assert f"Job is {JobStatus.STALE}" == "Job is STALE"
    assert json.dumps({"status": JobStatus.STALE}) == '{"status": "STALE"}'


def test_a_job_loaded_with_plain_strings_is_judged_the_same() -> None:
    job = IngestionJob(status="FAILED", retry_count=0, max_retries=3)
    assert job.is_terminal and job.is_retryable
    assert set(RETRYABLE_JOB_STATUSES) < set(TERMINAL_JOB_STATUSES)
