from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field


class AskQuestionRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
    space_id: uuid.UUID | None = None
    source_ids: list[uuid.UUID] | None = None
    limit: int = Field(default=5, ge=1, le=12)


class Playback(BaseModel):
    """How the browser can play a source next to a citation. The start time comes
    from the evidence itself."""

    kind: Literal["youtube", "audio"]
    url: str


class EvidenceHit(BaseModel):
    chunk_id: uuid.UUID
    source_id: uuid.UUID
    space_id: uuid.UUID | None
    source_title: str | None
    start_time_sec: Decimal
    end_time_sec: Decimal
    excerpt: str
    score: float
    confidence_label: str
    navigation_url: str | None = None
    playback: Playback | None = None
    # Words the model says it relied on, whether they are really in the chunk, and
    # when they are spoken. None when the item was not cited.
    quote: str | None = None
    quote_verified: bool | None = None
    quote_start_sec: Decimal | None = None
    # The whole chunk, for the model's prompt. Never serialized: API responses
    # and stored evidence keep the short excerpt.
    text: str | None = Field(default=None, exclude=True)


class AskQuestionResponse(BaseModel):
    answer: str
    evidence: list[EvidenceHit]
    insufficient_evidence: bool = False
