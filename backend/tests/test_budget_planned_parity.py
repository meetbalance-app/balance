"""What an envelope still has coming, in exact money, in the installation's base: parity with the
float sums (#1849, #1811).

`budget_planned` lists the recurring charges still due this month per envelope and sums them. The
prices came from `recurring_expenses` as floats, at times off the cent grid (the median of two
prices a cent apart, a foreign bill converted); each is now `Money` of the base, read onto its grid
once, a half away from zero (`projected_bill`, #1849): the envelope's total is the exact
sum of the charges it lists, and where the month lands (`expected_end_of_month`) is the available
minus that total, a subtraction that never rounds. A charge with no price stays listed, withheld
(`None`), and leaves where the month lands unknown (#1581). Only the exact view is left: the board
and the auto-assign read `total_in_base` and `charges_in_base` (#1850).

The float sums rounded twice in the other order: each listed charge `round(x, 2)`, the total
`round(sum, 2)` of the unrounded prices, and the month's end `round(available − total, 2)`. This
file holds the exact figures to those, to the cent, over a table of prices and availables, with
EUR and with USD as the base. They part only for the reasons `_NAMED` lists and counts:
  * `half` — a price or an available on half a cent: `round()` of the float rounds the binary
    value, which lies a hair either side of the half (2.675 is 2.67499…, 1.005 is 1.00499…), and
    the one rule rounds the half away from zero;
  * `listed` — the total is now the sum of the charges as listed, each rounded once, where the
    float rounded the sum of the unrounded prices: two prices of 9.995 list as 10.00 each and now
    add up to 20.00, where the float total said 19.99 under two lines of 10.00.
The demo households' envelopes were measured equal before and after outside the suite, on the
databases `money_parity.py seed` builds.
"""
from __future__ import annotations

import itertools
import math
from collections import Counter
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import CurrencyMismatchError, Money, from_minor, minor_exponent, to_minor
from app.services import budget_planned
from app.services.budget_planned import (
    PlannedCharges,
    _envelope_charges,
    expected_end_of_month_in_base,
)
from app.services.financial_health import from_unconverted
from app.services.recurring_expenses import RecurringExpenseGroup
from tests.conftest import BaseCurrency
from tests.recurring_stub import figures

_BASES = ("EUR", "USD")
_DAY = date(2026, 6, 20)

#: Prices as the float price handed them on: on the grid, a median on half a cent, a bill
#: converted from another currency, and a charge no rate prices (NaN).
_PRICES: dict[str, tuple[float, ...]] = {
    "one bill": (210.0,),
    "two medians on half a cent": (9.995, 9.995),
    "binary just below the half": (2.675, 1.005),
    "converted": (12.3456789, 7.1, 0.004),
    "thirds": (33.333333333333336, 66.66666666666667),
    "partly priced": (210.0, math.nan),
    "none priced": (math.nan,),
    "many": (19.99, 0.005, 120.0, 45.454545, 8.125),
}
_AVAILABLES = (300.0, 180.0, 0.0, -45.5, 300.005, 99.995, 1234.565, 42.42)


def _float_cents(value: float, currency: str) -> int | None:
    """A float figure in whole minor units, as `money_parity` records it."""
    if not math.isfinite(value):
        return None
    scaled = Decimal(repr(value)).scaleb(minor_exponent(currency))
    return int(scaled.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _on_a_half(value: float) -> bool:
    """Whether `value`, as written, lies on half a cent (9.995, 300.005)."""
    return abs(Decimal(repr(value)) * 100) % 1 == Decimal("0.5")


def _float_sums(prices: tuple[float, ...], available: float) -> dict[str, object]:
    """The figures as `budget_planned` computed them before #1849 (frozen here)."""
    charges = tuple(round(price, 2) for price in prices)
    total = round(sum(price for price in prices if math.isfinite(price)), 2)
    expected = None if any(not math.isfinite(p) for p in prices) else round(available - total, 2)
    return {"total": total, "charges": charges, "expected": expected}


def _exact(prices: tuple[float, ...], available: float, base: str) -> PlannedCharges:
    return _envelope_charges(
        [(_DAY + timedelta(days=i), f"bill {i}", from_unconverted(p, base)) for i, p in enumerate(prices)],
        base,
    )


def _parted(base: str) -> Counter[tuple[str, str]]:
    reasons: Counter[tuple[str, str]] = Counter()
    for (name, prices), available in itertools.product(_PRICES.items(), _AVAILABLES):
        old = _float_sums(prices, available)
        new = _exact(prices, available, base)
        # Each listed charge: the float's `round()` against the one rule.
        for price, was, (_on, _name, now) in zip(prices, old["charges"], new.charges_in_base, strict=True):
            was_cents = _float_cents(was, base)
            if was_cents != (None if now is None else to_minor(now)):
                assert was_cents is not None and now is not None
                assert abs(was_cents - to_minor(now)) == 1, name
                assert _on_a_half(price), name
                reasons[("half", "charge")] += 1
        if _float_cents(old["total"], base) != to_minor(new.total_in_base):
            assert abs(_float_cents(old["total"], base) - to_minor(new.total_in_base)) <= 1, name
            listed = sum(to_minor(a) for _, _, a in new.charges_in_base if a is not None)
            assert listed == to_minor(new.total_in_base), name
            reasons[("listed", "total")] += 1
        now_expected = expected_end_of_month_in_base(from_unconverted(available, base), new)
        if old["expected"] is None:
            assert now_expected is None, (name, available)
            continue
        assert now_expected is not None
        assert now_expected == from_unconverted(available, base) - new.total_in_base
        if _float_cents(old["expected"], base) != to_minor(now_expected):
            reason = "listed" if _float_cents(old["total"], base) != to_minor(new.total_in_base) else "half"
            assert reason == "listed" or _on_a_half(available), (name, available)
            assert abs(_float_cents(old["expected"], base) - to_minor(now_expected)) == 1, (name, available)
            reasons[(reason, "expected")] += 1
    return reasons


#: Every (reason, figure) where the exact sums part from the float ones, counted over the table:
#: 8 price lists × 8 availables. The same in EUR and USD: the table's digits are the base's.
_NAMED = {
    # 9.995 (twice), 2.675, 1.005 and 8.125, each over the 8 availables (0.005 is a binary hair
    # above the half, so `round()` already took it up).
    ("half", "charge"): 40,
    # The three lists with a charge on a half: their totals are the listed charges, over 8.
    ("listed", "total"): 24,
    # Where the month lands moves with the total, except where an available on a half moves it
    # back (4 of the 24).
    ("listed", "expected"): 20,
    # An available on a half (300.005 under one bill of 210.00 and under the thirds).
    ("half", "expected"): 2,
}


@pytest.mark.parametrize("base", _BASES)
def test_the_exact_sums_agree_with_the_float_ones_but_the_named(base: str) -> None:
    reasons = _parted(base)

    assert {key: reasons.get(key, 0) for key in _NAMED} == _NAMED
    assert set(reasons) <= set(_NAMED)


@pytest.mark.parametrize("base", _BASES)
def test_the_total_is_the_sum_of_the_listed_charges(base: str) -> None:
    """Two medians on half a cent list as 10.00 each and add up to 20.00, in the base."""
    planned = _exact((9.995, 9.995), 0.0, base)

    assert planned.charges_in_base == (
        (_DAY, "bill 0", Money(Decimal("10.00"), base)),
        (_DAY + timedelta(days=1), "bill 1", Money(Decimal("10.00"), base)),
    )
    assert planned.total_in_base == Money(Decimal("20.00"), base)


@pytest.mark.parametrize("base", _BASES)
def test_a_charge_without_a_price_is_listed_withheld_and_the_month_end_unknown(base: str) -> None:
    planned = _exact((210.0, math.nan), 300.0, base)

    assert planned.count == 2
    assert planned.total_in_base == Money(Decimal("210.00"), base), "the charges that have a price"
    assert planned.charges_in_base[1][2] is None
    assert expected_end_of_month_in_base(Money(Decimal("300"), base), planned) is None


@pytest.mark.parametrize("base", _BASES)
def test_where_the_month_lands_is_a_subtraction_that_never_rounds(base: str) -> None:
    planned = _exact((210.0,), 0.0, base)

    assert expected_end_of_month_in_base(Money(Decimal("300.00"), base), planned) == Money(
        Decimal("90.00"), base
    )
    assert expected_end_of_month_in_base(Money(Decimal("180.01"), base), planned) == Money(
        Decimal("-29.99"), base
    )
    assert expected_end_of_month_in_base(Money(Decimal("300.00"), base), None) is None
    assert expected_end_of_month_in_base(None, planned) is None


def test_an_available_in_another_currency_is_refused() -> None:
    planned = _exact((210.0,), 0.0, "EUR")

    with pytest.raises(CurrencyMismatchError):
        expected_end_of_month_in_base(Money(Decimal("300"), "USD"), planned)


def test_charges_on_one_day_with_one_name_keep_a_stated_order() -> None:
    """Ordered by day, name and amount, a charge without a price last: the order the float tuples
    sorted in, where a NaN had none."""
    planned = _envelope_charges(
        [
            (_DAY, "Gym", None),
            (_DAY, "Gym", from_minor(2500, "EUR")),
            (_DAY, "Gym", from_minor(1999, "EUR")),
        ],
        "EUR",
    )

    assert [amount for _, _, amount in planned.charges_in_base] == [
        from_minor(1999, "EUR"), from_minor(2500, "EUR"), None
    ]
    assert planned.next_date == _DAY


def test_the_charges_lie_on_the_bases_grid() -> None:
    """A base without decimals: 1,234.5 yen is 1,235, and the total is the listed figures."""
    planned = _exact((1234.5, 100.4), 0.0, "JPY")

    assert [amount for _, _, amount in planned.charges_in_base] == [
        Money(Decimal("1235"), "JPY"), Money(Decimal("100"), "JPY")
    ]
    assert planned.total_in_base == Money(Decimal("1335"), "JPY")


async def test_planned_for_month_is_in_the_base(
    db_session: AsyncSession, base_currency: BaseCurrency, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Through the database, with EUR and with USD as the base: the charges and their total are
    `Money` of the base, each price read once."""
    today = date(2026, 6, 5)
    bill = RecurringExpenseGroup(
        key_kind="name", key_value="energie co", label="Energie Co", counterparty_iban=None,
        category_id="cat_fixed_costs", category_name="Fixed costs", cadence="monthly",
        figures=figures(104.995, 99.0, annual=1259.94, base=base_currency), occurrences=6,
        first_date=date(2026, 1, 10), last_date=date(2026, 5, 10),
        next_expected_date=date(2026, 6, 10), is_active=True, amount_trend=None, confidence=0.9,
        is_subscription=False, is_fixed_cost=True,
    )

    async def detected(*_args: object, **_kwargs: object) -> list[RecurringExpenseGroup]:
        return [bill]

    monkeypatch.setattr(budget_planned, "detect_recurring_expenses", detected)
    planned = await budget_planned.planned_for_month(
        db_session, month_key="2026-06", category_ids=["cat_fixed_costs"], today=today
    )

    charges = planned["cat_fixed_costs"]
    assert charges.total_in_base == Money(Decimal("105.00"), base_currency)
    assert charges.charges_in_base == (
        (date(2026, 6, 10), "Energie Co", Money(Decimal("105.00"), base_currency)),
    )
