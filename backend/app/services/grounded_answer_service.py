from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

from app.core.exceptions import UpstreamServiceException
from app.schemas.qa import AskQuestionResponse, EvidenceHit
from app.services.llm_provider import AnswerProvider, get_answer_provider
from app.services.prompt_service import INSUFFICIENT_MARKER, build_grounded_answer_messages
from app.services.quote_service import attach_quotes, drop_unknown_citations, split_answer
from app.services.retrieval_service import RetrievalService
from app.services.visible_answer import VisibleAnswer

NO_EVIDENCE_ANSWER = (
    "I could not find enough support for that in the selected sources. "
    "Try selecting more sources or asking a narrower question."
)

# Calibrated on the eval with voyage-4-lite (2026-11-14). Among top-5 results,
# about 75% of chunks scoring 0.60 or more were the expected moment, about half
# of chunks scoring 0.50 to 0.60, and few below 0.50.
HIGH_CONFIDENCE = 0.60
MEDIUM_CONFIDENCE = 0.50
# Evidence below this cosine similarity is not shown to the model. The lowest
# score of a relevant chunk in the eval was 0.30, so nothing relevant is lost.
SCORE_THRESHOLD = 0.28


def confidence_label(score: float) -> str:
    if score >= HIGH_CONFIDENCE:
        return "High"
    if score >= MEDIUM_CONFIDENCE:
        return "Medium"
    return "Low"


def is_insufficient(answer: str) -> bool:
    """True when the model replied with the insufficient-evidence marker."""
    return answer.strip().strip("*`'\".").upper().startswith(INSUFFICIENT_MARKER)


def excerpt(text: str, max_chars: int = 500) -> str:
    compact = " ".join(text.split())
    if len(compact) <= max_chars:
        return compact
    return compact[: max_chars - 3].rstrip() + "..."



def finish_answer(raw: str, evidence: list[EvidenceHit]) -> str:
    """The answer to show: its quotes moved onto the evidence they cite, and
    citations of evidence the model was never given removed."""
    answer, quotes = split_answer(raw)
    attach_quotes(evidence, quotes)
    answer = drop_unknown_citations(answer, len(evidence))
    if not answer:
        raise UpstreamServiceException("OpenRouter chat failed: the model returned an empty answer")
    return answer


def _no_answer() -> AskQuestionResponse:
    return AskQuestionResponse(answer=NO_EVIDENCE_ANSWER, evidence=[], insufficient_evidence=True)


def _response(raw: str, evidence: list[EvidenceHit]) -> AskQuestionResponse:
    if is_insufficient(raw):
        # Evidence the model judged irrelevant is not shown as support.
        return _no_answer()
    return AskQuestionResponse(answer=finish_answer(raw, evidence), evidence=evidence)


class GroundedAnswerService:
    def __init__(
        self,
        user_id: uuid.UUID,
        retrieval: RetrievalService | None = None,
        provider: AnswerProvider | None = None,
    ) -> None:
        self.retrieval = retrieval or RetrievalService(user_id=user_id)
        self.provider = provider or get_answer_provider()

    async def answer(
        self,
        question: str,
        *,
        space_id: uuid.UUID | None = None,
        source_ids: list[uuid.UUID] | None = None,
        limit: int = 5,
    ) -> AskQuestionResponse:
        evidence = await self._find_evidence(question, space_id, source_ids, limit)
        if not evidence:
            return _no_answer()
        raw = await self.provider.generate(build_grounded_answer_messages(question, evidence))
        return _response(raw, evidence)

    async def stream(
        self,
        question: str,
        *,
        space_id: uuid.UUID | None = None,
        source_ids: list[uuid.UUID] | None = None,
        limit: int = 5,
    ) -> AsyncIterator[str | AskQuestionResponse]:
        """Yield the answer's text as it is written, then the finished response.

        The response is what to keep: it has the evidence, and its answer has any
        unknown citations removed.
        """
        evidence = await self._find_evidence(question, space_id, source_ids, limit)
        if not evidence:
            yield _no_answer()
            return
        visible = VisibleAnswer()
        async for text in self.provider.stream(build_grounded_answer_messages(question, evidence)):
            if delta := visible.feed(text):
                yield delta
        yield _response(visible.raw, evidence)

    async def _find_evidence(
        self,
        question: str,
        space_id: uuid.UUID | None,
        source_ids: list[uuid.UUID] | None,
        limit: int,
    ) -> list[EvidenceHit]:
        hits = await self.retrieval.search(
            query_text=question,
            space_id=space_id,
            source_ids=source_ids,
            limit=limit,
            score_threshold=SCORE_THRESHOLD,
        )
        return [
            EvidenceHit(
                chunk_id=hit.chunk_id,
                source_id=hit.source_id,
                space_id=hit.space_id,
                source_title=hit.source_title,
                start_time_sec=hit.start_time_sec,
                end_time_sec=hit.end_time_sec,
                excerpt=excerpt(hit.text),
                score=round(hit.score, 4),
                confidence_label=confidence_label(hit.score),
                text=hit.text,
            )
            for hit in hits
        ]
