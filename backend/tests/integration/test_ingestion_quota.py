"""The daily ingestion quota against real Postgres.

The quota must survive deleting a source: otherwise a user could add, transcribe
and delete in a loop.
"""

import uuid

import pytest
from sqlalchemy import delete, func, select

from app.core.exceptions import TooManyRequestsException
from app.db.session import AsyncSessionLocal
from app.models.ingestion_usage import IngestionUsage
from app.models.knowledge_space import KnowledgeSpace
from app.models.source import Source
from app.models.user import User
from app.schemas.sources import SourcePreviewResponse
from app.services import ingestion_service, quota_service

pytestmark = pytest.mark.integration


async def _user_with_space() -> tuple[uuid.UUID, uuid.UUID]:
    async with AsyncSessionLocal() as db:
        user = User(email=f"quota-{uuid.uuid4().hex[:8]}@example.com", password_hash="x", role="USER")
        db.add(user)
        await db.flush()
        space = KnowledgeSpace(user_id=user.id, name="Quota")
        db.add(space)
        await db.commit()
        return user.id, space.id


def _preview(url: str, seconds: int) -> SourcePreviewResponse:
    return SourcePreviewResponse(
        url=url,
        canonical_url=url,
        source_type="audio",
        title="Episode",
        creator_name=None,
        thumbnail_url=None,
        duration_sec=seconds,
        duration_label=None,
        publish_date=None,
        language="en",
        processing_estimate=None,
    )


async def test_the_quota_counts_sources_even_after_they_are_deleted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(quota_service.settings, "DAILY_SOURCE_LIMIT", 2)
    monkeypatch.setattr(quota_service.settings, "DAILY_AUDIO_MINUTES_LIMIT", 360)

    async def preview(url):
        return _preview(url, 600)

    monkeypatch.setattr(ingestion_service, "preview_source", preview)
    user_id, space_id = await _user_with_space()
    try:
        for n in (1, 2):
            async with AsyncSessionLocal() as db:
                await ingestion_service.create_source_and_enqueue(
                    db, user_id, f"https://example.com/{n}.mp3", space_id
                )

        # Delete both sources: their usage rows stay, with source_id cleared.
        async with AsyncSessionLocal() as db:
            await db.execute(delete(Source).where(Source.user_id == user_id))
            await db.commit()
            usage = (
                await db.execute(select(IngestionUsage).where(IngestionUsage.user_id == user_id))
            ).scalars().all()
        assert [(row.source_id, row.audio_seconds) for row in usage] == [(None, 600), (None, 600)]

        async with AsyncSessionLocal() as db:
            with pytest.raises(TooManyRequestsException) as raised:
                await ingestion_service.create_source_and_enqueue(
                    db, user_id, "https://example.com/3.mp3", space_id
                )
            assert raised.value.detail.startswith(
                "You have added 2 sources in the last 24 hours, the most allowed."
            )
            assert await db.scalar(
                select(func.count()).select_from(Source).where(Source.user_id == user_id)
            ) == 0
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(User).where(User.id == user_id))
            await db.commit()


async def test_the_measured_length_replaces_the_preview_length() -> None:
    user_id, space_id = await _user_with_space()
    try:
        async with AsyncSessionLocal() as db:
            source = Source(
                user_id=user_id,
                source_type="audio",
                source_url="https://example.com/m.mp3",
                canonical_url="https://example.com/m.mp3",
                language="en",
            )
            db.add(source)
            await db.flush()
            quota_service.record_ingestion(db, user_id, source.id, None)
            await db.commit()

            await quota_service.set_audio_seconds(db, source.id, 5400)
            await db.commit()

            seconds = await db.scalar(
                select(IngestionUsage.audio_seconds).where(IngestionUsage.source_id == source.id)
            )
        assert seconds == 5400
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(User).where(User.id == user_id))
            await db.commit()
