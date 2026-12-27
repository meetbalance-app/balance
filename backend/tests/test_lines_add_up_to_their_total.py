"""Lines shown beside their total add up to it (V8, the owner's decision of 1 October 2026, #1849).

Each currency's total is converted into the base once (ADR-0045), so categories in another
currency, each converted on its own, need not add up to the total they stand under: two categories
of 0.07 dollars at 1.25 dollars a euro are 0.056 euros each, 0.06 + 0.06 on the screen, under a
total of 0.14 dollars, 0.112 euros, 0.11. The owner's answer: the total is spread over the lines by
the largest-remainder method (each line rounded down, the units left to the largest remainders,
#2106), so they add up. `exact_figures.spread` does it,
`money_agg.category_totals_in_base(..., spread=True)` applies it per scope, and the dashboard's
category breakdown (the Money flow card) and the Insights month read it.
"""
from __future__ import annotations

import math
from datetime import date
from decimal import Decimal
from fractions import Fraction

import pytest
from hypothesis import assume, given
from hypothesis import strategies as st
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, from_minor, to_minor
from app.models.account import Account
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import exact_figures, fx, money_agg
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency


def _eur(text: str) -> Money:
    return Money(Decimal(text), "EUR")


def test_two_lines_of_a_cent_each_add_up_to_their_total() -> None:
    lines = [Fraction(56, 1000), Fraction(56, 1000)]
    # Each rounded on its own: 0.06 + 0.06 = 0.12 under a total of 0.11.
    parts = exact_figures.spread(_eur("0.11"), lines)
    assert parts == [_eur("0.06"), _eur("0.05")]
    assert sum((p.amount for p in parts), Decimal(0)) == Decimal("0.11")


def test_a_line_on_the_grid_keeps_its_figure() -> None:
    lines = [Fraction(1234, 100), Fraction(5, 100), Fraction(0)]
    assert exact_figures.spread(_eur("12.39"), lines) == [_eur("12.34"), _eur("0.05"), _eur("0")]


def test_lines_below_zero_split_like_their_magnitudes() -> None:
    lines = [Fraction(-56, 1000), Fraction(-56, 1000)]
    assert exact_figures.spread(_eur("-0.11"), lines) == [_eur("-0.06"), _eur("-0.05")]


def test_lines_of_both_signs_are_not_spread_and_none_is_no_split() -> None:
    assert exact_figures.spread(_eur("0.00"), [Fraction(1, 100), Fraction(-1, 100)]) is None
    assert exact_figures.spread(_eur("0.00"), []) == []
    assert exact_figures.spread(_eur("0.00"), [Fraction(0), Fraction(0)]) == [_eur("0"), _eur("0")]


def test_a_loan_beside_the_accounts_is_spread_too_where_both_signs_may_be() -> None:
    """#1919: at 1.111111 dollars a euro, 1,000.05 dollars is 900.05 on its own and -2,000 dollars
    -1,800.00, -899.95 together under a total of -899.96."""
    quote = Fraction("1.111111")
    lines = [Fraction("1000.05") / quote, Fraction(-2000) / quote]
    assert exact_figures.spread_signed(_eur("-899.96"), lines) == [_eur("900.04"), _eur("-1800.00")]


def test_lines_of_one_sign_are_spread_by_spread_where_both_signs_may_be() -> None:
    for total, lines in (
        (_eur("0.11"), [Fraction(56, 1000), Fraction(56, 1000)]),
        (_eur("-0.11"), [Fraction(-56, 1000), Fraction(-56, 1000)]),
        (_eur("12.39"), [Fraction(1234, 100), Fraction(5, 100), Fraction(0)]),
        (_eur("0.00"), []),
    ):
        assert exact_figures.spread_signed(total, lines) == exact_figures.spread(total, lines)


def test_lines_of_both_signs_take_a_gap_of_more_than_a_unit_each() -> None:
    """A total 2.2 cents above two lines of 100.4 and -99.6 cents: rounded down, they leave three
    cents for two lines. The gap goes by each line's size first, 101.5044 and -98.5044 cents."""
    lines = [Fraction("1.004"), Fraction("-0.996")]
    assert exact_figures.spread_signed(_eur("0.03"), lines) == [_eur("1.02"), _eur("-0.99")]


@given(
    st.lists(st.integers(-(10**9), 10**9), min_size=2, max_size=6),
    st.integers(1, 10**4),
    st.integers(-3, 3),
)
def test_lines_of_any_sign_add_up_and_stay_within_the_gap_of_their_value(
    numerators: list[int], denominator: int, offset: int
) -> None:
    assume(any(numerators))
    lines = [Fraction(numerator, 100 * denominator) for numerator in numerators]
    whole = math.floor(sum(lines) * 100) + offset
    gap = abs(whole - sum(lines) * 100)
    parts = exact_figures.spread_signed(from_minor(whole, "EUR"), lines)
    assert sum(to_minor(part) for part in parts) == whole
    assert all(abs(to_minor(part) - line * 100) < gap + 1 for part, line in zip(parts, lines, strict=True))


def test_a_line_on_the_grid_is_not_moved_a_cent_by_its_small_neighbours() -> None:
    """#2106: 0.10 beside two lines of a quarter cent, under their sum 0.105 rounded to 0.11. Split in
    proportion, the cent left over went to the line already on the grid, 0.11/0.00/0.00; each line
    is its own value rounded down or up, so the cent goes to a quarter cent."""
    lines = [Fraction(10, 100), Fraction(25, 10000), Fraction(25, 10000)]
    assert exact_figures.spread(_eur("0.11"), lines) == [_eur("0.10"), _eur("0.01"), _eur("0.00")]
    assert exact_figures.spread(_eur("-0.11"), [-line for line in lines]) == [
        _eur("-0.10"), _eur("-0.01"), _eur("0.00")
    ]


def test_a_total_out_of_the_lines_reach_is_split_in_proportion_at_once() -> None:
    """A total no rounding of the lines reaches (a fold of several currencies can stand a unit or
    two off their sum) is split in proportion: handing it out a unit at a time would take as many
    steps as it has units."""
    assert exact_figures.spread(_eur("2.00"), [Fraction(75, 100), Fraction(25, 100)]) == [
        _eur("1.50"), _eur("0.50")
    ]
    assert exact_figures.spread(_eur("240000000000000.01"), [Fraction(1)]) == [_eur("240000000000000.01")]


def _cents_rounded_once(value: Fraction) -> int:
    """`value` euros in whole cents, a half away from zero: the money core's one rule."""
    whole, rest = divmod(abs(value.numerator) * 100, value.denominator)
    whole += 2 * rest >= value.denominator
    return whole if value >= 0 else -whole


@given(
    # A line on the grid among lines of a few cents and a part of one, where it stands: the shape
    # in which a split in proportion moved the line on the grid (one draw in fifteen, measured).
    st.lists(st.tuples(st.integers(0, 3), st.integers(1, 399)), min_size=1, max_size=5),
    st.integers(0, 10**4),
    st.integers(0, 5),
    st.booleans(),
)
def test_lines_of_one_sign_each_stay_at_their_floor_or_ceiling(
    cents: list[tuple[int, int]], on_the_grid: int, at: int, below_zero: bool
) -> None:
    """#2106: under the total their exact sum rounds to, every line of one sign is its own value
    rounded down or up, never a cent further, and the lines add up to the total."""
    sign = -1 if below_zero else 1
    cents.insert(at, (on_the_grid, 0))
    lines = [sign * (Fraction(whole) + Fraction(part, 400)) / 100 for whole, part in cents]
    whole = _cents_rounded_once(sum(lines, Fraction(0)))
    parts = exact_figures.spread(from_minor(whole, "EUR"), lines)
    assert parts is not None
    assert sum(to_minor(part) for part in parts) == whole
    assert all(
        to_minor(part) in (math.floor(line * 100), math.ceil(line * 100))
        for part, line in zip(parts, lines, strict=True)
    ), (lines, parts)


def test_an_exact_value_is_each_currency_at_its_ratio_before_any_rounding() -> None:
    quotes = {"EUR": Decimal(1), "USD": Decimal("1.25")}
    assert exact_figures.exact_value({"EUR": 100, "USD": 7}, "EUR", quotes) == Fraction(
        1056, 1000
    )
    assert exact_figures.exact_value({"USD": 7}, "USD", quotes) == Fraction(7, 100)
    assert exact_figures.exact_value({"CHF": 7}, "EUR", quotes) is None
    assert exact_figures.exact_value({"USD": None}, "EUR", quotes) is None


@pytest.mark.asyncio
async def test_the_categories_of_a_scope_add_up_to_its_spend(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    db_session.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db_session.add_all([
        Category(id="cat_lat_a", name="A"),
        Category(id="cat_lat_b", name="B"),
        Account(id="acc_lat", iban="NL00LATA0000000001", name="Lines", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True),
    ])
    await db_session.flush()
    db_session.add_all(
        Transaction(id=f"lat_{n}", account_id="acc_lat", booking_date=date(2026, 8, 3 + n),
                    amount=amount, currency=currency, category_id=category)
        for n, (category, amount, currency) in enumerate([
            ("cat_lat_a", -0.07, "USD"), ("cat_lat_b", -0.07, "USD"), ("cat_lat_a", -10.0, "EUR"),
        ])
    )
    await db_session.commit()
    conditions = [Transaction.account_id == "acc_lat", Transaction.amount < 0]
    conversion = (base_currency.code, await fx.load_quotes(db_session))
    alone = await money_agg.category_totals_in_base(
        db_session, conditions, *conversion, absolute=True
    )
    spread = await money_agg.category_totals_in_base(
        db_session, conditions, *conversion, absolute=True, spread=True
    )
    total = await money_agg.sum_amount_in_base(db_session, conditions, *conversion, absolute=True)
    assert total is not None
    assert sum((m.amount for m in spread.values() if m), Decimal(0)) == total.amount
    if base_currency.code == "EUR":
        # 10.00 euros and 0.14 dollars are 10.11 converted once; each category on its own would
        # print 10.06 + 0.06. Each is its value rounded down, 1005 and 5 cents of 1005.6 and 5.6,
        # and the cent left goes to the one furthest above its part: both 0.6, so the earlier (#2106;
        # split in proportion it went to B).
        assert {cid: m and m.amount for cid, m in alone.items()} == {
            "cat_lat_a": Decimal("10.06"), "cat_lat_b": Decimal("0.06")
        }
        assert {cid: m and m.amount for cid, m in spread.items()} == {
            "cat_lat_a": Decimal("10.06"), "cat_lat_b": Decimal("0.05")
        }
    by_month = await money_agg.category_totals_in_base_by_month(
        db_session, conditions, *conversion, absolute=True, spread=True
    )
    assert by_month == {"2026-08": spread}
