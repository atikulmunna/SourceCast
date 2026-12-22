import pytest

from app.services.visible_answer import VisibleAnswer


def stream(raw: str, size: int) -> list[str]:
    visible = VisibleAnswer()
    return [visible.feed(raw[i : i + size]) for i in range(0, len(raw), size)]


ANSWER = "It took **12 days** [E1].\n\n- Quotas rose [E2]\n- Quote prices fell [E2]"


@pytest.mark.parametrize("size", [1, 3, 7, 1000])
@pytest.mark.parametrize("header", ["QUOTES:", "**Quotes:**", "## Quotes"])
def test_the_quotes_block_is_never_shown_however_the_text_is_split(size: int, header: str) -> None:
    shown = "".join(stream(f'{ANSWER}\n\n{header}\n[E1] "12 days"\n[E2] "x"', size))

    assert shown == ANSWER


@pytest.mark.parametrize("size", [1, 5, 1000])
@pytest.mark.parametrize("raw", ["INSUFFICIENT_EVIDENCE", " **INSUFFICIENT_EVIDENCE**\n"])
def test_the_insufficient_marker_is_never_shown(size: int, raw: str) -> None:
    assert "".join(stream(raw, size)) == ""


def test_text_is_shown_as_soon_as_it_cannot_be_a_marker_or_header() -> None:
    visible = VisibleAnswer()
    assert visible.feed("In") == ""  # may still become INSUFFICIENT_EVIDENCE
    assert visible.feed(" 12 days [E1].") == "In 12 days [E1]."
    assert visible.feed("\nQuo") == ""  # may still become QUOTES:
    assert visible.feed("tas rose") == "\nQuotas rose"
