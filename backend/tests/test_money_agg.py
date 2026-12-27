"""FX-aware + split-aware money aggregation helpers.

Reconciles two worked examples directly:
- mixed-currency sums convert (1000 EUR + 1000 USD @0.8 -> 1800, not 2000);
- split transactions attribute to their split categories, never double-counting the
  whole amount onto the parent category.

EVERY TEST RUNS TWICE, with EUR as the base and with USD (`base_currency`, #1849): the figures are
in the installation's base, and the dollar's figure is the euro's converted once
(`BaseCurrency.of`). The dollar's quote is 1.25, so both land on the cent.
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from typing import TypeVar

import pytest
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import exact_figures, fx, money_agg
from tests.conftest import USD_RATE, BaseCurrency, test_engine

pytestmark = pytest.mark.asyncio

_K = TypeVar("_K")


def _n(figure: Money | None) -> float:
    """An exact figure as a number to hold to `pytest.approx`; NaN where it is withheld."""
    return math.nan if figure is None else float(figure.amount)


def _ns(figures: Mapping[_K, Money | None]) -> dict[_K, float]:
    return {key: _n(figure) for key, figure in figures.items()}


def _nss(by_month: Mapping[str, Mapping[_K, Money | None]]) -> dict[str, dict[_K, float]]:
    return {month: _ns(figures) for month, figures in by_month.items()}


async def _seed(db: AsyncSession) -> None:
    db.add_all(
        [
            Account(id="a_eur", iban="NL00EUR0000000001", name="Main", balance=500.0,
                    currency="EUR", is_active=True, is_manual=False, is_own_account=True),
            Account(id="a_usd", iban="NL00USD0000000001", name="Travel", balance=200.0,
                    currency="USD", is_active=True, is_manual=False, is_own_account=True),
            ExchangeRate(currency="USD", rate=USD_RATE, source="test"),  # 1 USD = 0.80 EUR
            Category(id="c_groc", name="Groceries"),
            Category(id="c_din", name="Dining"),
        ]
    )
    await db.flush()


def _txn(tid: str, account: str, amount: float, currency: str, category_id: str | None = None):
    return Transaction(
        id=tid, account_id=account, booking_date=date(2026, 6, 5), value_date=date(2026, 6, 5),
        amount=amount, currency=currency, category_id=category_id, counterparty_name="Shop",
        is_internal_transfer=False,
    )


def _labelled(tid: str, account: str, amount: float, currency: str, label: str) -> Transaction:
    """A transaction with an explicit counterparty label — for grouped_in_base merchant groupings."""
    txn = _txn(tid, account, amount, currency)
    txn.counterparty_name = label
    return txn


async def test_sum_amount_in_base_converts_mixed_currencies(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)
    db_session.add_all([_txn("t1", "a_eur", 1000.0, "EUR"), _txn("t2", "a_usd", 1000.0, "USD")])
    await db_session.commit()
    conversion = await exact_figures.conversion(db_session)

    total = _n(await money_agg.sum_amount_in_base(db_session, [Transaction.amount > 0], *conversion))
    # Reconciled: 1000 EUR + 1000 USD@0.8 = 1800, NOT the old 2000.
    assert total == pytest.approx(base_currency.of(1800.0))


async def test_sum_by_currency_in_base_for_account_balances(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)
    await db_session.commit()
    conversion = await exact_figures.conversion(db_session)
    total = _n(await money_agg.sum_by_currency_in_base(
        db_session, Account.balance, Account.currency, [Account.is_active.is_(True)], *conversion
    ))
    # 500 EUR + 200 USD@0.8 = 660.
    assert total == pytest.approx(base_currency.of(660.0))


async def test_category_totals_are_split_aware(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)
    # A -100 EUR expense split 30/70 across two categories; parent category is c_groc.
    split_txn = _txn("s1", "a_eur", -100.0, "EUR", category_id="c_groc")
    split_txn.splits = [
        {"category_id": "c_groc", "amount": -30.0},
        {"category_id": "c_din", "amount": -70.0},
    ]
    db_session.add(split_txn)
    await db_session.commit()
    conversion = await exact_figures.conversion(db_session)

    totals = _ns(await money_agg.category_totals_in_base(
        db_session, [Transaction.amount < 0], *conversion, absolute=True
    ))
    assert totals.get("c_groc") == pytest.approx(base_currency.of(30.0))
    assert totals.get("c_din") == pytest.approx(base_currency.of(70.0))
    # The whole 100 is NOT double-counted onto the parent category.
    assert totals.get("c_groc") != pytest.approx(base_currency.of(100.0))
    assert sum(totals.values()) == pytest.approx(base_currency.of(100.0))


async def test_category_totals_combine_fx_and_splits(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session)
    # Un-split USD expense: -50 USD -> 40 EUR to Dining.
    db_session.add(_txn("u1", "a_usd", -50.0, "USD", category_id="c_din"))
    # Split EUR expense: -100 EUR -> 30 Groceries + 70 Dining.
    split_txn = _txn("s1", "a_eur", -100.0, "EUR", category_id="c_groc")
    split_txn.splits = [
        {"category_id": "c_groc", "amount": -30.0},
        {"category_id": "c_din", "amount": -70.0},
    ]
    db_session.add(split_txn)
    await db_session.commit()
    conversion = await exact_figures.conversion(db_session)

    totals = _ns(await money_agg.category_totals_in_base(
        db_session, [Transaction.amount < 0], *conversion, absolute=True
    ))
    assert totals.get("c_groc") == pytest.approx(base_currency.of(30.0))
    # split part + converted USD
    assert totals.get("c_din") == pytest.approx(base_currency.of(70.0 + 40.0))


async def test_empty_splits_list_is_treated_as_unsplit(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """A stray ``splits = []`` (empty list, not None) must attribute the whole amount to
    the parent category, not silently drop the row from the breakdown."""
    await _seed(db_session)
    txn = _txn("es1", "a_eur", -80.0, "EUR", category_id="c_groc")
    txn.splits = []  # empty list — the degenerate case the guard protects against
    db_session.add(txn)
    await db_session.commit()
    conversion = await exact_figures.conversion(db_session)

    totals = _ns(await money_agg.category_totals_in_base(
        db_session, [Transaction.amount < 0], *conversion, absolute=True
    ))
    assert totals.get("c_groc") == pytest.approx(base_currency.of(80.0))
    # The category breakdown reconciles with the headline expense total (no dropped row).
    headline = _n(await money_agg.sum_amount_in_base(
        db_session, [Transaction.amount < 0], *conversion, absolute=True
    ))
    assert sum(totals.values()) == pytest.approx(headline)


async def test_category_totals_fold_multiple_currencies_in_one_category(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """Two un-split expenses in the SAME category but different currencies must be converted
    to the base *and accumulated* — not raw-summed across currencies, not overwritten."""
    await _seed(db_session)
    db_session.add_all([
        _txn("mc1", "a_eur", -100.0, "EUR", category_id="c_groc"),
        _txn("mc2", "a_usd", -50.0, "USD", category_id="c_groc"),
    ])
    await db_session.commit()
    conversion = await exact_figures.conversion(db_session)

    totals = _ns(await money_agg.category_totals_in_base(
        db_session, [Transaction.amount < 0], *conversion, absolute=True
    ))
    # 100 EUR + (50 USD @0.8 = 40 EUR) = 140 EUR.
    assert totals.get("c_groc") == pytest.approx(base_currency.of(140.0))
    # The breakdown reconciles with the FX-folded headline (nothing lost/double-counted).
    headline = _n(await money_agg.sum_amount_in_base(
        db_session, [Transaction.amount < 0], *conversion, absolute=True
    ))
    assert sum(totals.values()) == pytest.approx(headline)


async def test_category_totals_convert_foreign_currency_split_parts(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """A foreign-currency split transaction's parts must be FX-converted per part, in the
    parent's currency — not attributed at face value as if they were in the base."""
    await _seed(db_session)
    split_txn = _txn("us1", "a_usd", -50.0, "USD", category_id="c_groc")
    split_txn.splits = [
        {"category_id": "c_groc", "amount": -20.0},
        {"category_id": "c_din", "amount": -30.0},
    ]
    db_session.add(split_txn)
    await db_session.commit()
    conversion = await exact_figures.conversion(db_session)

    totals = _ns(await money_agg.category_totals_in_base(
        db_session, [Transaction.amount < 0], *conversion, absolute=True
    ))
    # USD @0.8: 20 USD -> 16 EUR, 30 USD -> 24 EUR.
    assert totals.get("c_groc") == pytest.approx(base_currency.of(16.0))
    assert totals.get("c_din") == pytest.approx(base_currency.of(24.0))
    # Parts still reconcile to the FX-converted parent (50 USD -> 40 EUR).
    assert sum(totals.values()) == pytest.approx(base_currency.of(40.0))


async def test_category_totals_respect_caller_filters(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """Both the un-split and the split expansion queries must honour the caller's row filters
    (date/direction/account), so a transaction *outside* the requested scope never leaks into
    the breakdown — whether it is split or not."""
    await _seed(db_session)
    # An un-split INCOME transaction, and a split INCOME transaction, while the caller asks
    # only for expenses (amount < 0).
    db_session.add(_txn("in0", "a_eur", 200.0, "EUR", category_id="c_din"))
    income_split = _txn("in1", "a_eur", 100.0, "EUR", category_id="c_groc")
    income_split.splits = [
        {"category_id": "c_groc", "amount": 40.0},
        {"category_id": "c_din", "amount": 60.0},
    ]
    db_session.add(income_split)
    await db_session.commit()
    conversion = await exact_figures.conversion(db_session)

    totals = _ns(await money_agg.category_totals_in_base(
        db_session, [Transaction.amount < 0], *conversion, absolute=True
    ))
    # Only expenses were requested; both income rows are out of scope -> empty breakdown.
    assert totals == {}


async def test_category_totals_zero_group_folds_to_zero(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """A (category, currency) group whose amounts net to exactly 0 contributes 0 — never a
    stray rate*1 from a truthiness fallback."""
    await _seed(db_session)
    db_session.add_all([
        _txn("cz1", "a_eur", 25.0, "EUR", category_id="c_groc"),
        _txn("cz2", "a_eur", -25.0, "EUR", category_id="c_groc"),
    ])
    await db_session.commit()
    conversion = await exact_figures.conversion(db_session)

    totals = _ns(await money_agg.category_totals_in_base(
        db_session, [Transaction.account_id == "a_eur"], *conversion
    ))
    assert totals.get("c_groc") == pytest.approx(base_currency.of(0.0))


async def test_category_totals_zero_split_part_contributes_zero(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """A split part of amount 0.0 attributes exactly 0 to its category (not a rate*1 fallback),
    and the parts still sum to the parent amount."""
    await _seed(db_session)
    split_txn = _txn("zsp", "a_eur", -60.0, "EUR", category_id="c_groc")
    split_txn.splits = [
        {"category_id": "c_din", "amount": 0.0},
        {"category_id": "c_groc", "amount": -60.0},
    ]
    db_session.add(split_txn)
    await db_session.commit()
    conversion = await exact_figures.conversion(db_session)

    totals = _ns(await money_agg.category_totals_in_base(
        db_session, [Transaction.amount < 0], *conversion, absolute=True
    ))
    assert totals.get("c_din") == pytest.approx(base_currency.of(0.0))
    assert totals.get("c_groc") == pytest.approx(base_currency.of(60.0))
    assert sum(totals.values()) == pytest.approx(base_currency.of(60.0))


async def test_sum_in_base_zero_currency_subtotal_folds_to_zero(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """A currency subtotal of exactly 0 (equal in/out flows) contributes exactly 0."""
    await _seed(db_session)
    db_session.add_all([
        _txn("zc1", "a_usd", 40.0, "USD"),
        _txn("zc2", "a_usd", -40.0, "USD"),
    ])
    await db_session.commit()
    conversion = await exact_figures.conversion(db_session)

    total = _n(await money_agg.sum_amount_in_base(db_session, [Transaction.currency == "USD"], *conversion))
    assert total == pytest.approx(base_currency.of(0.0))


async def test_helpers_are_noop_on_eur_only_data(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """Regression guard: on all-EUR data the FX helpers equal the plain raw sums — in the euro
    base as they are, in another base converted once."""
    await _seed(db_session)
    db_session.add_all([
        _txn("e1", "a_eur", -20.0, "EUR", category_id="c_groc"),
        _txn("e2", "a_eur", -30.0, "EUR", category_id="c_din"),
    ])
    await db_session.commit()
    conversion = await exact_figures.conversion(db_session)
    total = _n(await money_agg.sum_amount_in_base(db_session, [Transaction.amount < 0], *conversion))
    assert total == pytest.approx(base_currency.of(-50.0))
    totals = _ns(await money_agg.category_totals_in_base(
        db_session, [Transaction.amount < 0], *conversion, absolute=True
    ))
    assert totals == {
        "c_groc": pytest.approx(base_currency.of(20.0)),
        "c_din": pytest.approx(base_currency.of(30.0)),
    }


# ── grouped_in_base (label→base merchant/period fold) ─────────────────────────
# Exercises the real money_agg.grouped_in_base directly: the FX fold per
# (label, currency) and the normalize_label merchant-merge branch had no test — its mutmut
# mutants were un-killable and only integration line-coverage touched it.
async def test_grouped_in_base_folds_currencies_per_label(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """One label spanning two currencies is summed per (label, currency) then FX-converted —
    never raw-added 1:1."""
    await _seed(db_session)
    db_session.add_all(
        [
            _labelled("g1", "a_eur", 1000.0, "EUR", "ACME"),
            _labelled("g2", "a_usd", 1000.0, "USD", "ACME"),
        ]
    )
    await db_session.commit()
    conversion = await exact_figures.conversion(db_session)
    totals = _ns(await money_agg.grouped_in_base(
        db_session, Transaction.counterparty_name, Transaction.amount,
        [Transaction.amount > 0], *conversion,
    ))
    # 1000 EUR + 1000 USD@0.8 = 1800 under the one label, NOT 2000.
    assert totals == {"ACME": pytest.approx(base_currency.of(1800.0))}


async def test_grouped_in_base_normalizes_label_case_and_whitespace(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """With normalize_label, labels differing only by case/whitespace merge into one row and the
    highest-value variant becomes the canonical display name."""
    await _seed(db_session)
    db_session.add_all(
        [
            _labelled("n1", "a_eur", 800.0, "EUR", "ACME  Corp"),  # higher value → canonical name
            _labelled("n2", "a_eur", 200.0, "EUR", "acme corp"),
        ]
    )
    await db_session.commit()
    conversion = await exact_figures.conversion(db_session)
    totals = _ns(await money_agg.grouped_in_base(
        db_session, Transaction.counterparty_name, Transaction.amount,
        [Transaction.amount > 0], *conversion, normalize_label=True,
    ))
    assert totals == {"ACME  Corp": pytest.approx(base_currency.of(1000.0))}


async def test_grouped_in_base_without_normalize_keeps_label_variants_separate(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """Without normalize_label the raw labels stay distinct rows (no merchant-merge)."""
    await _seed(db_session)
    db_session.add_all(
        [
            _labelled("s1", "a_eur", 800.0, "EUR", "ACME  Corp"),
            _labelled("s2", "a_eur", 200.0, "EUR", "acme corp"),
        ]
    )
    await db_session.commit()
    conversion = await exact_figures.conversion(db_session)
    totals = _ns(await money_agg.grouped_in_base(
        db_session, Transaction.counterparty_name, Transaction.amount,
        [Transaction.amount > 0], *conversion,
    ))
    assert totals == {
        "ACME  Corp": pytest.approx(base_currency.of(800.0)),
        "acme corp": pytest.approx(base_currency.of(200.0)),
    }


async def test_grouped_in_base_zero_group_folds_to_zero(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """An (label, currency) group whose amounts net to exactly 0 contributes 0 from
    ``grouped_in_base`` — never a stray rate*1 from a truthiness fallback (sibling of the
    category-totals zero-fold above, on the other ``s or 0`` site)."""
    await _seed(db_session)
    db_session.add_all([
        _labelled("ez1", "a_eur", 40.0, "EUR", "Shop Zero"),
        _labelled("ez2", "a_eur", -40.0, "EUR", "Shop Zero"),
    ])
    await db_session.commit()
    conversion = await exact_figures.conversion(db_session)

    grouped = _ns(await money_agg.grouped_in_base(
        db_session, Transaction.counterparty_name, Transaction.amount,
        [Transaction.account_id == "a_eur"], *conversion,
    ))
    assert grouped.get("Shop Zero") == pytest.approx(base_currency.of(0.0))


async def test_category_totals_by_month_are_the_plain_totals_per_month(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """#1532: the month form is the plain one per month (the splits, the conversion, the exclusion
    per part and the stated order included), and it asks in two statements however many months:
    the two sums, at the conversion read before them."""
    await _seed(db_session)
    db_session.add(Category(id="c_out", name="Left out"))
    june = _txn("k1", "a_eur", -40.0, "EUR", category_id="c_groc")
    july = _txn("k2", "a_usd", -50.0, "USD", category_id="c_din")
    july.booking_date = date(2026, 7, 3)
    split = _txn("k3", "a_eur", -100.0, "EUR", category_id="c_out")
    split.booking_date = date(2026, 7, 9)
    split.splits = [
        {"category_id": "c_groc", "amount": -30.0},
        {"category_id": "c_out", "amount": -70.0},
    ]
    db_session.add_all([june, july, split])
    await db_session.commit()
    conversion = await exact_figures.conversion(db_session)

    selects = {"n": 0}

    def _on_exec(conn, cursor, statement, params, context, executemany):  # noqa: ANN001 — SQLAlchemy's event signature, untyped by the library
        if statement.lstrip().upper().startswith("SELECT"):
            selects["n"] += 1

    event.listen(test_engine.sync_engine, "before_cursor_execute", _on_exec)
    try:
        by_month = _nss(await money_agg.category_totals_in_base_by_month(
            db_session, [], *conversion, excluded_category_ids=["c_out"]
        ))
    finally:
        event.remove(test_engine.sync_engine, "before_cursor_execute", _on_exec)

    assert selects["n"] == 2
    assert set(by_month) == {"2026-06", "2026-07"}
    for month, start, end in (
        ("2026-06", date(2026, 6, 1), date(2026, 7, 1)),
        ("2026-07", date(2026, 7, 1), date(2026, 8, 1)),
    ):
        plain = _ns(await money_agg.category_totals_in_base(
            db_session, [Transaction.booking_date >= start, Transaction.booking_date < end], *conversion,
            excluded_category_ids=["c_out"],
        ))
        assert by_month[month] == pytest.approx(plain)
        assert list(by_month[month]) == list(plain), "the same stated order"
    # USD @0.8: 50 USD -> 40 EUR. The split's 30 reaches groceries; its 70 counts nowhere.
    assert by_month["2026-07"] == pytest.approx(
        {"c_din": base_currency.of(-40.0), "c_groc": base_currency.of(-30.0)}
    )
    assert by_month["2026-06"] == pytest.approx({"c_groc": base_currency.of(-40.0)})


# ── The exact functions (#1849): Money in the base, withheld as None ─────────────
async def test_the_exact_sums_are_money_in_the_base(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """Each exact function returns `Money` in the installation's base."""
    await _seed(db_session)
    split = _txn("x3", "a_usd", -50.0, "USD", category_id="c_groc")
    split.splits = [
        {"category_id": "c_groc", "amount": -20.0},
        {"category_id": "c_din", "amount": -30.0},
    ]
    db_session.add_all([
        _labelled("x1", "a_eur", 1000.0, "EUR", "ACME"),
        _labelled("x2", "a_usd", 1000.0, "USD", "ACME"),
        split,
    ])
    await db_session.commit()
    base = await fx.get_base_currency(db_session)
    quotes = await fx.load_quotes(db_session)

    def money(eur: float) -> Money:
        return Money(Decimal(repr(base_currency.of(eur))), base_currency.code)

    income = await money_agg.sum_amount_in_base(db_session, [Transaction.amount > 0], base, quotes)
    assert income == money(1800.0)
    balances = await money_agg.sum_by_currency_in_base(
        db_session, Account.balance, Account.currency, [Account.is_active.is_(True)], base, quotes
    )
    assert balances == money(660.0)
    grouped = await money_agg.grouped_in_base(
        db_session, Transaction.counterparty_name, Transaction.amount,
        [Transaction.amount > 0], base, quotes, normalize_label=True,
    )
    assert grouped == {"ACME": money(1800.0)}
    totals = await money_agg.category_totals_in_base(
        db_session, [Transaction.amount < 0], base, quotes, absolute=True
    )
    assert totals == {"c_din": money(24.0), "c_groc": money(16.0)}
    by_month = await money_agg.category_totals_in_base_by_month(
        db_session, [Transaction.amount < 0], base, quotes, absolute=True
    )
    assert by_month == {"2026-06": totals}


async def test_a_currency_without_a_quote_withholds_only_its_figures(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """A pound without a rate withholds every figure it is in — None, never a zero and never one
    to one — and no figure it is not in."""
    await _seed(db_session)
    db_session.add_all([
        _txn("w1", "a_eur", -10.0, "EUR", category_id="c_groc"),
        _txn("w2", "a_eur", -12.0, "GBP", category_id="c_din"),
    ])
    await db_session.commit()
    base = await fx.get_base_currency(db_session)
    quotes = await fx.load_quotes(db_session)

    assert await money_agg.sum_amount_in_base(db_session, [], base, quotes) is None
    totals = await money_agg.category_totals_in_base(db_session, [], base, quotes)
    assert totals["c_din"] is None
    assert totals["c_groc"] == Money(Decimal(repr(base_currency.of(-10.0))), base_currency.code)


async def test_a_row_without_its_twin_withholds_its_currency_never_a_zero(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The sums read the whole-minor-unit twins (#1847). A row whose twin is missing — a value the
    trigger could not write exactly — cannot be added exactly, so the figure is withheld: SQL's
    `SUM` skipping it would be a silent zero."""
    await _seed(db_session)
    db_session.add_all([
        _txn("m1", "a_eur", -10.0, "EUR", category_id="c_groc"),
        _txn("m2", "a_eur", -15.0, "EUR", category_id="c_groc"),
    ])
    await db_session.commit()
    await db_session.execute(text("UPDATE transactions SET amount_minor = NULL WHERE id = 'm2'"))
    conversion = await exact_figures.conversion(db_session)

    assert await money_agg.sum_amount_in_base(db_session, [], *conversion) is None
    grouped = await money_agg.grouped_in_base(
        db_session, Transaction.counterparty_name, Transaction.amount, [], *conversion
    )
    assert grouped["Shop"] is None
    assert (await money_agg.category_totals_in_base(db_session, [], *conversion))["c_groc"] is None


async def test_a_branch_is_one_figure(db_session: AsyncSession, base_currency: BaseCurrency) -> None:
    """#1999: with `branches` the totals are keyed on the roots, each currency's total over a root
    and the categories under it converted once. Three payments of 10.01 in the other currency are
    24.02 euros (30.03 x 0.8), where their own folds came to 3 x 8.01, or 37.54 dollars against
    3 x 12.51. A branch nobody paid in is absent, the uncategorised are in none, and a currency
    without a quote withholds its own branch only. The month form says the same per month."""
    await _seed(db_session)
    other = "USD" if base_currency.code == "EUR" else "EUR"
    db_session.add_all([Category(id="c_sub", name="Sub"), Category(id="c_pound", name="Pound")])
    await db_session.flush()
    db_session.add_all([
        *(_txn(f"b{n}", "a_eur", -10.01, other, category_id=c)
          for n, c in enumerate(("c_groc", "c_din", "c_sub"))),
        _txn("b3", "a_eur", -5.0, base_currency.code),
        _txn("b4", "a_eur", -12.0, "GBP", category_id="c_pound"),
    ])
    await db_session.commit()
    conversion = await exact_figures.conversion(db_session)
    branches = {"c_groc": ["c_din", "c_sub"], "c_empty": ["c_nobody"], "c_pound": []}

    folded = await money_agg.category_totals_in_base(
        db_session, [], *conversion, branches=branches
    )
    by_month = await money_agg.category_totals_in_base_by_month(
        db_session, [], *conversion, branches=branches
    )

    once = {"EUR": "-24.02", "USD": "-37.54"}[base_currency.code]
    assert folded == {"c_groc": Money(Decimal(once), base_currency.code), "c_pound": None}
    assert by_month == {"2026-06": folded}
