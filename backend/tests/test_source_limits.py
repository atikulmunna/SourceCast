import pytest

from app.services import source_limits
from app.services.source_limits import (
    SourceTooLongError,
    check_duration,
    format_length,
    format_wait,
)


@pytest.fixture(autouse=True)
def three_hour_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(source_limits.settings, "MAX_SOURCE_DURATION_MINUTES", 180)


@pytest.mark.parametrize("duration", [None, 0, 60, 3 * 3600])
def test_check_duration_accepts_unknown_and_lengths_up_to_the_limit(duration) -> None:
    check_duration(duration)


def test_check_duration_refuses_a_source_over_the_limit_with_both_lengths() -> None:
    with pytest.raises(SourceTooLongError) as raised:
        check_duration(4 * 3600 + 12 * 60)

    assert str(raised.value) == (
        "This source is 4 h 12 min long. SourceCast takes sources up to 3 hours, "
        "so try a shorter episode or a clip."
    )
    assert raised.value.error_code == "SOURCE_TOO_LONG"


def test_check_duration_with_the_limit_turned_off_accepts_anything(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(source_limits.settings, "MAX_SOURCE_DURATION_MINUTES", 0)

    assert source_limits.max_duration_sec() is None
    check_duration(100 * 3600)


@pytest.mark.parametrize(
    ("seconds", "label"),
    [
        (20, "1 min"),
        (45 * 60, "45 min"),
        (3600, "1 hour"),
        (3 * 3600, "3 hours"),
        (90 * 60, "1 h 30 min"),
        # A real 4-hour MP3 measures 14400.144 s; it must not read "4 h 1 min".
        (14400.144, "4 hours"),
    ],
)
def test_format_length_rounds_to_the_nearest_minute(seconds: float, label: str) -> None:
    assert format_length(seconds) == label


@pytest.mark.parametrize(("seconds", "label"), [(1, "1 min"), (61, "2 min"), (3600, "1 hour")])
def test_format_wait_rounds_up(seconds: float, label: str) -> None:
    assert format_wait(seconds) == label


@pytest.mark.parametrize(
    ("seconds", "length"),
    [(14400.144, "4 hours"), (3 * 3600 + 1, "3 h 1 min"), (3 * 3600 + 29, "3 h 1 min")],
)
def test_a_source_over_the_limit_never_reads_as_within_it(seconds: float, length: str) -> None:
    with pytest.raises(SourceTooLongError) as raised:
        check_duration(seconds)

    assert str(raised.value).startswith(f"This source is {length} long.")
