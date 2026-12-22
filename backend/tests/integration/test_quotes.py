"""Finding when a quote is spoken, against real Postgres."""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import delete

from app.db.session import AsyncSessionLocal
from app.models.source import Source
from app.models.transcript_segment import TranscriptSegment
from app.models.user import User
from app.schemas.qa import EvidenceHit
from app.services.quote_service import locate_quotes

pytestmark = pytest.mark.integration

LINES = ["so how much does it cost", "well it cost about", "two million dollars", "so how much does it cost"]


def _evidence(source_id: uuid.UUID, quote: str, verified: bool, start: int = 0) -> EvidenceHit:
    return EvidenceHit(
        chunk_id=uuid.uuid4(), source_id=source_id, space_id=None, source_title=None,
        start_time_sec=Decimal(start), end_time_sec=Decimal(40), excerpt="x", score=0.5,
        confidence_label="Medium", quote=quote, quote_verified=verified,
    )


async def test_quotes_are_located_in_the_users_own_transcript_only() -> None:
    async with AsyncSessionLocal() as db:
        user = User(email=f"quote-{uuid.uuid4().hex[:8]}@example.com", password_hash="x", role="USER")
        db.add(user)
        await db.flush()
        source = Source(
            user_id=user.id, source_type="audio", source_url="https://example.com/q.mp3",
            canonical_url="https://example.com/q.mp3", language="en",
        )
        db.add(source)
        await db.flush()
        for index, text in enumerate(LINES):
            db.add(
                TranscriptSegment(
                    source_id=source.id, user_id=user.id, segment_index=index, text=text,
                    start_time_sec=Decimal(index * 10), end_time_sec=Decimal(index * 10 + 10),
                )
            )
        await db.commit()
        try:
            found = _evidence(source.id, "cost about two million dollars", True)
            # The same words are said twice; the passage decides which one is meant.
            later = _evidence(source.id, "how much does it cost", True, start=20)
            unverified = _evidence(source.id, "cost about two million dollars", False)
            await locate_quotes(db, user.id, [found, later, unverified])
            assert found.quote_start_sec == Decimal("10.000")
            assert later.quote_start_sec == Decimal("30.000")
            assert unverified.quote_start_sec is None

            someone_else = _evidence(source.id, "cost about two million dollars", True)
            await locate_quotes(db, uuid.uuid4(), [someone_else])
            assert someone_else.quote_start_sec is None
        finally:
            await db.execute(delete(User).where(User.id == user.id))
            await db.commit()
