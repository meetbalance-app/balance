"""The copilot reads "the last N months" with the number in words, and in the reader's language
(#2147, item 1).

The rolling window read digits in English only. Anything else fell to the named periods, which match
"last 3 months" on its longer words, so "the last two months", "the past six months" and Dutch "de
afgelopen 2 maanden" all came back as the last three months: a confident window the reader did not
ask for. The window now reads the numbers one to twelve in words, and each language's own phrase for
the last three months, from the lexicon, with any number in its place. Asked on 5 October 2026; each
changed case was red before.
"""
from __future__ import annotations

from datetime import date

import pytest

from app.services.assistant import resolve_period

TODAY = date(2026, 10, 5)


@pytest.mark.parametrize(("question", "start"), [
    ("how much did I spend in the last two months", date(2026, 9, 1)),
    ("what did I spend over the past six months", date(2026, 5, 1)),
    ("my income for the previous twelve months", date(2025, 11, 1)),
    ("spending in the last four months", date(2026, 7, 1)),
])
def test_a_number_in_words_sets_the_window(question: str, start: date) -> None:
    assert resolve_period(question, "en", TODAY) == (start, TODAY, "custom")


def test_weeks_in_words_count_back_from_today() -> None:
    assert resolve_period("what did I spend in the last two weeks", "en", TODAY) == (
        date(2026, 9, 22), TODAY, "custom",
    )


@pytest.mark.parametrize(("question", "locale", "start"), [
    ("hoeveel heb ik de afgelopen 2 maanden uitgegeven", "nl", date(2026, 9, 1)),
    ("wie viel habe ich in den letzten 5 monaten ausgegeben", "de", date(2026, 6, 1)),
    ("combien ai-je dépensé les 6 derniers mois", "fr", date(2026, 5, 1)),
])
def test_the_readers_language_reads_its_own_number(question: str, locale: str, start: date) -> None:
    assert resolve_period(question, locale, TODAY) == (start, TODAY, "custom")


@pytest.mark.parametrize(("question", "locale"), [
    ("what did I spend in the last three months", "en"),
    ("hoeveel heb ik de afgelopen 3 maanden uitgegeven", "nl"),
    ("hoeveel heb ik de afgelopen drie maanden uitgegeven", "nl"),
])
def test_three_months_is_still_the_named_period(question: str, locale: str) -> None:
    assert resolve_period(question, locale, TODAY) == (date(2026, 8, 1), TODAY, "last_3_months")


def test_the_readers_phrase_reads_months_only() -> None:
    """French puts "derniers" between the number and "mois": the phrase's whole tail is read, so "the
    last 2 days" is no window of two months."""
    start, _end, _label = resolve_period("combien ai-je dépensé les 2 derniers jours", "fr", TODAY)
    assert start != date(2026, 9, 1)
