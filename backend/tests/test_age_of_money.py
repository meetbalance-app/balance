"""How old the money is that leaves — the one budget figure this application had no answer for.

THE RULE IS A QUEUE AND A MEAN, so the cases below are written against the queue rather than
against a seeded database: each one is a household whose behaviour is stated in three lines, and the
answer is a number somebody can check by hand. The designer's ruling of 10 September puts the figure
on a LINE and never on a card, and two of the cases are about the shape that line has to have.
"""

from __future__ import annotations

from datetime import date
from fractions import Fraction

import pytest

from app.services.age_of_money import (
    MONTHS_DRAWN,
    OUTFLOWS_AVERAGED,
    age_of_money_series,
)

MONTHS = ["2026-01", "2026-02", "2026-03"]


def _ten_out(on: date, each: Fraction = Fraction(10)) -> list[tuple[date, Fraction | None]]:
    """Ten outflows on one day, which is the smallest history that says anything at all."""
    return [(on, -each) for _ in range(OUTFLOWS_AVERAGED)]


def test_a_household_living_a_month_ahead_spends_month_old_money() -> None:
    """Salary on the first of January, spent on the first of February: thirty-one days old."""
    series = age_of_money_series(
        [(date(2026, 1, 1), Fraction(1000)), *_ten_out(date(2026, 2, 1))], months=MONTHS
    )

    assert {point.month_key: point.days for point in series} == {
        "2026-01": None,
        "2026-02": 31.0,
        "2026-03": 31.0,
    }


def test_a_household_living_off_this_week_spends_days_old_money() -> None:
    """The same ten purchases, the same amounts, the money arrived three days before instead of a
    month. Nothing but the inflow's DATE differs, which is the whole of what this figure measures."""
    series = age_of_money_series(
        [(date(2026, 1, 29), Fraction(1000)), *_ten_out(date(2026, 2, 1))], months=MONTHS
    )

    assert series[1].days == pytest.approx(3.0)


def test_the_oldest_euro_goes_first_and_the_age_is_weighted_by_how_much_of_it() -> None:
    """FIFO, and weighted by the MONEY rather than by the dates.

    Ten euros from sixty days ago and nine hundred and ninety from yesterday, spent as ten purchases
    of a hundred. The first purchase eats the old money and is 6.9 days old; the nine after it are a
    day old, and the household's figure is 1.59.

    Averaging the two INFLOW DATES instead would call that first purchase thirty days old and the
    household 3.95 — which is the difference between living a month ahead and having one old coin in
    your pocket.
    """
    series = age_of_money_series(
        [
            (date(2025, 12, 3), Fraction(10)),
            (date(2026, 1, 31), Fraction(990)),
            *_ten_out(date(2026, 2, 1), each=Fraction(100)),
        ],
        months=MONTHS,
    )

    first = Fraction(60 * 10 + 1 * 90, 100)
    assert first == Fraction("6.9")
    # Exact, never rounded (the owner's D10): it was rounded to a tenth, 1.6.
    assert series[1].days == (first + 9) / 10 == Fraction("1.59")


def test_money_no_inflow_funded_is_not_ancient() -> None:
    """A history that begins mid-stream spends euros this walk never saw arrive. Counting them as
    old would reward a gap in the data; dropping the outflow would quietly shorten the window the
    average is taken over. Zero days is what actually happened."""
    series = age_of_money_series(_ten_out(date(2026, 2, 1)), months=MONTHS)

    assert series[1].days == pytest.approx(0.0)


def test_a_month_half_funded_by_old_money_lands_between_the_two() -> None:
    """Five purchases out of thirty-day-old money and five out of nothing the walk ever saw arrive:
    fifteen days, which is neither of the two answers a version that dropped the uncovered ones
    would give (thirty) or that counted them as ancient (thirty as well, from the other side)."""
    series = age_of_money_series(
        [
            (date(2026, 1, 2), Fraction(50)),
            *[(date(2026, 2, 1), -Fraction(10)) for _ in range(OUTFLOWS_AVERAGED)],
        ],
        months=MONTHS,
    )

    # 30 days on the first five outflows, 0 on the five the queue could not cover.
    assert series[1].days == pytest.approx(15.0)


def test_nothing_is_reported_until_the_window_is_full() -> None:
    """An average over three outflows is a different statistic wearing this one's name, and on a
    line it shows as a wild opening swing that settles — a shape the reader would take for their own
    behaviour rather than for arithmetic."""
    nine = [(date(2026, 2, 1), -Fraction(10)) for _ in range(OUTFLOWS_AVERAGED - 1)]
    assert all(point.days is None for point in age_of_money_series(nine, months=MONTHS))

    tenth = [*nine, (date(2026, 2, 2), -Fraction(10))]
    assert age_of_money_series(tenth, months=MONTHS)[1].days is not None


def test_a_month_with_no_movement_keeps_the_answer_rather_than_dropping_to_zero() -> None:
    """A line with a hole in it reads as "we spent nothing and it cost us nothing"; the truth is
    that the last ten outflows have not changed, so neither has the figure."""
    series = age_of_money_series(
        [(date(2026, 1, 1), Fraction(1000)), *_ten_out(date(2026, 1, 20))], months=MONTHS
    )

    assert [point.days for point in series] == [19.0, 19.0, 19.0]


def test_the_walk_starts_before_the_window_and_only_the_output_is_windowed() -> None:
    """THE ONE THAT WOULD BE WRONG IN THE MOST BELIEVABLE WAY. A version that began reading at the
    window's own first day cannot see the money arrive, so it reports every household as spending
    euros nobody paid it — hand to mouth, on a line that never moves."""
    series = age_of_money_series(
        [(date(2024, 6, 1), Fraction(5000)), *_ten_out(date(2026, 2, 1))], months=MONTHS
    )

    assert series[1].days == pytest.approx((date(2026, 2, 1) - date(2024, 6, 1)).days)


def test_a_movement_nobody_could_convert_withholds_the_line_from_its_month_on() -> None:
    """A payment in a currency without a rate has a size the queue needed: it took an unknown amount
    off the oldest money, so every age after it is unknown too. The walk skipped it and kept
    reporting an age, a figure with no sign it stood on a hole (#1954); the month it lands in and
    every month after are withheld, and the month before keeps its answer."""
    series = age_of_money_series(
        [
            (date(2026, 1, 1), Fraction(1000)),
            *_ten_out(date(2026, 1, 20)),
            (date(2026, 2, 3), None),
            *_ten_out(date(2026, 3, 5)),
        ],
        months=MONTHS,
    )

    assert [point.days for point in series] == [19, None, None]


def test_an_inflow_nobody_could_convert_withholds_the_line_too() -> None:
    """An inflow of unknown size sits in the queue between the money before and after it, so no
    later outflow can say which of it it spent."""
    series = age_of_money_series(
        [(date(2026, 1, 1), Fraction(1000)), (date(2026, 1, 15), None), *_ten_out(date(2026, 2, 1))],
        months=MONTHS,
    )

    assert all(point.days is None for point in series)


def test_the_line_carries_a_year() -> None:
    """Her figure, and it is where a season shows up."""
    assert MONTHS_DRAWN == 12
