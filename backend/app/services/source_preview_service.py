"""
Source preview service.

Uses yt-dlp to extract metadata from a URL (YouTube, podcast RSS, direct audio)
without downloading the media. Returns metadata and a processing time estimate.
"""

import asyncio
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlencode

import httpx
import yt_dlp

from app.core.config import settings
from app.core.exceptions import UnprocessableException
from app.schemas.sources import ProcessingEstimate, SourcePreviewResponse
from app.services.source_limits import SourceTooLongError, check_duration
from app.services.url_guard import UnsafeUrlError, check_public_url
from app.services.youtube_caption_service import extract_youtube_video_id
from app.services.ytdlp_errors import format_ytdlp_error, is_youtube_bot_check_error

# Duration threshold above which we show a long-content warning (2 hours)
LONG_CONTENT_THRESHOLD_SEC = 7200

# A URL path ending in one of these is a direct link to an audio file.
AUDIO_EXTENSIONS = (".mp3", ".m4a", ".ogg", ".opus", ".wav", ".flac", ".aac")


def _with_cookiefile(opts: dict[str, Any]) -> dict[str, Any]:
    """Attach a yt-dlp cookies file when configured for hosted extraction."""
    if settings.YTDLP_COOKIES_FILE:
        opts = {**opts, "cookiefile": settings.YTDLP_COOKIES_FILE}
    if settings.YTDLP_PROXY_URL:
        opts = {**opts, "proxy": settings.YTDLP_PROXY_URL}
    return opts


def _build_ydl_opts() -> dict[str, Any]:
    """Build yt-dlp options for metadata-only extraction."""
    return _with_cookiefile(
        {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "noplaylist": True,
            "extract_flat": False,
            "playlistend": 1,
        }
    )


def _format_duration(seconds: int) -> str:
    """Format seconds as 'Xh Ym Zs' label."""
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    parts = []
    if h:
        parts.append(f"{h}h")
    if m:
        parts.append(f"{m}m")
    if s or not parts:
        parts.append(f"{s}s")
    return " ".join(parts)


def _format_estimate(estimated_seconds: int) -> str:
    """Format estimated seconds as a human-readable label like '~12 min'."""
    if estimated_seconds < 60:
        return f"~{estimated_seconds}s"
    minutes = estimated_seconds // 60
    if minutes < 60:
        return f"~{minutes} min"
    hours = minutes // 60
    rem_min = minutes % 60
    if rem_min:
        return f"~{hours}h {rem_min}m"
    return f"~{hours}h"


def _detect_source_type(url: str, info: dict[str, Any]) -> str:
    """Detect source type from URL and yt-dlp info."""
    extractor = (info.get("extractor") or "").lower()
    if "youtube" in extractor or "youtu.be" in url:
        return "youtube"
    # Check if it looks like a direct audio file
    if url.lower().endswith(AUDIO_EXTENSIONS):
        return "audio"
    return "podcast"


def _build_canonical_url(info: dict[str, Any], original_url: str) -> str | None:
    """Build canonical URL from yt-dlp info."""
    webpage_url = info.get("webpage_url")
    if webpage_url:
        return webpage_url
    return original_url


async def _preview_youtube_oembed(url: str) -> SourcePreviewResponse:
    video_id = extract_youtube_video_id(url)
    canonical_url = f"https://www.youtube.com/watch?v={video_id}" if video_id else url
    endpoint = "https://www.youtube.com/oembed?" + urlencode(
        {"url": canonical_url, "format": "json"}
    )

    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(endpoint)
            response.raise_for_status()
            payload = response.json()
    except httpx.HTTPError as exc:
        raise UnprocessableException(format_ytdlp_error(exc, "extract metadata from this URL")) from exc

    return SourcePreviewResponse(
        url=url,
        canonical_url=canonical_url,
        source_type="youtube",
        title=payload.get("title"),
        creator_name=payload.get("author_name"),
        thumbnail_url=payload.get("thumbnail_url"),
        duration_sec=None,
        duration_label=None,
        publish_date=None,
        language=None,
        processing_estimate=None,
    )


class UnsuitableLinkError(Exception):
    """The link does not lead to exactly one recording."""


def _extract_info(url: str) -> dict[str, Any]:
    """Blocking yt-dlp metadata lookup. Call it through asyncio.to_thread so the
    API's event loop keeps serving other requests while a slow site responds."""
    # A flat listing of at most two entries: enough to tell one recording from
    # several, without looking up every episode of a feed.
    listing = {"extract_flat": "in_playlist", "playlistend": 2}
    with yt_dlp.YoutubeDL({**_build_ydl_opts(), **listing}) as ydl:
        info = ydl.extract_info(url, download=False)
    if info.get("_type") not in ("playlist", "multi_video"):
        return info

    entries = list(info.get("entries") or [])
    if not entries:
        raise UnsuitableLinkError("No audio or video was found at this link.")
    if len(entries) > 1:
        raise UnsuitableLinkError(
            "This link has several recordings. Use the link to a single episode or video."
        )
    # A page around one recording: describe the recording, link to the page.
    with yt_dlp.YoutubeDL(_build_ydl_opts()) as ydl:
        page = ydl.extract_info(url, download=False)
    recording = next(iter(page.get("entries") or []), None) or {}
    return {**page, **recording, "webpage_url": page.get("webpage_url")}


def estimate_processing_seconds(duration_sec: int) -> int:
    """Rough end-to-end time for hosted transcription and indexing.

    Measured on a one-hour talk: about a minute in total (audio prep 11 s,
    transcription 32 s, plus download and indexing). YouTube sources with
    captions are faster still.
    """
    return 30 + duration_sec // 60


async def preview_source(url: str) -> SourcePreviewResponse:
    """
    Extract metadata from a URL using yt-dlp.
    Returns preview metadata including processing time estimate.
    """
    # Before yt-dlp touches the URL. Create runs this preview too.
    try:
        await check_public_url(url)
    except UnsafeUrlError as exc:
        raise UnprocessableException(str(exc)) from exc
    try:
        info = await asyncio.to_thread(_extract_info, url)
    except yt_dlp.utils.DownloadError as exc:
        if is_youtube_bot_check_error(exc) and extract_youtube_video_id(url):
            return await _preview_youtube_oembed(url)
        raise UnprocessableException(
            format_ytdlp_error(exc, "extract metadata from this URL")
        ) from exc
    except UnsuitableLinkError as exc:
        raise UnprocessableException(str(exc)) from exc
    except Exception as exc:
        raise UnprocessableException(
            f"Unexpected error previewing source: {exc}"
        ) from exc

    # Some sites give fractions of a second.
    duration = info.get("duration")
    duration_sec = round(duration) if isinstance(duration, int | float) else None
    # Create runs this preview too, so a source known to be too long is refused
    # before it is saved or queued.
    try:
        check_duration(duration_sec)
    except SourceTooLongError as exc:
        raise UnprocessableException(str(exc)) from exc
    source_type = _detect_source_type(url, info)
    canonical_url = _build_canonical_url(info, url)

    # Build processing estimate
    estimate: ProcessingEstimate | None = None
    if duration_sec is not None:
        est_sec = estimate_processing_seconds(duration_sec)
        estimate = ProcessingEstimate(
            estimated_seconds=est_sec,
            estimated_label=_format_estimate(est_sec),
            is_long_content=duration_sec >= LONG_CONTENT_THRESHOLD_SEC,
        )

    # Parse publish date
    upload_date = info.get("upload_date")  # YYYYMMDD string
    publish_date: datetime | None = None
    if upload_date and len(upload_date) == 8:
        try:
            publish_date = datetime(
                int(upload_date[:4]),
                int(upload_date[4:6]),
                int(upload_date[6:8]),
                tzinfo=UTC,
            )
        except ValueError:
            pass

    return SourcePreviewResponse(
        url=url,
        canonical_url=canonical_url,
        source_type=source_type,
        # Cut to what the source columns hold.
        title=(info.get("title") or "")[:500] or None,
        creator_name=(info.get("uploader") or info.get("channel") or "")[:255] or None,
        thumbnail_url=info.get("thumbnail"),
        duration_sec=duration_sec,
        duration_label=_format_duration(duration_sec) if duration_sec else None,
        publish_date=publish_date,
        language=info.get("language"),
        processing_estimate=estimate,
    )
