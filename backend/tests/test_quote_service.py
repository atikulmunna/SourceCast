import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.schemas.qa import EvidenceHit
from app.services.quote_service import (
    attach_quotes,
    drop_unknown_citations,
    quote_in_text,
    quote_start,
    split_answer,
)

TEXT = "um so the training took about 6,000 GPUs for 12 days and it's cost you about $2 million"


def evidence(text: str = TEXT) -> EvidenceHit:
    return EvidenceHit(
        chunk_id=uuid.uuid4(), source_id=uuid.uuid4(), space_id=None, source_title="Talk",
        start_time_sec=Decimal("0"), end_time_sec=Decimal("60"), excerpt="...", score=0.5,
        confidence_label="Medium", text=text,
    )


@pytest.mark.parametrize("header", ["QUOTES:", "**QUOTES:**", "## Quotes", "quotes"])
def test_the_quotes_block_is_split_from_the_answer(header: str) -> None:
    raw = f'It took 12 days [E1] and more [E2].\n\n{header}\n[E1] "for 12 days"\n- [E2]: “it’s cost you”\n'

    answer, quotes = split_answer(raw)

    assert answer == "It took 12 days [E1] and more [E2]."
    assert quotes == {1: ["for 12 days"], 2: ["it’s cost you"]}


def test_an_answer_without_a_block_is_unchanged() -> None:
    answer = "He quotes: Hamlet [E1].\nThe quotes are famous."
    assert split_answer(answer) == (answer, {})


@pytest.mark.parametrize(
    "quote",
    [
        "the training took about 6000 GPUs for 12 days",
        "The training took about 6,000 GPUs, for 12 days.",
        "it’s cost you about $2 million",
        "6,000 GPUs for 12 days … about $2 million",
    ],
)
def test_a_quote_matches_despite_case_punctuation_and_spacing(quote: str) -> None:
    assert quote_in_text(quote, TEXT)


@pytest.mark.parametrize(
    "quote",
    [
        "the training took about 7,000 GPUs for 12 days",  # changed number
        "the training took 6,000 GPUs for 12 days",  # dropped word
        "about $2 million … 6,000 GPUs for 12 days",  # out of order
        "GPUs",  # too short to mean anything
        "",
    ],
)
def test_a_changed_reordered_or_trivial_quote_does_not_match(quote: str) -> None:
    assert not quote_in_text(quote, TEXT)


def test_quotes_match_in_scripts_without_spaces() -> None:
    assert quote_in_text("創造性は読み書きと同じくらい", "今や創造性は、読み書きと同じくらい大切だ")


def test_attach_quotes_marks_each_cited_item_and_leaves_the_rest() -> None:
    items = [evidence(), evidence(), evidence()]

    attach_quotes(items, {1: ["made up words here", "for 12 days and"], 3: ["never said this"], 9: ["x"]})

    assert (items[0].quote, items[0].quote_verified) == ("for 12 days and", True)
    assert (items[1].quote, items[1].quote_verified) == (None, None)
    assert (items[2].quote, items[2].quote_verified) == ("never said this", False)


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        ("Said [E1] and [E2, E3].", "Said [E1] and [E2, E3]."),
        ("Said [E9].", "Said."),
        ("Said [E1, E9] twice [E1][E0].", "Said [E1] twice [E1]."),
        ("An [Example] stays [E3].", "An [Example] stays [E3]."),
    ],
)
def test_citations_of_evidence_that_was_never_given_are_removed(answer, expected) -> None:
    assert drop_unknown_citations(answer, evidence_count=3) == expected


def test_quote_start_is_the_segment_where_the_quote_begins() -> None:
    segments = [
        SimpleNamespace(start_time_sec=Decimal("10"), text="um so the training"),
        SimpleNamespace(start_time_sec=Decimal("14.5"), text="took about 6,000 GPUs"),
        SimpleNamespace(start_time_sec=Decimal("19"), text="for 12 days"),
    ]

    assert quote_start("about 6000 GPUs for 12 days", segments) == Decimal("14.5")
    assert quote_start("um so the training took", segments) == Decimal("10")
    assert quote_start("not in there at all", segments) is None
