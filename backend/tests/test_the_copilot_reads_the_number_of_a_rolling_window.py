"""The copilot reads the number in "the last N days, weeks or months" (#2108, item 3).

The named periods match a phrase on its longer words only, so "last 3 months" needed just "last" and
"months": "the last 2 months" and "the last 30 months" both read as the last three. The rolling
window, which reads the number, came after them, and took three digits at most, so "the last 1000
days" fell through to this month. Asked on 5 October 2026; each changed case was red before.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.services.assistant import resolve_period

TODAY = date(2026, 10, 5)


@pytest.mark.parametrize(("question", "expected"), [
    ("how much did I spend in the last 2 months", (date(2026, 9, 1), TODAY, "custom")),
    ("what did I spend over the last 30 months", (date(2024, 5, 1), TODAY, "custom")),
    ("how much did I spend in the last 1000 days", (TODAY - timedelta(days=999), TODAY, "custom")),
])
def test_the_number_the_reader_wrote_sets_the_window(
    question: str, expected: tuple[date, date, str]
) -> None:
    assert resolve_period(question, "en", TODAY) == expected


@pytest.mark.parametrize("question", [
    "what did I spend in the last 3 months",
    "what did I spend in the past 3 months",
    "what did I spend in the last three months",
])
def test_three_months_is_still_the_named_period(question: str) -> None:
    assert resolve_period(question, "en", TODAY) == (date(2026, 8, 1), TODAY, "last_3_months")


def test_weeks_and_days_count_back_from_today() -> None:
    assert resolve_period("what did I spend in the last 2 weeks", "en", TODAY) == (
        date(2026, 9, 22), TODAY, "custom",
    )
    assert resolve_period("what did I spend in the past 10 days", "en", TODAY) == (
        date(2026, 9, 26), TODAY, "custom",
    )
