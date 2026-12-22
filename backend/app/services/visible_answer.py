"""Which part of an answer can be shown while the model is still writing it.

Two things in the raw text are not for the user: the insufficient-evidence marker
that can be the whole reply, and the quotes block at the end. Text that could
still turn out to be the start of either is held back until that is settled.
"""

from __future__ import annotations

import re

from app.services.prompt_service import INSUFFICIENT_MARKER

_HEADER_LINE_RE = re.compile(r"^[ \t#*_>-]*quotes[ \t:*_]*\n", re.IGNORECASE | re.MULTILINE)
# A last line that may still grow into the header: "", "**", "**Quo", "QUOTES:".
_MAYBE_HEADER_RE = re.compile(
    r"[ \t#*_>-]*(?:q(?:u(?:o(?:t(?:e(?:s[ \t:*_]*)?)?)?)?)?)?", re.IGNORECASE
)


class VisibleAnswer:
    def __init__(self) -> None:
        self.raw = ""
        self._sent = 0

    def feed(self, text: str) -> str:
        """Add text from the model; return what can now be shown after earlier text."""
        self.raw += text
        shown = self._visible()
        delta, self._sent = shown[self._sent :], max(self._sent, len(shown))
        return delta

    def _visible(self) -> str:
        text = self.raw.lstrip()
        start = text.lstrip("*`'\"").upper()
        if INSUFFICIENT_MARKER.startswith(start) or start.startswith(INSUFFICIENT_MARKER):
            return ""
        header = _HEADER_LINE_RE.search(text)
        if header:
            return text[: header.start()].rstrip()
        last_line = text.rfind("\n") + 1
        if _MAYBE_HEADER_RE.fullmatch(text, last_line):
            text = text[:last_line]
        return text.rstrip()
