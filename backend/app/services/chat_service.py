import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.exceptions import ForbiddenException, NotFoundException, UnprocessableException
from app.models.chat_message import ChatMessage
from app.models.chat_session import ChatSession
from app.models.evidence_item import EvidenceItem
from app.models.knowledge_space import KnowledgeSpace
from app.schemas.chat import (
    ChatMessageCreate,
    ChatMessageOut,
    ChatSessionCreate,
    ChatSessionOut,
    EvidenceOut,
)
from app.services.citation_service import add_navigation_urls


def _message_out(message: ChatMessage, evidence: list[EvidenceItem]) -> ChatMessageOut:
    return ChatMessageOut(
        id=message.id,
        session_id=message.session_id,
        user_id=message.user_id,
        role=message.role,
        content=message.content,
        sequence_number=message.sequence_number,
        created_at=message.created_at,
        evidence=[EvidenceOut.model_validate(item) for item in evidence],
    )


class ChatService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def list_sessions(self, user_id: uuid.UUID, space_id: uuid.UUID | None = None):
        query = select(ChatSession).where(ChatSession.user_id == user_id)
        if space_id:
            await self._get_owned_space(user_id, space_id)
            query = query.where(ChatSession.space_id == space_id)
        result = await self.db.execute(query.order_by(ChatSession.updated_at.desc()))
        return [ChatSessionOut.model_validate(session) for session in result.scalars().all()]

    async def create_session(self, user_id: uuid.UUID, data: ChatSessionCreate) -> ChatSessionOut:
        await self._get_owned_space(user_id, data.space_id)
        session = ChatSession(user_id=user_id, space_id=data.space_id, title=data.title)
        self.db.add(session)
        await self.db.commit()
        await self.db.refresh(session)
        return ChatSessionOut.model_validate(session)

    async def get_session(self, user_id: uuid.UUID, session_id: uuid.UUID) -> ChatSessionOut:
        return ChatSessionOut.model_validate(await self._get_owned_session(user_id, session_id))

    async def delete_session(self, user_id: uuid.UUID, session_id: uuid.UUID) -> None:
        session = await self._get_owned_session(user_id, session_id)
        await self.db.delete(session)
        await self.db.commit()

    async def list_messages(self, user_id: uuid.UUID, session_id: uuid.UUID):
        await self._get_owned_session(user_id, session_id)
        result = await self.db.execute(
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id)
            .order_by(ChatMessage.sequence_number)
            .options(selectinload(ChatMessage.evidence_items))
        )
        messages = [
            _message_out(message, message.evidence_items) for message in result.scalars().all()
        ]
        # One lookup for the whole chat: its answers mostly cite the same sources.
        evidence = [item for message in messages for item in message.evidence]
        await add_navigation_urls(self.db, user_id, evidence)
        return messages

    async def add_message(
        self,
        user_id: uuid.UUID,
        session_id: uuid.UUID,
        data: ChatMessageCreate,
    ) -> ChatMessageOut:
        session = await self._get_owned_session(user_id, session_id)
        if data.evidence and data.role != "assistant":
            raise UnprocessableException("Evidence can only be attached to assistant messages")

        result = await self.db.execute(
            select(func.coalesce(func.max(ChatMessage.sequence_number), 0)).where(
                ChatMessage.session_id == session_id
            )
        )
        next_sequence = result.scalar_one() + 1
        message = ChatMessage(
            session_id=session_id,
            user_id=user_id,
            role=data.role,
            content=data.content,
            sequence_number=next_sequence,
        )
        self.db.add(message)
        await self.db.flush()

        # Evidence is numbered [E1], [E2]... in the answer, so its order has to
        # survive storage: each item is created a microsecond after the last.
        now = datetime.now(timezone.utc)
        items = [
            EvidenceItem(
                message_id=message.id,
                user_id=user_id,
                created_at=now + timedelta(microseconds=index),
                **evidence.model_dump(),
            )
            for index, evidence in enumerate(data.evidence)
        ]
        self.db.add_all(items)

        session.updated_at = message.created_at
        await self.db.commit()
        await self.db.refresh(message)
        saved = _message_out(message, items)
        await add_navigation_urls(self.db, user_id, saved.evidence)
        return saved

    async def _get_owned_session(self, user_id: uuid.UUID, session_id: uuid.UUID) -> ChatSession:
        result = await self.db.execute(select(ChatSession).where(ChatSession.id == session_id))
        session = result.scalar_one_or_none()
        if not session:
            raise NotFoundException("Chat session not found")
        if session.user_id != user_id:
            raise ForbiddenException("You do not own this chat session")
        return session

    async def _get_owned_space(self, user_id: uuid.UUID, space_id: uuid.UUID) -> KnowledgeSpace:
        result = await self.db.execute(select(KnowledgeSpace).where(KnowledgeSpace.id == space_id))
        space = result.scalar_one_or_none()
        if not space:
            raise NotFoundException("Knowledge space not found")
        if space.user_id != user_id:
            raise ForbiddenException("You do not own this space")
        return space
