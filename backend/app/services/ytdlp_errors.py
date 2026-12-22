"""Helpers for presenting yt-dlp failures without leaking noisy internals."""

from __future__ import annotations

YOUTUBE_BOT_CHECK_MESSAGE = (
    "YouTube blocked this server-side request with a bot check. "
    "This can happen on hosted servers even when the video opens in your browser. "
    "SourceCast tries public captions first, but some videos still require "
    "authenticated extraction. Try a TED talk, an Apple Podcasts episode, or a "
    "direct link to an audio file instead."
)
COPY_PROTECTED_MESSAGE = (
    "This site protects its audio against copying, so SourceCast cannot use it. "
    "Look for the same episode on Apple Podcasts or the show's own site."
)


def is_youtube_bot_check_error(exc: BaseException) -> bool:
    message = str(exc).lower()
    return (
        "youtube" in message
        and "sign in to confirm" in message
        and ("not a bot" in message or "cookies" in message)
    )


def format_ytdlp_error(exc: BaseException, action: str) -> str:
    if is_youtube_bot_check_error(exc):
        return YOUTUBE_BOT_CHECK_MESSAGE
    if "[DRM]" in str(exc):
        return COPY_PROTECTED_MESSAGE
    return f"Could not {action}: {exc}"
