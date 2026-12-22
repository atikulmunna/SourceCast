import asyncio
import time

import pytest

from app.core.exceptions import UnprocessableException
from app.services import source_preview_service


class FakeYoutubeDL:
    def __init__(self, options):
        self.options = options

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return None

    def extract_info(self, url: str, download: bool):
        return {
            "extractor": "youtube",
            "webpage_url": "https://youtube.com/watch?v=canonical",
            "title": "Interview",
            "uploader": "Researcher",
            "thumbnail": "https://example.com/thumb.jpg",
            "duration": 7200,
            "upload_date": "20260530",
            "language": "en",
        }


@pytest.mark.asyncio
async def test_preview_source_estimates_from_duration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(source_preview_service.yt_dlp, "YoutubeDL", FakeYoutubeDL)

    result = await source_preview_service.preview_source("https://youtube.com/watch?v=original")

    assert result.source_type == "youtube"
    assert result.title == "Interview"
    assert result.canonical_url == "https://youtube.com/watch?v=canonical"
    # Two hours: 30 s overhead plus a second per minute of audio.
    assert result.processing_estimate.estimated_seconds == 150
    assert result.processing_estimate.estimated_label == "~2 min"
    assert result.processing_estimate.is_long_content is True



@pytest.mark.asyncio
async def test_preview_source_does_not_block_the_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """yt-dlp does blocking network I/O. While it runs, the API's event loop must
    keep serving other requests."""
    ticks = 0
    ticks_during_extract = []

    class SlowYoutubeDL(FakeYoutubeDL):
        def extract_info(self, url: str, download: bool):
            before = ticks
            time.sleep(0.3)  # a slow site; real yt-dlp blocks the same way
            ticks_during_extract.append(ticks - before)
            return super().extract_info(url, download)

    async def ticker(stop: asyncio.Event) -> None:
        nonlocal ticks
        while not stop.is_set():
            ticks += 1
            await asyncio.sleep(0.01)

    monkeypatch.setattr(source_preview_service.yt_dlp, "YoutubeDL", SlowYoutubeDL)
    stop = asyncio.Event()
    ticking = asyncio.create_task(ticker(stop))
    await asyncio.sleep(0)  # let the ticker start

    await source_preview_service.preview_source("https://youtube.com/watch?v=original")
    stop.set()
    await ticking

    # Blocking the loop would freeze the ticker for the whole 0.3 s (0 ticks).
    assert ticks_during_extract[0] >= 5


class FourHourYoutubeDL(FakeYoutubeDL):
    def extract_info(self, url: str, download: bool):
        return {**super().extract_info(url, download), "duration": 4 * 3600}


@pytest.mark.asyncio
async def test_preview_source_refuses_a_source_over_the_maximum_duration(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(source_preview_service.yt_dlp, "YoutubeDL", FourHourYoutubeDL)
    monkeypatch.setattr(source_preview_service.settings, "MAX_SOURCE_DURATION_MINUTES", 180)

    with pytest.raises(UnprocessableException) as raised:
        await source_preview_service.preview_source("https://youtube.com/watch?v=original")

    assert raised.value.status_code == 422
    assert raised.value.detail.startswith("This source is 4 hours long.")



def ydl_returning(info, full_info=None):
    """A YoutubeDL stand-in; the flat listing gives `info`, a full lookup `full_info`."""
    calls = []

    class YoutubeDL(FakeYoutubeDL):
        def extract_info(self, url: str, download: bool):
            calls.append(self.options.get("extract_flat"))
            return info if self.options.get("extract_flat") else full_info

    return YoutubeDL, calls


@pytest.mark.asyncio
async def test_preview_rounds_a_fractional_duration(monkeypatch: pytest.MonkeyPatch) -> None:
    """SoundCloud reports 143.206 seconds, which crashed the preview with a 500."""
    ydl, _ = ydl_returning({"title": "Track", "duration": 143.206})
    monkeypatch.setattr(source_preview_service.yt_dlp, "YoutubeDL", ydl)

    result = await source_preview_service.preview_source("https://soundcloud.com/artist/track")

    assert result.duration_sec == 143
    assert result.duration_label == "2m 23s"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("entries", "message"),
    [
        ([{"title": "One"}, {"title": "Two"}], "several recordings"),
        ([], "No audio or video was found"),
    ],
)
async def test_preview_refuses_a_link_that_is_not_one_recording(
    monkeypatch: pytest.MonkeyPatch, entries, message
) -> None:
    ydl, calls = ydl_returning({"_type": "playlist", "title": "Show", "entries": entries})
    monkeypatch.setattr(source_preview_service.yt_dlp, "YoutubeDL", ydl)

    with pytest.raises(UnprocessableException) as raised:
        await source_preview_service.preview_source("https://example.com/feed.xml")

    assert message in raised.value.detail
    # Decided from the listing alone: looking up every episode of a feed took over 45 s.
    assert calls == ["in_playlist"]


@pytest.mark.asyncio
async def test_preview_describes_the_only_recording_on_a_page(monkeypatch: pytest.MonkeyPatch) -> None:
    page = {"_type": "playlist", "title": "Our blog", "webpage_url": "https://example.com/post"}
    ydl, _ = ydl_returning(
        {**page, "entries": [{"url": "https://cdn.example.com/1"}]},
        {**page, "entries": [{"title": "The interview", "duration": 600, "webpage_url": "https://cdn.example.com/1"}]},
    )
    monkeypatch.setattr(source_preview_service.yt_dlp, "YoutubeDL", ydl)

    result = await source_preview_service.preview_source("https://example.com/post")

    assert (result.title, result.duration_sec) == ("The interview", 600)
    assert result.canonical_url == "https://example.com/post"


@pytest.mark.asyncio
async def test_preview_cuts_metadata_that_is_longer_than_its_column(monkeypatch: pytest.MonkeyPatch) -> None:
    ydl, _ = ydl_returning({"title": "t" * 900, "uploader": "u" * 900, "duration": 60})
    monkeypatch.setattr(source_preview_service.yt_dlp, "YoutubeDL", ydl)

    result = await source_preview_service.preview_source("https://example.com/a.mp3")

    assert (len(result.title), len(result.creator_name)) == (500, 255)
