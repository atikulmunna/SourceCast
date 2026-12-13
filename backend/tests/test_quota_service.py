import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy.dialects import postgresql

from app.core.exceptions import TooManyRequestsException
from app.models.ingestion_usage import IngestionUsage
from app.services import quota_service

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)
USER = uuid.uuid4()


class Rows:
    def __init__(self, rows):
        self.rows = rows

    def all(self):
        return self.rows


class FakeDB:
    """Answers the row lock, then the usage query with `rows`."""

    def __init__(self, rows=()):
        self.rows = list(rows)
        self.statements = []
        self.added = []

    async def execute(self, statement):
        self.statements.append(statement)
        return Rows(self.rows)

    def add(self, value):
        self.added.append(value)


def usage(hours_ago: float, minutes: int | None):
    return SimpleNamespace(
        created_at=NOW - timedelta(hours=hours_ago),
        audio_seconds=None if minutes is None else minutes * 60,
    )


@pytest.fixture(autouse=True)
def limits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(quota_service.settings, "DAILY_SOURCE_LIMIT", 10)
    monkeypatch.setattr(quota_service.settings, "DAILY_AUDIO_MINUTES_LIMIT", 360)


async def check(db, minutes: int | None) -> None:
    await quota_service.check_ingestion_quota(
        db, USER, None if minutes is None else minutes * 60, now=NOW
    )


async def test_under_both_limits_passes_and_locks_the_user_row() -> None:
    db = FakeDB([usage(5, 60)])

    await check(db, 60)

    lock, query = (str(s.compile(dialect=postgresql.dialect())) for s in db.statements)
    assert lock.endswith("FOR UPDATE")
    assert "ingestion_usage.created_at >" in query


async def test_the_eleventh_source_in_24_hours_is_refused_until_the_oldest_ages_out() -> None:
    db = FakeDB([usage(23, 1)] + [usage(1, 1)] * 9)

    with pytest.raises(TooManyRequestsException) as raised:
        await check(db, 1)

    assert raised.value.status_code == 429
    assert raised.value.detail == (
        "You have added 10 sources in the last 24 hours, the most allowed. "
        "You can add more in 1 hour."
    )
    assert raised.value.headers == {"Retry-After": "3600"}


async def test_a_source_that_would_pass_the_minutes_limit_waits_for_enough_to_age_out() -> None:
    # 5 hours used; 90 more minutes would make 6 h 30 min, over 6 hours. Once the
    # two-hour source from 20 hours ago ages out (in 4 hours), it fits.
    db = FakeDB([usage(20, 120), usage(10, 180)])

    with pytest.raises(TooManyRequestsException) as raised:
        await check(db, 90)

    assert raised.value.detail == (
        "This source is 1 h 30 min long, and you have added 5 hours of audio in the "
        "last 24 hours; the limit is 6 hours. You can add more in 4 hours."
    )


async def test_a_source_that_exactly_fills_the_minutes_limit_passes() -> None:
    await check(FakeDB([usage(3, 300)]), 60)


async def test_a_source_of_unknown_length_is_refused_once_the_minutes_are_used_up() -> None:
    db = FakeDB([usage(23, 180), usage(2, 180)])

    with pytest.raises(TooManyRequestsException) as raised:
        await check(db, None)

    assert raised.value.detail == (
        "You have added 6 hours of audio in the last 24 hours, the most allowed. "
        "You can add more in 1 hour."
    )


async def test_a_source_of_unknown_length_passes_while_minutes_remain() -> None:
    await check(FakeDB([usage(2, 300), usage(1, None)]), None)


async def test_a_source_longer_than_the_daily_limit_is_refused_without_a_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(quota_service.settings, "DAILY_AUDIO_MINUTES_LIMIT", 60)

    with pytest.raises(TooManyRequestsException) as raised:
        await check(FakeDB(), 90)

    assert raised.value.detail == (
        "This source is 1 h 30 min long, more than the daily limit of 1 hour of audio."
    )
    assert raised.value.headers is None


async def test_with_both_limits_off_nothing_is_queried(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(quota_service.settings, "DAILY_SOURCE_LIMIT", 0)
    monkeypatch.setattr(quota_service.settings, "DAILY_AUDIO_MINUTES_LIMIT", 0)
    db = FakeDB([usage(1, 600)] * 50)

    await check(db, 600)

    assert db.statements == []


def test_record_ingestion_adds_a_usage_row_in_the_callers_transaction() -> None:
    db = FakeDB()
    source_id = uuid.uuid4()

    quota_service.record_ingestion(db, USER, source_id, 1800)

    [row] = db.added
    assert isinstance(row, IngestionUsage)
    assert (row.user_id, row.source_id, row.audio_seconds) == (USER, source_id, 1800)


async def test_set_audio_seconds_updates_the_sources_usage_row() -> None:
    db = FakeDB()
    source_id = uuid.uuid4()

    await quota_service.set_audio_seconds(db, source_id, 4321)

    compiled = db.statements[0].compile(dialect=postgresql.dialect())
    assert str(compiled).startswith("UPDATE ingestion_usage SET audio_seconds=")
    assert compiled.params["audio_seconds"] == 4321
    assert compiled.params["source_id_1"] == source_id
