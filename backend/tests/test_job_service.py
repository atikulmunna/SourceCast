import asyncio
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy.dialects import postgresql

from app.services.job_service import mark_stale_if_needed, sweep_stale_jobs
from app.worker.ingestion_tasks import _heartbeat_until_stopped


class FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class FakeDB:
    def __init__(self, rows=None):
        self.commits = 0
        self.statements = []
        self._rows = rows or []

    async def execute(self, statement):
        self.statements.append(statement)
        return FakeResult(self._rows)

    async def commit(self):
        self.commits += 1


def sql(statement) -> str:
    return str(statement.compile(dialect=postgresql.dialect()))


def active_job(last_seen: datetime):
    return SimpleNamespace(
        source_id=uuid.uuid4(),
        status="TRANSCRIBING",
        heartbeat_at=last_seen,
        updated_at=last_seen,
        created_at=last_seen,
        error_code=None,
        error_message=None,
        current_step="Transcribing",
    )


@pytest.mark.asyncio
async def test_mark_stale_if_needed_marks_expired_active_job() -> None:
    db = FakeDB()
    job = active_job(datetime.now(timezone.utc) - timedelta(minutes=5))

    changed = await mark_stale_if_needed(db, job, stale_after_seconds=60)

    assert changed is True
    assert job.status == "STALE"
    assert job.error_code == "WORKER_HEARTBEAT_EXPIRED"
    assert db.commits == 1


@pytest.mark.asyncio
async def test_mark_stale_if_needed_fails_the_source_still_in_progress() -> None:
    db = FakeDB()
    job = active_job(datetime.now(timezone.utc) - timedelta(minutes=5))

    await mark_stale_if_needed(db, job, stale_after_seconds=60)

    # Otherwise the source stays PROCESSING and the source list polls it forever.
    [statement] = db.statements
    compiled = statement.compile(dialect=postgresql.dialect())
    assert str(compiled).startswith("UPDATE sources SET status=")
    assert compiled.params["status"] == "FAILED"
    assert compiled.params["id_1"] == [job.source_id]
    assert compiled.params["status_1"] == ["PENDING", "PROCESSING"]


@pytest.mark.asyncio
async def test_mark_stale_if_needed_leaves_recent_job_active() -> None:
    db = FakeDB()
    job = active_job(datetime.now(timezone.utc))

    changed = await mark_stale_if_needed(db, job, stale_after_seconds=60)

    assert changed is False
    assert job.status == "TRANSCRIBING"
    assert db.commits == 0
    assert db.statements == []


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["PENDING", "QUEUED"])
async def test_mark_stale_if_needed_does_not_expire_waiting_jobs(status: str) -> None:
    db = FakeDB()
    job = active_job(datetime.now(timezone.utc) - timedelta(hours=1))
    job.status = status

    changed = await mark_stale_if_needed(db, job, stale_after_seconds=60)

    assert changed is False
    assert job.status == status
    assert db.commits == 0


@pytest.mark.asyncio
async def test_mark_stale_if_needed_ignores_terminal_job() -> None:
    db = FakeDB()
    job = active_job(datetime.now(timezone.utc) - timedelta(minutes=5))
    job.status = "COMPLETED"

    assert await mark_stale_if_needed(db, job, stale_after_seconds=1) is False


@pytest.mark.asyncio
async def test_worker_heartbeat_ticks_until_stopped() -> None:
    db = FakeDB()
    job = active_job(datetime.now(timezone.utc))
    stop = asyncio.Event()
    task = asyncio.create_task(
        _heartbeat_until_stopped(db, job, stop, interval_seconds=0.001)
    )

    await asyncio.sleep(0.005)
    stop.set()
    await task

    assert db.commits >= 1


@pytest.mark.asyncio
async def test_sweep_stale_jobs_marks_expired_active_jobs_and_fails_their_sources() -> None:
    job_id, source_id = uuid.uuid4(), uuid.uuid4()
    db = FakeDB(rows=[SimpleNamespace(id=job_id, source_id=source_id)])

    stale_ids = await sweep_stale_jobs(db, stale_after_seconds=60)

    assert stale_ids == [job_id]
    jobs_update, sources_update = db.statements
    jobs_sql = sql(jobs_update)
    assert jobs_sql.startswith("UPDATE ingestion_jobs SET")
    # The staleness check and the change are one statement, so a heartbeat that
    # lands first keeps the job alive.
    assert "coalesce(ingestion_jobs.heartbeat_at, ingestion_jobs.updated_at" in jobs_sql
    assert "RETURNING ingestion_jobs.id, ingestion_jobs.source_id" in jobs_sql
    params = jobs_update.compile(dialect=postgresql.dialect()).params
    assert params["status"] == "STALE"
    assert set(params["status_1"]) == {
        "DOWNLOADING", "TRANSCRIBING", "SEGMENTING", "CHUNKING",
        "EMBEDDING", "INDEXING", "CLEANING_UP",
    }
    cutoff = params["coalesce_1"]
    expected = datetime.now(timezone.utc) - timedelta(seconds=60)
    assert abs((cutoff - expected).total_seconds()) < 5
    assert sql(sources_update).startswith("UPDATE sources SET status=")
    assert db.commits == 1


@pytest.mark.asyncio
async def test_sweep_stale_jobs_with_nothing_stale_only_runs_the_job_update() -> None:
    db = FakeDB(rows=[])

    assert await sweep_stale_jobs(db, stale_after_seconds=60) == []
    assert len(db.statements) == 1
    assert db.commits == 1
