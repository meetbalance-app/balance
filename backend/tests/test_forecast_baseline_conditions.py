"""The income baseline's median and its edge, the default window, and the refusal's words.

`test_forecast_conditions.py` holds the forecast condition by condition; the mutation run of
19 October 2026 still left alive what its series never reach: the median of an EVEN number of
months (its three-month windows are odd), a median of one minor unit (the edge between a series
with no income and one with some), the three months the baseline reads when the caller names no
window (its helper always names one), and what the refusal of another currency says.

Eight mutants of the 19 October run are the eight `test_forecast_conditions.py` names as changing
nothing (the trace's default fields, the `days_total` and `based_on` guards); no other mutant of
that run changes nothing the module returns.

Seven more of that run went with the code they mutated:
  * `zip(..., strict=True)` as `strict=False`, `strict=None` or without it in the band (three
    mutants): it paired the months with their own minor units, one list read twice, so the band
    now reads `to_minor` itself;
  * `_mean_in_base(..., None)` where the median is zero or below and where the band holds enough
    months (two mutants): the mean takes no base now, each baseline answers an empty series with
    the zero of its base first;
  * `>` for `>=` in `_floored` and in `_larger` (two mutants): the first floors the minor units
    with `max`, the second adds to `right` what `_floored` keeps of `left - right`, so neither has
    a tie to break.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.core.money import CurrencyMismatchError, Money
from app.services.forecast import (
    MonthlyCashflowInBase,
    _baseline_expenses_in_base,
    _baseline_income_in_base,
    _floored,
    _larger,
    build_forecast_in_base,
)

_BASES = ("EUR", "USD")


def _m(amount: str, base: str) -> Money:
    return Money(Decimal(amount), base)


@pytest.mark.parametrize("base", _BASES)
def test_an_even_number_of_months_has_the_middle_of_its_two_middle_months_as_median(
    base: str,
) -> None:
    """Two months of 1,000 and 3,000: the median is 2,000, whose band (1,200 to 2,800) holds
    neither, so the baseline is the median itself, not the upper month."""
    months = [_m("3000", base), _m("1000", base)]

    assert _baseline_income_in_base(months, base) == _m("2000", base)


@pytest.mark.parametrize("base", _BASES)
def test_four_months_take_the_middle_of_their_two_middle_months(base: str) -> None:
    """Two months of 1,000 and two of 3,000: the median is 2,000 and its band holds none of them,
    so the baseline is 2,000. Around the upper middle month (3,000) the band would have held two
    of the four, half the series, and made the baseline 3,000."""
    months = [_m("1000", base), _m("3000", base), _m("1000", base), _m("3000", base)]

    assert _baseline_income_in_base(months, base) == _m("2000", base)


@pytest.mark.parametrize("base", _BASES)
def test_a_median_of_one_minor_unit_still_has_a_band(base: str) -> None:
    """0.00, 0.01 and 0.05: the median is one cent, above zero, so the band (0.006 to 0.014) is
    read. It holds one month of three, too few, and the baseline is the median, 0.01; the mean of
    the series (0.02) is only for a median of zero or below."""
    months = [_m("0", base), _m("0.01", base), _m("0.05", base)]

    assert _baseline_income_in_base(months, base) == _m("0.01", base)


@pytest.mark.parametrize("base", _BASES)
def test_without_a_window_the_baseline_reads_the_last_three_months(base: str) -> None:
    """Four months behind, the oldest spending 9,000: the three after it, 2,000 each, are the
    baseline; with four it would have been 3,750."""
    history = [
        MonthlyCashflowInBase(2026, 2, _m("3000", base), _m("9000", base)),
        *(MonthlyCashflowInBase(2026, m, _m("3000", base), _m("2000", base)) for m in (3, 4, 5)),
    ]

    result = build_forecast_in_base(
        base=base,
        reference=date(2026, 6, 15),
        history=history,
        current_income=_m("0", base),
        current_expenses=_m("0", base),
        current_net_worth=_m("0", base),
        upcoming_fixed=_m("0", base),
        monthly_recurring=_m("0", base),
    )

    assert result.based_on_months == 3
    assert result.baseline_expenses == _m("2000", base)


def test_an_amount_in_another_currency_is_refused_by_name() -> None:
    with pytest.raises(CurrencyMismatchError, match=r"^the forecast is in EUR, not USD$"):
        build_forecast_in_base(
            base="EUR",
            reference=date(2026, 6, 15),
            history=[],
            current_income=_m("10", "USD"),
            current_expenses=_m("0", "EUR"),
            current_net_worth=_m("0", "EUR"),
            upcoming_fixed=_m("0", "EUR"),
            monthly_recurring=_m("0", "EUR"),
        )


@pytest.mark.parametrize("base", _BASES)
@pytest.mark.parametrize(
    ("amount", "floored"),
    [("-0.01", "0"), ("0", "0"), ("0.01", "0.01"), ("12.34", "12.34"), ("-500", "0")],
)
def test_floored_keeps_zero_and_above_and_lifts_below_zero_to_zero(
    base: str, amount: str, floored: str
) -> None:
    result = _floored(_m(amount, base))
    assert result == _m(floored, base)
    assert result.currency == base


@pytest.mark.parametrize("base", _BASES)
@pytest.mark.parametrize(
    ("left", "right", "larger"),
    [
        ("3", "2", "3"),
        ("2", "3", "3"),
        ("2.50", "2.50", "2.50"),
        ("-1", "-2", "-1"),
        ("-2", "-1", "-1"),
        ("-0.01", "0.01", "0.01"),
        ("0.01", "-0.01", "0.01"),
    ],
)
def test_larger_is_the_larger_of_the_two_in_either_order(
    base: str, left: str, right: str, larger: str
) -> None:
    result = _larger(_m(left, base), _m(right, base))
    assert result == _m(larger, base)
    assert result is not None and result.currency == base


@pytest.mark.parametrize("base", _BASES)
def test_larger_is_withheld_when_either_side_is(base: str) -> None:
    assert _larger(None, _m("1", base)) is None
    assert _larger(_m("1", base), None) is None
    assert _larger(None, None) is None


def test_larger_refuses_two_currencies() -> None:
    with pytest.raises(CurrencyMismatchError):
        _larger(_m("1", "EUR"), _m("1", "USD"))


@pytest.mark.parametrize("base", _BASES)
def test_an_empty_series_is_the_zero_of_its_base_for_both_baselines(base: str) -> None:
    assert _baseline_expenses_in_base([], base) == _m("0", base)
    assert _baseline_income_in_base([], base) == _m("0", base)
