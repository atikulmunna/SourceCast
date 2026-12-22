import uuid
from types import SimpleNamespace

import pytest

from app.services import queue_service


class Pool:
    def __init__(self):
        self.jobs = []
        self.closed = False

    async def enqueue_job(self, *args):
        self.jobs.append(args)
        return SimpleNamespace(job_id=f"task-{len(self.jobs)}")

    async def aclose(self):
        self.closed = True


@pytest.fixture
def pools(monkeypatch: pytest.MonkeyPatch) -> list[Pool]:
    opened: list[Pool] = []

    async def create_pool(redis_settings):
        opened.append(Pool())
        return opened[-1]

    monkeypatch.setattr(queue_service, "create_pool", create_pool)
    monkeypatch.setattr(queue_service, "_pool", None)
    return opened


async def test_jobs_share_one_pool_until_it_is_closed(pools: list[Pool]) -> None:
    job, source, user = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()

    assert await queue_service.enqueue_ingestion(job, source, user) == "task-1"
    assert await queue_service.enqueue_ingestion(job, source, user) == "task-2"

    [pool] = pools
    assert pool.jobs[0] == ("ingest_source", str(job), str(source), str(user))
    await queue_service.close_queue()
    assert pool.closed is True
    await queue_service.enqueue_ingestion(job, source, user)
    assert len(pools) == 2


async def test_a_failed_connection_is_tried_again_on_the_next_job(
    pools: list[Pool], monkeypatch: pytest.MonkeyPatch
) -> None:
    working = queue_service.create_pool

    async def refused(redis_settings):
        raise ConnectionError("refused")

    monkeypatch.setattr(queue_service, "create_pool", refused)
    with pytest.raises(ConnectionError):
        await queue_service.enqueue_ingestion(uuid.uuid4(), uuid.uuid4(), uuid.uuid4())

    monkeypatch.setattr(queue_service, "create_pool", working)
    assert await queue_service.enqueue_ingestion(uuid.uuid4(), uuid.uuid4(), uuid.uuid4())


async def test_closing_a_queue_that_was_never_used_does_nothing(pools: list[Pool]) -> None:
    await queue_service.close_queue()
    assert pools == []
