"""Report-builder datasources are FX-aware and split-aware.

Historically every ``report_planner`` transaction datasource raw-summed
``Transaction.amount``, silently adding unlike currencies 1:1 and ignoring split
transactions. These tests build a mixed-currency (EUR + USD at the ECB's 1.25 dollars to the
euro) fixture with a split transaction and assert each datasource converts into the base and
attributes splits correctly, plus an all-EUR regression guard that the fold is a no-op on
single-currency data. Run with EUR and with USD as the base (#1849): each figure is written as
its euro value and converted once (`BaseCurrency.of`).
"""
from __future__ import annotations

from datetime import date

import pytest
import time_machine
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services.report_planner import _dataset_for_widget
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

pytestmark = pytest.mark.asyncio

_FROM = date(2026, 6, 1)
_TO = date(2026, 6, 30)


async def _seed(db: AsyncSession) -> None:
    db.add_all(
        [
            Account(id="a_eur", iban="NL00EUR0000000001", name="Main", balance=0.0,
                    currency="EUR", is_active=True, is_manual=False, is_own_account=True),
            Account(id="a_usd", iban="NL00USD0000000001", name="Travel", balance=0.0,
                    currency="USD", is_active=True, is_manual=False, is_own_account=True),
            # An ECB quote: the exact conversion withholds a rate typed in euros per unit (#1849).
            ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"),
            Category(id="c_groc", name="Groceries", monthly_budget=1200.0),
            Category(id="c_din", name="Dining", monthly_budget=800.0),
        ]
    )
    await db.flush()


def _txn(tid: str, account: str, amount: float, currency: str, category_id: str | None = None):
    return Transaction(
        id=tid, account_id=account, booking_date=date(2026, 6, 5), value_date=date(2026, 6, 5),
        amount=amount, currency=currency, category_id=category_id, counterparty_name="Shop",
        is_internal_transfer=False,
    )


async def _seed_mixed(db: AsyncSession) -> None:
    """-1000 EUR (Groceries) + -1000 USD = -800 EUR (Dining) + a -100 EUR split 30/70."""
    await _seed(db)
    split = _txn("s1", "a_eur", -100.0, "EUR", category_id="c_groc")
    split.splits = [
        {"category_id": "c_groc", "amount": -30.0},
        {"category_id": "c_din", "amount": -70.0},
    ]
    db.add_all(
        [
            _txn("t1", "a_eur", -1000.0, "EUR", category_id="c_groc"),
            _txn("t2", "a_usd", -1000.0, "USD", category_id="c_din"),
            split,
        ]
    )
    await db.commit()


def _by(rows: list[dict], key: str, value: str) -> dict:
    return next(r for r in rows if r[key] == value)


async def test_top_categories_by_spend_is_fx_and_split_aware(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed_mixed(db_session)
    rows = await _dataset_for_widget(
        db=db_session, datasource_key="top_categories_by_spend",
        from_date=_FROM, to_date=_TO, dimensions=["category"], metrics=["expense"],
        merged_filters={},
    )
    # Groceries: 1000 EUR + 30 (split part) = 1030; Dining: 1000 USD (= 800 EUR) + 70 = 870.
    # Raw (buggy) would have summed the USD 1:1 (1000) and lumped the split onto Groceries.
    assert _by(rows, "category", "Groceries")["expense"] == pytest.approx(base_currency.of(1030.0))
    assert _by(rows, "category", "Dining")["expense"] == pytest.approx(base_currency.of(870.0))
    assert sum(r["expense"] for r in rows) == pytest.approx(base_currency.of(1900.0))


async def test_cashflow_by_category_is_fx_and_split_aware(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed_mixed(db_session)
    rows = await _dataset_for_widget(
        db=db_session, datasource_key="cashflow_by_category",
        from_date=_FROM, to_date=_TO, dimensions=["category"], metrics=["expense", "net"],
        merged_filters={},
    )
    assert _by(rows, "category", "Groceries")["expense"] == pytest.approx(base_currency.of(1030.0))
    assert _by(rows, "category", "Dining")["expense"] == pytest.approx(base_currency.of(870.0))
    # net is signed spend, FX-converted: -1900 euros total across the two categories.
    assert sum(r["net"] for r in rows) == pytest.approx(base_currency.of(-1900.0))


async def test_cashflow_by_account_converts_currencies(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed_mixed(db_session)
    rows = await _dataset_for_widget(
        db=db_session, datasource_key="cashflow_by_account",
        from_date=_FROM, to_date=_TO, dimensions=["account"], metrics=["expense"],
        merged_filters={},
    )
    # EUR account: 1000 + 100 (split parent counts whole) = 1100; USD account: 800 euros.
    assert _by(rows, "account", "Main")["expense"] == pytest.approx(base_currency.of(1100.0))
    assert _by(rows, "account", "Travel")["expense"] == pytest.approx(base_currency.of(800.0))


async def test_transaction_volume_trend_converts_currencies(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed_mixed(db_session)
    rows = await _dataset_for_widget(
        db=db_session, datasource_key="transaction_volume_trend",
        from_date=_FROM, to_date=_TO, dimensions=["month"], metrics=["volume"],
        merged_filters={},
    )
    # 1000 + 800 + 100 = 1900 EUR of volume (raw would be 2100).
    assert _by(rows, "month", "2026-06")["volume"] == pytest.approx(base_currency.of(1900.0))


async def test_top_merchants_converts_currencies(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed_mixed(db_session)
    rows = await _dataset_for_widget(
        db=db_session, datasource_key="top_merchants",
        from_date=_FROM, to_date=_TO, dimensions=["merchant"], metrics=["amount"],
        merged_filters={},
    )
    # All rows are counterparty "Shop"; abs spend = 1000 + 800 + 100 = 1900 EUR.
    assert _by(rows, "merchant", "Shop")["amount"] == pytest.approx(base_currency.of(1900.0))


# June is the month we are in, so its plan stands without a row: a recorded past month without its
# envelope row assigns 0 (#2260).
@time_machine.travel("2026-06-30 12:00:00", tick=False)
async def test_budget_vs_actual_is_fx_aware(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed_mixed(db_session)
    rows = await _dataset_for_widget(
        db=db_session, datasource_key="budget_vs_actual_envelope",
        from_date=_FROM, to_date=_TO, dimensions=["category"],
        metrics=["budget", "actual", "variance"], merged_filters={},
    )
    groceries = _by(rows, "category", "Groceries")
    dining = _by(rows, "category", "Dining")
    # actual is FX-converted and split per part, as the board counts it (#1578): Groceries
    # 1000 + 30 = 1030, Dining 800 (the USD converted, not 1000) + 70 = 870 euros. A budget is
    # kept in the base, whichever it is.
    assert groceries["budget"] == pytest.approx(1200.0)
    assert groceries["actual"] == pytest.approx(base_currency.of(1030.0))
    assert groceries["variance"] == pytest.approx(1200.0 - base_currency.of(1030.0))
    assert dining["actual"] == pytest.approx(base_currency.of(870.0))
    assert dining["variance"] == pytest.approx(800.0 - base_currency.of(870.0))


async def test_profit_loss_totals_convert_currencies(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed_mixed(db_session)
    rows = await _dataset_for_widget(
        db=db_session, datasource_key="profit_loss",
        from_date=_FROM, to_date=_TO, dimensions=["line"], metrics=["amount"],
        merged_filters={"compare_to": "none"},
    )
    total_expense = next(r for r in rows if r["group"] == "expense" and r["kind"] == "total")
    # 1000 EUR + 800 EUR (USD converted) + 100 EUR split = 1900, not 2100 raw.
    assert total_expense["amount"] == pytest.approx(base_currency.of(1900.0))


async def test_money_flow_uses_converted_amounts(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed_mixed(db_session)
    # Add income so the sankey has a source side too.
    db_session.add(_txn("inc", "a_eur", 3000.0, "EUR", category_id="c_groc"))
    await db_session.commit()
    flows = await _dataset_for_widget(
        db=db_session, datasource_key="money_flow",
        from_date=_FROM, to_date=_TO, dimensions=["source", "target"], metrics=["amount"],
        merged_filters={},
    )
    # Total outflow through the hub is the FX-converted spend. Assert the Dining spend leg is
    # 870 EUR, not 1070 raw.
    dining_leg = next(f for f in flows if f["target"] == "Dining")
    assert dining_leg["amount"] == pytest.approx(base_currency.of(870.0))


async def test_empty_splits_list_is_treated_as_unsplit(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """A stray ``splits = []`` must be attributed to the parent category in the split-aware
    datasources, not dropped from the breakdown."""
    await _seed(db_session)
    txn = _txn("es1", "a_eur", -200.0, "EUR", category_id="c_groc")
    txn.splits = []
    db_session.add(txn)
    await db_session.commit()
    rows = await _dataset_for_widget(
        db=db_session, datasource_key="top_categories_by_spend",
        from_date=_FROM, to_date=_TO, dimensions=["category"], metrics=["expense"],
        merged_filters={},
    )
    assert _by(rows, "category", "Groceries")["expense"] == pytest.approx(base_currency.of(200.0))


async def test_empty_splits_list_not_dropped_from_gross_by_category(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """``_gross_by_category`` (money_flow / profit_loss / cashflow_statement) must treat
    ``splits = []`` as unsplit too, mirroring money_agg and ``_split_part_records`` — else a
    stray empty list silently drops the row from the P&L. Pins the two paths against drift."""
    await _seed(db_session)
    txn = _txn("es2", "a_eur", -200.0, "EUR", category_id="c_groc")
    txn.splits = []
    db_session.add(txn)
    await db_session.commit()
    rows = await _dataset_for_widget(
        db=db_session, datasource_key="profit_loss",
        from_date=_FROM, to_date=_TO, dimensions=["line"], metrics=["amount"],
        merged_filters={"compare_to": "none"},
    )
    total_expense = next(r for r in rows if r["group"] == "expense" and r["kind"] == "total")
    # Before the fix this datasource iterated ``splits or []`` = 0 parts → the 200 vanished.
    assert total_expense["amount"] == pytest.approx(base_currency.of(200.0))


async def test_datasources_are_noop_on_eur_only_data(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """Regression guard: with a single currency and no splits, the FX fold reproduces
    the plain raw sums exactly."""
    await _seed(db_session)
    db_session.add_all(
        [
            _txn("e1", "a_eur", -1000.0, "EUR", category_id="c_groc"),
            _txn("e2", "a_eur", -400.0, "EUR", category_id="c_din"),
        ]
    )
    await db_session.commit()
    rows = await _dataset_for_widget(
        db=db_session, datasource_key="top_categories_by_spend",
        from_date=_FROM, to_date=_TO, dimensions=["category"], metrics=["expense"],
        merged_filters={},
    )
    assert _by(rows, "category", "Groceries")["expense"] == pytest.approx(base_currency.of(1000.0))
    assert _by(rows, "category", "Dining")["expense"] == pytest.approx(base_currency.of(400.0))


async def test_split_transaction_count_is_distinct_parents_per_group(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """transaction_count uses DISTINCT-parent-per-group semantics.

    A transaction split into several parts of the SAME category counts ONCE in that category
    (not once per part), and it counts once in every category it touches. Verified: the fix
    removes the per-part inflation while never producing a row that shows money with a 0 count
    (the count lands on the first — money-carrying — part of each group).
    """
    await _seed(db_session)
    # One split parent: two parts in Groceries (must collapse to 1) + one in Dining.
    split = _txn("sp", "a_eur", -300.0, "EUR", category_id="c_groc")
    split.splits = [
        {"category_id": "c_groc", "amount": -100.0},
        {"category_id": "c_groc", "amount": -50.0},
        {"category_id": "c_din", "amount": -150.0},
    ]
    db_session.add_all([_txn("u1", "a_eur", -1000.0, "EUR", category_id="c_groc"), split])
    await db_session.commit()

    rows = await _dataset_for_widget(
        db=db_session, datasource_key="cashflow_by_category",
        from_date=_FROM, to_date=_TO, dimensions=["category"],
        metrics=["expense", "transaction_count"], merged_filters={},
    )
    groceries = _by(rows, "category", "Groceries")
    dining = _by(rows, "category", "Dining")
    # Groceries money: unsplit 1000 + split parts 100 + 50 = 1150.
    assert groceries["expense"] == pytest.approx(base_currency.of(1150.0))
    # Groceries count: unsplit txn (1) + the split parent once (1) = 2 — NOT 3 (was inflated by
    # counting both Groceries parts of the one split transaction).
    assert groceries["transaction_count"] == 2
    # Dining: the split part 150, and the split parent counted once here too.
    assert dining["expense"] == pytest.approx(base_currency.of(150.0))
    assert dining["transaction_count"] == 1
    # Invariant (the reason for distinct-per-group over primary-part): no group shows money with
    # a zero transaction count.
    for row in rows:
        if row["expense"] > 0:
            assert row["transaction_count"] >= 1


async def test_formula_variables_are_fx_aware(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The datasource this sweep missed.

    Every OTHER report datasource was routed through the per-currency fold when this file was
    written; `_formula_variables` kept its own `func.sum(Transaction.amount)` and so stayed on the
    raw path — and it is the one datasource whose output a reader WRITES, so the wrong total then
    propagates through their own expression. A savings rate over mixed currencies came out of a
    denominator that had folded USD in 1:1.
    """
    await _seed_mixed(db_session)
    db_session.add(_txn("inc1", "a_usd", 2000.0, "USD"))  # +2000 USD = 1600 EUR
    await db_session.commit()

    rows = await _dataset_for_widget(
        db=db_session, datasource_key="formula",
        from_date=_FROM, to_date=_TO, dimensions=["line"], metrics=["value"],
        merged_filters={"formula": "expense", "label": "Spend"},
    )

    # expense: 1000 EUR + 1000 USD (800 EUR) + 100 EUR split parent = 1900 (raw would be 2100).
    assert rows[0]["expense"] == pytest.approx(base_currency.of(1900.0))
    # income: 2000 USD = 1600 EUR (raw would be 2000).
    assert rows[0]["income"] == pytest.approx(base_currency.of(1600.0))
    assert rows[0]["net"] == pytest.approx(base_currency.of(-300.0))
    # and the reader's own expression reads the converted variable, not the raw one.
    assert rows[0]["value"] == pytest.approx(base_currency.of(1900.0))


async def test_an_unmeasurable_row_ranks_last_rather_than_landing_wherever_sqlite_left_it(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """A figure nobody could convert is ranked last, not treated as the smallest one.

    HELD BY NOTHING until now — an invariant sweep of the report surface found it: no test in the
    repo named `_orderable`, and the only ranking/limit test uses all-EUR data, where every value
    is finite and the sort key is never exercised on a NaN.

    WHAT IT COSTS WHEN IT GOES. `fx.to_eur` returns NaN for a currency with no loaded rate, and
    NaN compares False against everything — so an unconvertible merchant lands wherever the query
    left it in a "top 25 by volume" table, and is then kept or cut by that accident. #354 names
    exactly this: a comparison that silently fails, and a ranking built on it.

    The direction matters as much as the position: `-inf` puts the row LAST, so it is never read
    as the largest. It is also never dropped — the row stays on the page, which is the invariant
    one over ("the line it could not measure stays on the page").
    """
    await _seed(db_session)
    db_session.add_all(
        [
            Account(id="a_chf", iban="NL00CHF0000000001", name="Alps", balance=0.0,
                    currency="CHF", is_active=True, is_manual=False, is_own_account=True),
            Category(id="c_ski", name="Skiing", monthly_budget=0.0),
        ]
    )
    await db_session.flush()
    db_session.add_all(
        [
            _txn("u1", "a_eur", -1000.0, "EUR", category_id="c_groc"),
            _txn("u2", "a_eur", -10.0, "EUR", category_id="c_din"),
            # No ExchangeRate row for CHF: this amount cannot be valued at all.
            _txn("u3", "a_chf", -500.0, "CHF", category_id="c_ski"),
        ]
    )
    await db_session.commit()

    rows = await _dataset_for_widget(
        db=db_session, datasource_key="top_categories_by_spend",
        from_date=_FROM, to_date=_TO, dimensions=["category"], metrics=["expense"],
        merged_filters={},
    )

    order = [row["category"] for row in rows]
    assert "Skiing" in order, "the unmeasurable row must stay on the page, not be filtered away"
    assert order[-1] == "Skiing", f"the unmeasurable figure did not rank last: {order}"
    # THE INSTRUMENT. Without a measurable row that is SMALLER than the unmeasurable one's raw
    # magnitude, "last" could be the honest position of a small number rather than the refusal.
    assert order[0] == "Groceries", f"the largest measurable figure did not rank first: {order}"
    assert order.index("Dining") < order.index("Skiing"), (
        "a measured 10,00 must outrank a figure nobody could measure — otherwise the sort is "
        "reading the raw CHF magnitude, which is not a euro at all"
    )
