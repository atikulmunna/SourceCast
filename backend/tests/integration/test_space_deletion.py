"""Deleting a space, against real Postgres and Qdrant."""

import uuid

import pytest
from qdrant_client.models import FieldCondition, Filter, MatchValue, PointStruct
from sqlalchemy import delete, select

from app.core.config import settings
from app.db.session import AsyncSessionLocal
from app.models.knowledge_space import KnowledgeSpace
from app.models.source import Source
from app.models.source_space import SourceSpace
from app.models.user import User
from app.services import embedding_service, qdrant_service
from app.services.space_service import SpaceService

pytestmark = pytest.mark.integration

COLLECTION = f"source_chunks_test_{uuid.uuid4().hex[:8]}"


async def _vectors(source_id: uuid.UUID) -> int:
    count = await qdrant_service.get_client().count(
        COLLECTION,
        count_filter=Filter(must=[FieldCondition(key="source_id", match=MatchValue(value=str(source_id)))]),
        exact=True,
    )
    return count.count


async def test_deleting_a_space_removes_only_the_sources_it_alone_had(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "EMBEDDING_DIMENSIONS", 4)
    monkeypatch.setattr(embedding_service, "collection_name", lambda: COLLECTION)
    await qdrant_service.ensure_collection(COLLECTION, 4)
    async with AsyncSessionLocal() as db:
        user = User(email=f"space-{uuid.uuid4().hex[:8]}@example.com", password_hash="x", role="USER")
        db.add(user)
        await db.flush()
        going = KnowledgeSpace(user_id=user.id, name="Going")
        staying = KnowledgeSpace(user_id=user.id, name="Staying")
        db.add_all([going, staying])
        sources = {
            name: Source(
                user_id=user.id, source_type="audio", source_url=f"https://example.com/{name}.mp3",
                canonical_url=f"https://example.com/{name}.mp3", language="en",
            )
            for name in ("only_here", "in_both", "elsewhere")
        }
        db.add_all(sources.values())
        await db.flush()
        for name, space in (
            ("only_here", going), ("in_both", going), ("in_both", staying), ("elsewhere", staying),
        ):
            db.add(SourceSpace(source_id=sources[name].id, space_id=space.id, user_id=user.id))
        await db.commit()
        ids = {name: source.id for name, source in sources.items()}
        await qdrant_service.upsert_points(
            COLLECTION,
            [
                PointStruct(id=str(uuid.uuid4()), vector=[0.1, 0.2, 0.3, 0.4], payload={"source_id": str(i)})
                for i in ids.values()
            ],
        )
        try:
            await SpaceService(db).delete_space(user.id, going.id)

            left = (await db.execute(select(Source.id).where(Source.user_id == user.id))).scalars()
            assert set(left) == {ids["in_both"], ids["elsewhere"]}
            assert [await _vectors(ids[name]) for name in ids] == [0, 1, 1]
            spaces = await db.execute(select(KnowledgeSpace.name).where(KnowledgeSpace.user_id == user.id))
            assert spaces.scalars().all() == ["Staying"]
        finally:
            await qdrant_service.get_client().delete_collection(COLLECTION)
            await db.execute(delete(User).where(User.id == user.id))
            await db.commit()
