"""Reading a chat back from real Postgres."""

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import delete, event

from app.db.session import AsyncSessionLocal, engine
from app.models.chat_session import ChatSession
from app.models.knowledge_space import KnowledgeSpace
from app.models.source import Source
from app.models.user import User
from app.schemas.chat import ChatMessageCreate, EvidenceCreate
from app.services.chat_service import ChatService

pytestmark = pytest.mark.integration


async def test_history_keeps_evidence_order_in_a_fixed_number_of_queries() -> None:
    async with AsyncSessionLocal() as db:
        user = User(email=f"chat-{uuid.uuid4().hex[:8]}@example.com", password_hash="x", role="USER")
        db.add(user)
        await db.flush()
        space = KnowledgeSpace(user_id=user.id, name="Chat")
        source = Source(
            user_id=user.id, source_type="youtube", source_url="https://youtu.be/dQw4w9WgXcQ", language="en"
        )
        db.add_all([space, source])
        await db.flush()
        session = ChatSession(user_id=user.id, space_id=space.id, title="Chat")
        db.add(session)
        await db.commit()
        user_id, session_id, source_id = user.id, session.id, source.id
        try:
            chat = ChatService(db)
            for turn in range(6):
                await chat.add_message(user_id, session_id, ChatMessageCreate(role="user", content="Q"))
                evidence = [
                    EvidenceCreate(
                        source_id=source_id, excerpt=f"{turn}-{n}", start_time_sec=Decimal(n),
                        end_time_sec=Decimal(n + 1), confidence_label="Low",
                    )
                    for n in range(5)
                ]
                saved = await chat.add_message(
                    user_id, session_id, ChatMessageCreate(role="assistant", content="A", evidence=evidence)
                )
                assert saved.evidence[3].navigation_url == "https://youtu.be/dQw4w9WgXcQ?t=3"

            queries: list[str] = []

            def count(conn, cursor, statement, *args):
                queries.append(statement)

            db.expunge_all()
            event.listen(engine.sync_engine, "before_cursor_execute", count)
            try:
                messages = await chat.list_messages(user_id, session_id)
            finally:
                event.remove(engine.sync_engine, "before_cursor_execute", count)

            assert [m.sequence_number for m in messages] == list(range(1, 13))
            for turn, message in enumerate(messages[1::2]):
                assert [item.excerpt for item in message.evidence] == [f"{turn}-{n}" for n in range(5)]
                assert message.evidence[0].navigation_url
            # The session, its messages, their evidence, the sources. It was 20 for
            # this chat, and grew with every message.
            assert len(queries) == 4
        finally:
            await db.execute(delete(User).where(User.id == user_id))
            await db.commit()
