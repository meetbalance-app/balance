"""`local_date_of` — the naive-UTC-stamp to local-calendar-day conversion.

WHY THIS FILE EXISTS. Audit timestamps in this app are naive UTC; dates a reader sees are local.
Every place that compares the two has to convert, and the wrong version of the conversion —
``stamp.date()`` — is right for most of the day and a day early for the last hour or two of every
UTC day. A test whose fixtures sit at noon cannot tell the two apart, which is exactly how this
class of bug survives. So the cases below are deliberately pinned to the edges.
"""
from __future__ import annotations

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from app.core.timezone import local_date_of


def test_midday_stamp_is_the_same_day() -> None:
    """The uninteresting case, asserted so the edges below read as deviations from it."""
    assert local_date_of(datetime(2026, 5, 10, 12, 0)) == date(2026, 5, 10)


def test_late_evening_utc_is_already_the_next_local_day_in_summer() -> None:
    """23:30 UTC on the 10th is 01:30 on the 11th in Amsterdam (CEST, UTC+2).

    This is the case a bare ``.date()`` gets wrong, and the reason the helper exists.
    """
    assert local_date_of(datetime(2026, 5, 10, 23, 30)) == date(2026, 5, 11)


def test_late_evening_utc_is_already_the_next_local_day_in_winter() -> None:
    """23:30 UTC on 10 January is 00:30 on the 11th in Amsterdam (CET, UTC+1).

    One hour of offset instead of two, so the boundary sits an hour later — the helper must
    follow the zone rather than a fixed offset.
    """
    assert local_date_of(datetime(2026, 1, 10, 23, 30)) == date(2026, 1, 11)


def test_just_before_the_winter_boundary_is_still_the_same_day() -> None:
    """22:30 UTC in January is 23:30 local — the day has not turned yet."""
    assert local_date_of(datetime(2026, 1, 10, 22, 30)) == date(2026, 1, 10)


def test_midnight_utc_is_the_same_local_day_it_was_stored_under() -> None:
    """00:00 UTC on the 10th is 02:00 local on the 10th in summer — no wrap backwards."""
    assert local_date_of(datetime(2026, 5, 10, 0, 0)) == date(2026, 5, 10)


def test_an_aware_stamp_is_converted_rather_than_reinterpreted() -> None:
    """Passing an aware value must not be a silent no-op.

    16:00 in New York is 22:00 in Amsterdam on the same day; 20:00 in New York is 02:00 the
    NEXT day. If the helper ignored the incoming zone it would answer the 10th for both.
    """
    ny = ZoneInfo("America/New_York")
    assert local_date_of(datetime(2026, 5, 10, 16, 0, tzinfo=ny)) == date(2026, 5, 10)
    assert local_date_of(datetime(2026, 5, 10, 20, 0, tzinfo=ny)) == date(2026, 5, 11)


def test_a_utc_aware_stamp_matches_its_naive_twin() -> None:
    """The naive path reads the value as UTC, so both spellings must agree."""
    naive = datetime(2026, 5, 10, 23, 30)
    aware = datetime(2026, 5, 10, 23, 30, tzinfo=UTC)
    assert local_date_of(naive) == local_date_of(aware)
