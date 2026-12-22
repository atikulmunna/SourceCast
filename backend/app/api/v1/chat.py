import json
import logging
import uuid

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import StreamingResponse

from app.api.deps import CurrentUser, DBDep
from app.api.rate_limit import AskLimit
from app.schemas.chat import (
    ChatMessageCreate,
    ChatMessageOut,
    ChatSessionCreate,
    ChatSessionOut,
    ChatTurnRequest,
)
from app.services import spend_tracker
from app.services.chat_service import ChatService
from app.services.streamed_chat_service import StreamedChatService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chat", tags=["chat"])

CHAT_FAILED_MESSAGE = "Something went wrong while answering. Please ask again."


@router.get("/sessions", response_model=list[ChatSessionOut])
async def list_sessions(current_user: CurrentUser, db: DBDep, space_id: uuid.UUID | None = None):
    return await ChatService(db).list_sessions(current_user.id, space_id)


@router.post("/sessions", response_model=ChatSessionOut, status_code=status.HTTP_201_CREATED)
async def create_session(data: ChatSessionCreate, current_user: CurrentUser, db: DBDep):
    return await ChatService(db).create_session(current_user.id, data)


@router.get("/sessions/{session_id}", response_model=ChatSessionOut)
async def get_session(session_id: uuid.UUID, current_user: CurrentUser, db: DBDep):
    return await ChatService(db).get_session(current_user.id, session_id)


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_session(session_id: uuid.UUID, current_user: CurrentUser, db: DBDep) -> None:
    await ChatService(db).delete_session(current_user.id, session_id)


@router.get("/sessions/{session_id}/messages", response_model=list[ChatMessageOut])
async def list_messages(session_id: uuid.UUID, current_user: CurrentUser, db: DBDep):
    return await ChatService(db).list_messages(current_user.id, session_id)


@router.post(
    "/sessions/{session_id}/messages",
    response_model=ChatMessageOut,
    status_code=status.HTTP_201_CREATED,
)
async def add_message(
    session_id: uuid.UUID,
    data: ChatMessageCreate,
    current_user: CurrentUser,
    db: DBDep,
):
    return await ChatService(db).add_message(current_user.id, session_id, data)


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


@router.post("/sessions/{session_id}/ask", dependencies=[AskLimit])
async def ask_session(
    session_id: uuid.UUID,
    data: ChatTurnRequest,
    current_user: CurrentUser,
    db: DBDep,
) -> StreamingResponse:
    # Before the stream starts, so a missing or foreign session is a plain 404 or 403.
    await ChatService(db).get_session(current_user.id, session_id)

    def event(name: str, **fields) -> str:
        return _sse(name, {"event": name, "session_id": str(session_id), **fields})

    async def event_generator():
        yield event("chat.started")
        try:
            # Inside the stream, which runs after this route function has returned.
            with spend_tracker.track(f"chat user={current_user.id} session={session_id}"):
                async for item in StreamedChatService(db).stream(current_user.id, session_id, data):
                    if isinstance(item, str):
                        yield event("chat.delta", content=item)
                        continue
                    yield event(
                        "chat.completed",
                        user_message=item.user_message.model_dump(mode="json"),
                        assistant_message=item.assistant_message.model_dump(mode="json"),
                        insufficient_evidence=item.insufficient_evidence,
                    )
        except Exception as exc:
            # The response already started as a 200, so the error has to be an event.
            logger.exception("Chat answer failed for session %s", session_id)
            detail = exc.detail if isinstance(exc, HTTPException) else None
            yield event("chat.error", message=detail or CHAT_FAILED_MESSAGE)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
