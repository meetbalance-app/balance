"""The Insights page's rules as pure functions (the designer's brief of 25 September 2026, §3, §5
and §8), and the trip window.

A series maps "YYYY-MM" to `Money` in the base (#1849) and covers every month of its history window;
a month absent from it lies before the ledger began, which is what makes "fewer than twelve months"
and "not measured" two different things. The rules run with EUR and with USD as the base: they
compare in whole minor units of whichever it is.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest

from app.core.money import Money, from_float
from app.services.insights import (
    band_of,
    category_above_normal,
    category_below_normal,
    category_streak,
    income_extra,
    month_shift,
    normal_of,
    savings_rate,
)
from app.services.trips import detect_trips


@pytest.fixture(params=["EUR", "USD"], autouse=True)
def base(request: pytest.FixtureRequest) -> str:
    global _BASE
    _BASE = request.param
    return _BASE


_BASE = "EUR"


def _m(value: float) -> Money:
    return from_float(value, _BASE)


def _series(last: str, values: list[float]) -> dict[str, Money | None]:
    """``values`` on consecutive months, the last of them ``last``, as `Money` in the base."""
    first = month_shift(last, 1 - len(values))
    return {month_shift(first, k): _m(value) for k, value in enumerate(values)}


def test_a_month_shifts_across_the_year() -> None:
    assert month_shift("2026-01", -1) == "2025-12"
    assert month_shift("2025-12", 1) == "2026-01"
    assert month_shift("2026-09", -12) == "2025-09"


def test_the_normal_and_band_of_twelve_months() -> None:
    """The thirteenth month back is outside; the band is the 4th to the 9th of the twelve, sorted."""
    series = _series("2026-09", [999.0, *(100.0 + 10 * i for i in range(12)), 400.0])
    assert normal_of(series, "2026-09") == _m(155.0)
    assert band_of(series, "2026-09") == (_m(130.0), _m(180.0))


def test_the_normal_and_band_of_five_months() -> None:
    series = _series("2026-09", [100.0, 200.0, 300.0, 400.0, 500.0, 50.0])
    assert normal_of(series, "2026-09") == _m(300.0)
    assert band_of(series, "2026-09") == (_m(200.0), _m(400.0))


def test_below_three_months_there_is_no_normal() -> None:
    series = _series("2026-09", [100.0, 200.0, 50.0])
    assert normal_of(series, "2026-09") is None
    assert band_of(series, "2026-09") is None


def test_a_month_without_spending_counts_as_zero() -> None:
    """Inside the ledger a month without spending is a real zero, not a missing month."""
    series = _series("2026-09", [300.0, 0.0, 0.0, 0.0, 0.0, 80.0])
    assert normal_of(series, "2026-09") == _m(60.0)


def test_a_normal_is_divided_once_and_rounded_once() -> None:
    """Three months of 10.00, 10.00 and 10.01 have a mean of 10.00333…: the normal is 10.00, the
    exact mean rounded once, a half away from zero. 10.00, 10.01 and 10.01 make 10.01."""
    assert normal_of(_series("2026-09", [10.0, 10.0, 10.01, 0.0]), "2026-09") == _m(10.0)
    assert normal_of(_series("2026-09", [10.0, 10.01, 10.01, 0.0]), "2026-09") == _m(10.01)
    # 0.06 over four months is a mean of 0.015: the half goes away from zero.
    assert normal_of(_series("2026-09", [0.01, 0.02, 0.01, 0.02, 0.0]), "2026-09") == _m(0.02)


def test_a_withheld_month_leaves_the_normal_and_the_band_unanswered() -> None:
    series = _series("2026-09", [100.0, 200.0, 300.0, 400.0, 50.0])
    series["2026-06"] = None
    assert normal_of(series, "2026-09") is None
    assert band_of(series, "2026-09") is None

def test_01_and_02_are_the_largest_differences_in_euros() -> None:
    """In euros, not in percent: +100 on a normal of 1,000 beats +50 on a normal of 100."""
    categories = {
        "cat_a": _series("2026-09", [*[100.0] * 12, 150.0]),
        "cat_b": _series("2026-09", [*[1000.0] * 12, 1100.0]),
        "cat_c": _series("2026-09", [*[200.0] * 12, 50.0]),
        "cat_d": _series("2026-09", [*[20.0] * 12, 5.0]),
    }
    assert category_above_normal(categories, "2026-09") == {
        "kind": "category_above_normal",
        "category_id": "cat_b",
        "value": _m(1100.0),
        "normal": _m(1000.0),
        "difference": _m(100.0),
        "pct": pytest.approx(10.0),
    }
    below = category_below_normal(categories, "2026-09")
    assert below is not None
    assert (below["kind"], below["category_id"], below["difference"]) == (
        "category_below_normal", "cat_c", _m(-150.0),
    )


def test_a_category_at_its_normal_is_no_finding() -> None:
    categories = {"cat_a": _series("2026-09", [100.0] * 13)}
    assert category_above_normal(categories, "2026-09") is None
    assert category_below_normal(categories, "2026-09") is None


def test_one_minor_unit_from_the_normal_is_a_finding() -> None:
    """Exact (#1849): a cent above the normal is above it, where the float rule asked for more than
    half a cent of float difference; at the normal itself there is none."""
    categories = {"cat_a": _series("2026-09", [*[100.0] * 12, 100.01])}
    found = category_above_normal(categories, "2026-09")
    assert found is not None and found["difference"] == _m(0.01)
    assert category_below_normal(categories, "2026-09") is None


def test_a_withheld_month_is_no_finding() -> None:
    categories = {"cat_a": _series("2026-09", [*[100.0] * 12, 500.0])}
    categories["cat_a"]["2026-09"] = None
    assert category_above_normal(categories, "2026-09") is None
    assert category_streak(categories, "2026-09") is None


def test_the_longest_streak_wins_and_the_category_of_01_is_left_out() -> None:
    """Above 106 % of each month's own rolling normal, three months or more, up to the month."""
    categories = {
        "cat_long": _series("2026-09", [*[100.0] * 7, *[200.0] * 5]),
        "cat_short": _series("2026-09", [*[100.0] * 9, *[150.0] * 3]),
    }
    assert category_streak(categories, "2026-09") == {
        "kind": "category_streak",
        "category_id": "cat_long",
        "months": 5,
        "mean": _m(200.0),
        "normal_before": _m(100.0),
    }
    other = category_streak(categories, "2026-09", exclude="cat_long")
    assert other is not None
    assert (other["category_id"], other["months"]) == ("cat_short", 3)


def test_a_streak_month_is_above_the_exact_106_percent() -> None:
    """106 % of a normal of 100.00 is 106.00: a month of 106.00 is not above it, 106.01 is."""
    at = {"cat_a": _series("2026-09", [*[100.0] * 9, 106.0, 106.0, 106.0])}
    assert category_streak(at, "2026-09") is None
    above = {"cat_a": _series("2026-09", [*[100.0] * 9, 106.01, 107.0, 108.0])}
    found = category_streak(above, "2026-09")
    assert found is not None and found["months"] == 3


def test_two_months_are_no_streak_and_a_streak_ends_at_the_month() -> None:
    categories = {
        "cat_two": _series("2026-09", [*[100.0] * 10, 150.0, 150.0]),
        "cat_ended": _series("2026-09", [*[100.0] * 8, 150.0, 150.0, 150.0, 100.0]),
    }
    assert category_streak(categories, "2026-09") is None


def test_the_share_of_income_kept_against_the_normals() -> None:
    income = _series("2026-09", [4000.0] * 13)
    spent = _series("2026-09", [*[3200.0] * 12, 3000.0])
    assert savings_rate(income, spent, "2026-09") == {
        "kind": "savings_rate",
        "category_id": None,
        "pct": pytest.approx(25.0),
        "normal_pct": pytest.approx(20.0),
    }
    assert savings_rate(_series("2026-09", [0.0] * 13), spent, "2026-09") is None
    withheld = {**spent, "2026-09": None}
    assert savings_rate(income, withheld, "2026-09") is None


@pytest.mark.parametrize(
    ("texts", "extra"),
    [
        (["SALARY SEPTEMBER", None, "Vakantiegeld 2026"], "holiday_pay"),
        (["ACME BV", "HOLIDAY PAY MAY"], "holiday_pay"),
        (["Eindejaarsuitkering"], "year_end"),
        (["Uitbetaling 13e maand"], "year_end"),
        (["Salaris", "Bonus"], None),
    ],
)
def test_an_extra_is_named_by_the_words_on_the_payment(texts: list[str | None], extra: str | None) -> None:
    assert income_extra(texts) == extra


_ROME = "TRATTORIA | ROMA, Land: ITA"


def _payments(offsets: list[int], name: str = _ROME) -> list[tuple[date, str | None, str | None]]:
    start = date(2026, 6, 3)
    return [(start + timedelta(days=offset), name, "cat_travel") for offset in offsets]


def test_eight_payments_within_21_days_are_a_trip() -> None:
    (trip,) = detect_trips(_payments([0, 3, 6, 9, 12, 15, 18, 20]))
    assert trip == {
        "country3": "ITA",
        "country2": "IT",
        "start": "2026-06-03",
        "end": "2026-06-23",
        "days": 21,
        "payments": 8,
        "category_ids": ["cat_travel"],
    }


@pytest.mark.parametrize("offsets", [[0, 3, 6, 9, 12, 15, 18], [0, 3, 6, 9, 12, 15, 18, 21]])
def test_seven_payments_or_eight_over_22_days_are_no_trip(offsets: list[int]) -> None:
    assert detect_trips(_payments(offsets)) == []


def test_windows_that_share_a_payment_are_one_trip() -> None:
    (trip,) = detect_trips(_payments(list(range(0, 24, 2))))
    assert (trip["start"], trip["end"], trip["days"], trip["payments"]) == ("2026-06-03", "2026-06-25", 23, 12)


def test_the_home_country_and_a_payment_without_a_country_are_no_trip() -> None:
    assert detect_trips(_payments(list(range(8)), "ALBERT HEIJN | AMSTERDAM, Land: NLD")) == []
    assert detect_trips(_payments(list(range(8)), "ALBERT HEIJN 1234")) == []


def test_a_country_the_mapping_does_not_know_keeps_its_code() -> None:
    (trip,) = detect_trips(_payments(list(range(8)), "MERCADO | QUITO, Land: ECU"))
    assert (trip["country3"], trip["country2"]) == ("ECU", None)
