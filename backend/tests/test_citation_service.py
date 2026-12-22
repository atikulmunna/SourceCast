from decimal import Decimal
from types import SimpleNamespace
import uuid

import pytest

from app.schemas.qa import Playback
from app.services.citation_service import (
    add_navigation_urls,
    build_playback,
    build_timestamp_url,
)


def test_youtube_timestamp_url_preserves_existing_query_parameters() -> None:
    assert build_timestamp_url(
        "https://www.youtube.com/watch?v=abc123&list=research",
        "youtube",
        Decimal("83.900"),
    ) == "https://www.youtube.com/watch?v=abc123&list=research&t=83"


def test_youtube_short_url_gains_timestamp_parameter() -> None:
    assert build_timestamp_url("https://youtu.be/abc123", "youtube", 42) == (
        "https://youtu.be/abc123?t=42"
    )


def test_youtube_timestamp_replaces_existing_offset_and_clamps_negative_values() -> None:
    assert build_timestamp_url("https://youtu.be/abc123?t=80", "youtube", -2) == (
        "https://youtu.be/abc123?t=0"
    )


def test_non_youtube_url_is_preserved() -> None:
    url = "https://example.com/episode.mp3?download=1"
    assert build_timestamp_url(url, "audio", 42) == url


def test_missing_source_url_has_no_navigation_target() -> None:
    assert build_timestamp_url(None, "youtube", 42) is None


@pytest.mark.parametrize(
    "url",
    [
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=research",
        "https://youtu.be/dQw4w9WgXcQ?t=80",
        "https://www.youtube.com/shorts/dQw4w9WgXcQ",
    ],
)
def test_youtube_sources_play_in_the_privacy_enhanced_embed(url: str) -> None:
    assert build_playback(url, "youtube") == Playback(
        kind="youtube", url="https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ"
    )


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/episode.mp3",
        "https://example.com/episode.MP3?download=1&token=a%2Fb",
        "https://cdn.example.com/a/b/talk.m4a",
    ],
)
def test_direct_audio_links_play_from_their_own_url(url: str) -> None:
    # yt-dlp types a link with a query string as "podcast"; the path decides.
    assert build_playback(url, "podcast") == Playback(kind="audio", url=url)


def test_an_audio_links_own_fragment_is_dropped() -> None:
    assert build_playback("https://example.com/a.mp3#t=5", "audio") == Playback(
        kind="audio", url="https://example.com/a.mp3"
    )


@pytest.mark.parametrize(
    ("url", "source_type"),
    [
        (None, "youtube"),
        ("https://www.ted.com/talks/some_talk", "podcast"),
        ("https://example.com/feed.xml", "podcast"),
        ("https://www.youtube.com/@channel", "youtube"),
        ('https://youtu.be/"><script>', "youtube"),
        ("file:///etc/passwd.mp3", "audio"),
        ("javascript:alert(1)//a.mp3", "audio"),
    ],
)
def test_other_sources_have_no_player(url: str | None, source_type: str) -> None:
    assert build_playback(url, source_type) is None


class Result:
    def __init__(self, sources):
        self.sources = sources

    def scalars(self):
        return self

    def all(self):
        return self.sources


class DB:
    def __init__(self, sources):
        self.sources = sources

    async def execute(self, statement):
        return Result(self.sources)


@pytest.mark.asyncio
async def test_add_navigation_urls_enriches_known_owned_sources() -> None:
    source_id = uuid.uuid4()
    evidence = SimpleNamespace(
        source_id=source_id,
        start_time_sec=Decimal("75.2"),
        navigation_url=None,
    )
    source = SimpleNamespace(
        id=source_id,
        source_type="youtube",
        source_url="https://youtu.be/abc123",
        canonical_url=None,
    )

    assert await add_navigation_urls(DB([source]), uuid.uuid4(), [evidence]) == [evidence]
    assert evidence.navigation_url == "https://youtu.be/abc123?t=75"
    assert evidence.playback.kind == "youtube"


@pytest.mark.asyncio
async def test_audio_plays_the_url_the_user_added_when_the_canonical_page_is_not_audio() -> None:
    source_id = uuid.uuid4()
    evidence = SimpleNamespace(source_id=source_id, start_time_sec=Decimal("5"), navigation_url=None)
    source = SimpleNamespace(
        id=source_id,
        source_type="audio",
        source_url="https://cdn.example.com/episode.mp3",
        canonical_url="https://example.com/episodes/1",
    )

    await add_navigation_urls(DB([source]), uuid.uuid4(), [evidence])

    assert evidence.playback == Playback(kind="audio", url="https://cdn.example.com/episode.mp3")


@pytest.mark.asyncio
async def test_add_navigation_urls_skips_lookup_without_source_ids() -> None:
    evidence = SimpleNamespace(source_id=None, navigation_url=None)

    assert await add_navigation_urls(None, uuid.uuid4(), [evidence]) == [evidence]
    assert evidence.navigation_url is None


@pytest.mark.asyncio
async def test_the_link_goes_to_the_quoted_words_when_they_were_found() -> None:
    source_id = uuid.uuid4()
    evidence = SimpleNamespace(
        source_id=source_id,
        start_time_sec=Decimal("75.2"),
        quote_start_sec=Decimal("131.9"),
        navigation_url=None,
    )
    source = SimpleNamespace(
        id=source_id, source_type="youtube", source_url="https://youtu.be/abc123", canonical_url=None
    )

    await add_navigation_urls(DB([source]), uuid.uuid4(), [evidence])

    assert evidence.navigation_url == "https://youtu.be/abc123?t=131"
