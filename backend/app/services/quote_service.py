"""Quotes that back an answer's citations, checked against the transcript.

The model ends its answer with a block the user never sees as text:

    QUOTES:
    [E1] "words copied from that evidence"

`split_answer` takes the block off, `attach_quotes` checks each quote against the
chunk it claims to come from, and `locate_quotes` finds when it is spoken. The
check ignores case, punctuation and spacing, which models tidy up, and nothing
else: a changed or missing word fails it.
"""

from __future__ import annotations

import logging
import re
import unicodedata
import uuid
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transcript_segment import TranscriptSegment
from app.schemas.qa import EvidenceHit

logger = logging.getLogger(__name__)

QUOTES_HEADER = "QUOTES:"
QUOTE_INSTRUCTIONS = f"""After the answer, write a line with only {QUOTES_HEADER} and below it one line for every evidence ID you cited, in this form:
[E1] "quote"
Each quote is one unbroken passage of 5 to 25 words that supports your statement, copied word for word from that evidence's transcript. Keep filler words and mistakes as they are; do not correct, shorten, join or translate."""

# Shorter than this (letters and digits only), a match says little.
MIN_QUOTE_CHARS = 8
MAX_QUOTE_CHARS = 500

_HEADER_RE = re.compile(r"^[ \t#*_>-]*quotes[ \t:*_]*$", re.IGNORECASE | re.MULTILINE)
_QUOTE_LINE_RE = re.compile(r"^[ \t*>\-•\d.]*\[E(\d+)\][ \t:*–—-]*(.+?)[ \t]*$", re.MULTILINE)
_CITATION_RE = re.compile(r"[ \t]*\[(E\d+(?:\s*[,;]\s*E\d+)*)\]")
_ELLIPSIS_RE = re.compile(r"\.{3,}|…")
_QUOTE_MARKS = "\"'“”‘’«»*` \t"


def split_answer(raw: str) -> tuple[str, dict[int, list[str]]]:
    """Return the answer without its quotes block, and the quotes per evidence number."""
    headers = list(_HEADER_RE.finditer(raw))
    if not headers:
        return raw.strip(), {}
    quotes: dict[int, list[str]] = {}
    for number, text in _QUOTE_LINE_RE.findall(raw[headers[-1].end() :]):
        quote = text.strip(_QUOTE_MARKS)[:MAX_QUOTE_CHARS]
        if quote:
            quotes.setdefault(int(number), []).append(quote)
    return raw[: headers[-1].start()].strip(), quotes


def drop_unknown_citations(answer: str, evidence_count: int) -> str:
    """Remove evidence IDs that were never given to the model, such as [E9] of 5."""

    def keep_known(match: re.Match[str]) -> str:
        ids = re.findall(r"E(\d+)", match.group(1))
        known = [number for number in ids if 1 <= int(number) <= evidence_count]
        if len(known) == len(ids):
            return match.group(0)
        logger.warning("Answer cited unknown evidence: %s of %d", match.group(1), evidence_count)
        if not known:
            return ""
        lead = match.group(0)[: match.group(0).index("[")]
        return f"{lead}[{', '.join(f'E{number}' for number in known)}]"

    return _CITATION_RE.sub(keep_known, answer)


def _letters(text: str) -> str:
    """Only letters and digits, casefolded. Works for scripts without spaces too."""
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def _find_quote(quote: str, letters: str) -> int | None:
    """Where the quote starts in `letters`. Parts around an ellipsis must follow in order."""
    parts = [part for part in (_letters(p) for p in _ELLIPSIS_RE.split(quote)) if part]
    if sum(len(part) for part in parts) < MIN_QUOTE_CHARS:
        return None
    first, position = None, 0
    for part in parts:
        found = letters.find(part, position)
        if found < 0:
            return None
        first = found if first is None else first
        position = found + len(part)
    return first


def quote_in_text(quote: str, text: str) -> bool:
    return _find_quote(quote, _letters(text)) is not None


def attach_quotes(evidence: list[EvidenceHit], quotes: dict[int, list[str]]) -> None:
    """Set each evidence item's quote, preferring one that is really in its chunk."""
    for number, candidates in quotes.items():
        if not 1 <= number <= len(evidence):
            continue
        item = evidence[number - 1]
        text = item.text or item.excerpt
        verified = next((quote for quote in candidates if quote_in_text(quote, text)), None)
        item.quote = verified or candidates[0]
        item.quote_verified = verified is not None
        if verified is None:
            logger.warning("Quote for evidence %d is not in its chunk", number)


async def locate_quotes(
    db: AsyncSession, user_id: uuid.UUID, evidence: list[EvidenceHit]
) -> None:
    """Set when each verified quote starts, from the transcript segments of its chunk.

    A chunk runs for minutes; the segment holding the quote's first word is
    seconds long, so playback can start at the words themselves.
    """
    for item in evidence:
        if not item.quote_verified:
            continue
        segments = (
            await db.execute(
                select(TranscriptSegment.start_time_sec, TranscriptSegment.text)
                .where(
                    TranscriptSegment.source_id == item.source_id,
                    TranscriptSegment.user_id == user_id,
                    TranscriptSegment.start_time_sec >= item.start_time_sec,
                    TranscriptSegment.start_time_sec < item.end_time_sec,
                )
                .order_by(TranscriptSegment.segment_index)
            )
        ).all()
        item.quote_start_sec = quote_start(item.quote, segments)


def quote_start(quote: str, segments: list) -> Decimal | None:
    """Start time of the segment in which the quote begins."""
    letters, starts = "", []
    for segment in segments:
        starts.append((len(letters), segment.start_time_sec))
        letters += _letters(segment.text)
    position = _find_quote(quote, letters)
    if position is None:
        return None
    return next(start for offset, start in reversed(starts) if offset <= position)
