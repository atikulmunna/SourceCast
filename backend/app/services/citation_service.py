from __future__ import annotations

import re
from decimal import Decimal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.source import Source
from app.schemas.qa import Playback
from app.services.source_preview_service import AUDIO_EXTENSIONS
from app.services.youtube_caption_service import extract_youtube_video_id

_YOUTUBE_ID = re.compile(r"[A-Za-z0-9_-]{6,20}")


def build_timestamp_url(
    source_url: str | None,
    source_type: str | None,
    start_time_sec: Decimal | float | int,
) -> str | None:
    if not source_url:
        return None

    if source_type != "youtube":
        return source_url

    parts = urlsplit(source_url)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query["t"] = str(max(0, int(start_time_sec)))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


def build_playback(source_url: str | None, source_type: str | None) -> Playback | None:
    """How a citation from this source can be played in the page, if at all.

    Audio is deleted after transcription, so playback uses the original source:
    YouTube's embed, or the audio file itself for a direct link. Anything else
    (a podcast page, a feed) only gets its link.
    """
    if not source_url:
        return None
    if source_type == "youtube":
        video_id = extract_youtube_video_id(source_url)
        if not video_id or not _YOUTUBE_ID.fullmatch(video_id):
            return None
        return Playback(kind="youtube", url=f"https://www.youtube-nocookie.com/embed/{video_id}")

    parts = urlsplit(source_url)
    if parts.scheme.lower() not in ("http", "https"):
        return None
    if not parts.path.lower().endswith(AUDIO_EXTENSIONS):
        return None
    return Playback(kind="audio", url=urlunsplit(parts._replace(fragment="")))


async def add_navigation_urls(
    db: AsyncSession,
    user_id,
    evidence_items: list,
) -> list:
    source_ids = {item.source_id for item in evidence_items if item.source_id}
    if not source_ids:
        return evidence_items

    result = await db.execute(
        select(Source).where(Source.id.in_(source_ids), Source.user_id == user_id)
    )
    sources = {source.id: source for source in result.scalars().all()}
    for item in evidence_items:
        source = sources.get(item.source_id)
        if source:
            item.navigation_url = build_timestamp_url(
                source.canonical_url or source.source_url,
                source.source_type,
                # The quoted words when they were found, else the passage.
                start if (start := getattr(item, "quote_start_sec", None)) is not None
                else item.start_time_sec,
            )
            # The canonical URL of an audio file can be the page around it.
            item.playback = build_playback(
                source.canonical_url, source.source_type
            ) or build_playback(source.source_url, source.source_type)
    return evidence_items
