"""Parity of `money_agg`'s exact fold with the float fold it replaced (#1849, plan #1811, point 5).

The float fold summed each currency with SQL's `SUM` over the Float column and added the
conversions (`fx.to_eur`) as floats, rounding nothing. The exact fold sums the whole-minor-unit
twins and rounds each currency's total once (`fx.sum_to_base`, ADR-0045, decision 4). Over one
ledger in euros, dollars and yen, at quotes as the ECB writes them (the yen without decimals),
every figure of every function is held to two things: THE RULE, computed here on its own from the
rows (each currency's total converted once and the results added), exactly; and THE FLOAT FOLD,
rounded once a half away from zero as the parity dump reads it (`scripts/money_parity.py`).

TO THE CENT WHERE ONE CURRENCY IS CONVERTED. A figure in euros plus one other currency is the same
cent both ways: the euros are whole cents, and the other currency's total lands at least 1/434
(dollars at 1.085) or 1/32474 (yen at 162.37) of a cent away from a half cent, far beyond the float
fold's error, so both round it the same way. WITHIN A CENT WHERE TWO ARE. The exact fold rounds
each converted total and the float fold only their sum, so the two may land a cent apart, and then
the exact figure is the rule's (`test_two_converted_currencies_can_land_a_cent_apart`).

A SECOND ROUNDING FAILS HERE. Forty yen payments of 7 are 280 yen, 1.72 euros; rounded one by one
they would be 1.60. A split of 2,800 yen in forty parts is 17.24 euros, and 17.20 part by part. Two
spellings of one payee in dollars are 1,612.89 euros together, and 1,612.90 when each spelling is
rounded before they are added: in a figure with one converted currency, a cent off the float fold.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, from_minor, round_money, to_minor
from app.models.account import Account
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import fx, money_agg

pytestmark = pytest.mark.asyncio

#: Units per euro, as the ECB publishes them.
QUOTES = {"USD": Decimal("1.0850"), "JPY": Decimal("162.37")}
MAY, JUNE = date(2026, 5, 12), date(2026, 6, 9)

#: A figure's amounts before any fold: (currency, the float the row holds).
Contributions = list[tuple[str, float]]


def _cents(value: float) -> int:
    """A float figure in euro cents, rounded once, a half away from zero, as the parity dump reads
    it."""
    return to_minor(round_money(Decimal(repr(value)), "EUR"))


def _txn(tid: str, amount: float, currency: str, category: str | None, label: str, day: date):
    return Transaction(
        id=tid, account_id=f"a_{currency.lower()}", booking_date=day, value_date=day,
        amount=amount, currency=currency, category_id=category, counterparty_name=label,
        is_internal_transfer=False,
    )


async def _ledger(db: AsyncSession) -> None:
    db.add_all(
        [
            *(
                ExchangeRate(currency=code, rate=1.0 / float(quote), quote=str(quote), source="ecb")
                for code, quote in QUOTES.items()
            ),
            *(Category(id=cid, name=cid) for cid in ("c_inc", "c_food", "c_home", "c_trip")),
            Account(id="a_eur", iban="NL00PAR0000000001", name="E", balance=2500.0,
                    currency="EUR", is_active=True, is_manual=False, is_own_account=True),
            Account(id="a_usd", iban="NL00PAR0000000002", name="U", balance=1834.27,
                    currency="USD", is_active=True, is_manual=False, is_own_account=True),
            Account(id="a_jpy", iban="NL00PAR0000000003", name="J", balance=250000.0,
                    currency="JPY", is_active=True, is_manual=False, is_own_account=True),
            _txn("e1", 3250.0, "EUR", "c_inc", "Employer BV", MAY),
            _txn("e2", 3200.0, "EUR", "c_inc", "EMPLOYER  BV", JUNE),
            _txn("e3", -45.67, "EUR", "c_food", "Bakery", MAY),
            _txn("e4", -120.0, "EUR", "c_home", "Landlord", JUNE),
            _txn("u1", 1500.0, "USD", "c_inc", "ACME Inc", MAY),
            _txn("u2", 249.99, "USD", "c_inc", "acme  inc", JUNE),
            _txn("u3", -19.99, "USD", "c_food", "Diner", MAY),
            _txn("u4", -250.0, "USD", "c_trip", "Hotel", JUNE),
            _txn("j1", 120000.0, "JPY", "c_inc", "Tokyo KK", JUNE),
            _txn("j2", -1500.0, "JPY", "c_food", "Ramen", MAY),
            _txn("j3", -4380.0, "JPY", "c_trip", "Ryokan", JUNE),
            *(_txn(f"k{i}", -7.0, "JPY", "c_trip", "Kiosk", MAY) for i in range(40)),
        ]
    )
    split = _txn("u5", -100.0, "USD", "c_food", "Store", JUNE)
    split.splits = [
        {"category_id": "c_food", "amount": -33.33},
        {"category_id": "c_home", "amount": -66.67},
    ]
    yen_split = _txn("j4", -2800.0, "JPY", "c_trip", "Market", JUNE)
    yen_split.splits = [{"category_id": "c_trip", "amount": -70.0} for _ in range(40)]
    db.add_all([split, yen_split])
    await db.commit()


async def _rows(db: AsyncSession) -> list:
    return (
        await db.execute(
            select(
                Transaction.booking_date, Transaction.currency, Transaction.amount,
                Transaction.category_id, Transaction.splits, Transaction.counterparty_name,
            )
        )
    ).all()


def _category_contributions(rows: Iterable, *, absolute: bool, by_month: bool) -> dict:
    """month (or None) → category → its amounts: every part of a split, else the whole row."""
    figures: dict = defaultdict(lambda: defaultdict(list))
    for r in rows:
        month = r.booking_date.strftime("%Y-%m") if by_month else None
        for part in r.splits or [{"category_id": r.category_id, "amount": r.amount}]:
            amount = abs(part["amount"]) if absolute else part["amount"]
            figures[month][part["category_id"]].append((r.currency, amount))
    return figures


def _assert_parity(
    figures: dict[object, Contributions],
    exact: dict[object, Money | None],
    rates: dict[str, float],
    quotes: dict[str, Decimal],
) -> None:
    """Every figure: the rule exactly, and the float fold to the cent (one converted currency) or
    within a cent (two)."""
    assert set(figures) == set(exact)
    for key, amounts in figures.items():
        natives: dict[str, Decimal] = defaultdict(Decimal)
        for currency, amount in amounts:
            natives[currency] += Decimal(repr(amount))
        rule = from_minor(0, "EUR")
        for currency, total in natives.items():
            converted = fx.to_base(Money(total, currency), "EUR", quotes)
            assert converted is not None
            rule += converted
        assert exact[key] == rule, key
        float_fold = sum(fx.to_eur(amount, currency, rates) for currency, amount in amounts)
        apart = abs(_cents(float_fold) - to_minor(rule))
        assert apart <= (1 if len(set(natives) - {"EUR"}) > 1 else 0), key


# ── The comparisons ──────────────────────────────────────────────────────────────
async def test_every_sum_holds_to_the_rule_and_the_float_fold(db_session: AsyncSession) -> None:
    await _ledger(db_session)
    rates = await fx.load_rates(db_session)
    quotes = await fx.load_quotes(db_session)
    rows = await _rows(db_session)

    for name, conditions, keep, absolute in (
        ("all", [], lambda r: True, False),
        ("income", [Transaction.amount > 0], lambda r: r.amount > 0, False),
        ("expenses", [Transaction.amount < 0], lambda r: r.amount < 0, True),
    ):
        exact = await money_agg.sum_amount_in_base(
            db_session, conditions, "EUR", quotes, absolute=absolute
        )
        amounts = [(r.currency, abs(r.amount) if absolute else r.amount) for r in rows if keep(r)]
        _assert_parity({name: amounts}, {name: exact}, rates, quotes)
        assert exact is not None, name

    balances = await money_agg.sum_by_currency_in_base(
        db_session, Account.balance, Account.currency, [], "EUR", quotes
    )
    accounts = (await db_session.execute(select(Account.currency, Account.balance))).all()
    _assert_parity(
        {"balances": [tuple(a) for a in accounts]}, {"balances": balances}, rates, quotes
    )


async def test_every_grouped_figure_holds_to_the_rule_and_the_float_fold(
    db_session: AsyncSession,
) -> None:
    await _ledger(db_session)
    rates = await fx.load_rates(db_session)
    quotes = await fx.load_quotes(db_session)
    rows = await _rows(db_session)

    by_label: dict[str, Contributions] = defaultdict(list)
    by_month: dict[str, Contributions] = defaultdict(list)
    for r in rows:
        by_label[r.counterparty_name].append((r.currency, r.amount))
        if r.amount < 0:
            by_month[r.booking_date.strftime("%Y-%m")].append((r.currency, -r.amount))
    merged: dict[str, Contributions] = defaultdict(list)
    for label, amounts in by_label.items():
        merged[" ".join(label.split()).casefold()].extend(amounts)

    exact_labels = await money_agg.grouped_in_base(
        db_session, Transaction.counterparty_name, Transaction.amount, [], "EUR", quotes
    )
    _assert_parity(dict(by_label), exact_labels, rates, quotes)
    exact_merged = await money_agg.grouped_in_base(
        db_session, Transaction.counterparty_name, Transaction.amount, [], "EUR", quotes,
        normalize_label=True,
    )
    assert set(exact_merged) == set(by_label) - {"EMPLOYER  BV", "acme  inc"}
    _assert_parity(
        {name: merged[" ".join(name.split()).casefold()] for name in exact_merged},
        exact_merged, rates, quotes,
    )
    exact_months = await money_agg.grouped_in_base(
        db_session, func.strftime("%Y-%m", Transaction.booking_date),
        func.abs(Transaction.amount), [Transaction.amount < 0], "EUR", quotes,
    )
    _assert_parity(dict(by_month), exact_months, rates, quotes)


async def test_every_category_total_holds_to_the_rule_and_the_float_fold(
    db_session: AsyncSession,
) -> None:
    await _ledger(db_session)
    rates = await fx.load_rates(db_session)
    quotes = await fx.load_quotes(db_session)
    rows = await _rows(db_session)

    for absolute in (False, True):
        exact = await money_agg.category_totals_in_base(
            db_session, [], "EUR", quotes, absolute=absolute
        )
        figures = _category_contributions(rows, absolute=absolute, by_month=False)[None]
        _assert_parity(figures, exact, rates, quotes)
    exact_months = await money_agg.category_totals_in_base_by_month(
        db_session, [], "EUR", quotes, absolute=True
    )
    month_figures = _category_contributions(rows, absolute=True, by_month=True)
    assert set(exact_months) == set(month_figures) == {"2026-05", "2026-06"}
    for month, totals in exact_months.items():
        _assert_parity(month_figures[month], totals, rates, quotes)


async def test_a_currency_total_is_rounded_once_not_row_by_row(db_session: AsyncSession) -> None:
    """The three places a second rounding would show, each against the figure a row-by-row,
    part-by-part or spelling-by-spelling rounding would give instead."""
    await _ledger(db_session)
    quotes = await fx.load_quotes(db_session)

    kiosk = await money_agg.sum_amount_in_base(
        db_session, [Transaction.counterparty_name == "Kiosk"], "EUR", quotes
    )
    assert kiosk == Money(Decimal("-1.72"), "EUR")  # forty times -0.04 would be -1.60
    market = await money_agg.category_totals_in_base(
        db_session, [Transaction.counterparty_name == "Market"], "EUR", quotes
    )
    assert market == {"c_trip": Money(Decimal("-17.24"), "EUR")}  # part by part: -17.20
    acme = await money_agg.grouped_in_base(
        db_session, Transaction.counterparty_name, Transaction.amount,
        [Transaction.counterparty_name.ilike("acme%")], "EUR", quotes, normalize_label=True,
    )
    assert acme == {"ACME Inc": Money(Decimal("1612.89"), "EUR")}  # spelling by spelling: 1612.90


async def test_two_converted_currencies_can_land_a_cent_apart(db_session: AsyncSession) -> None:
    """Each currency's total is rounded once and the rounded totals added (ADR-0045, decision 4),
    where the float fold rounded only their sum. 0.03 dollars are 0.0276 euros and 1 yen 0.0062:
    the exact fold gives 0.03 + 0.01 = 0.04, the float fold 0.0338, which is 0.03."""
    await _ledger(db_session)
    db_session.add_all([
        _txn("x1", 0.03, "USD", None, "Cent", MAY),
        _txn("x2", 1.0, "JPY", None, "Cent", MAY),
    ])
    await db_session.commit()
    rates = await fx.load_rates(db_session)
    quotes = await fx.load_quotes(db_session)

    exact = await money_agg.sum_amount_in_base(
        db_session, [Transaction.counterparty_name == "Cent"], "EUR", quotes
    )
    assert exact == Money(Decimal("0.04"), "EUR")
    _assert_parity({"cent": [("USD", 0.03), ("JPY", 1.0)]}, {"cent": exact}, rates, quotes)
    assert _cents(fx.to_eur(0.03, "USD", rates) + fx.to_eur(1.0, "JPY", rates)) == 3
