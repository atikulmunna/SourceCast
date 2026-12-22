from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass

from app.schemas.chat import ChatMessageCreate, ChatMessageOut, ChatTurnRequest, EvidenceCreate
from app.schemas.qa import AskQuestionResponse
from app.services.chat_service import ChatService
from app.services.grounded_answer_service import GroundedAnswerService
from app.services.quote_service import locate_quotes


@dataclass
class CompletedChatTurn:
    user_message: ChatMessageOut
    assistant_message: ChatMessageOut
    insufficient_evidence: bool


class StreamedChatService:
    def __init__(self, db, answer_service_factory=GroundedAnswerService):
        self.chat = ChatService(db)
        self.answer_service_factory = answer_service_factory

    async def stream(
        self,
        user_id: uuid.UUID,
        session_id: uuid.UUID,
        data: ChatTurnRequest,
    ) -> AsyncIterator[str | CompletedChatTurn]:
        """Yield the answer's text as it is written, then the saved turn.

        The question is saved together with its answer, so a failed or abandoned
        turn leaves no unanswered question behind and can simply be asked again.
        """
        session = await self.chat.get_session(user_id, session_id)
        response: AskQuestionResponse | None = None
        async for item in self.answer_service_factory(user_id=user_id).stream(
            data.question,
            space_id=session.space_id,
            source_ids=data.source_ids,
            limit=data.limit,
        ):
            if isinstance(item, str):
                yield item
            else:
                response = item
        yield await self._save(user_id, session_id, data.question, response)

    async def _save(
        self,
        user_id: uuid.UUID,
        session_id: uuid.UUID,
        question: str,
        response: AskQuestionResponse,
    ) -> CompletedChatTurn:
        await locate_quotes(self.chat.db, user_id, response.evidence)
        evidence = [
            EvidenceCreate(
                source_id=item.source_id,
                chunk_id=item.chunk_id,
                excerpt=item.excerpt,
                source_title=item.source_title,
                start_time_sec=item.start_time_sec,
                end_time_sec=item.end_time_sec,
                relevance_score=item.score,
                confidence_label=item.confidence_label,
                quote=item.quote,
                quote_verified=item.quote_verified,
                quote_start_sec=item.quote_start_sec,
            )
            for item in response.evidence
        ]
        return CompletedChatTurn(
            user_message=await self.chat.add_message(
                user_id, session_id, ChatMessageCreate(role="user", content=question)
            ),
            assistant_message=await self.chat.add_message(
                user_id,
                session_id,
                ChatMessageCreate(role="assistant", content=response.answer, evidence=evidence),
            ),
            insufficient_evidence=response.insufficient_evidence,
        )
