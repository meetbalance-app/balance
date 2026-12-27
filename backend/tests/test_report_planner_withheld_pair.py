"""Rule 14 — a withheld amount takes both sides with it.

A merchant or category whose currency has no rate cannot be placed on either side of a
statement: `> 0` and `< 0` are both False for not-a-number, so without a deliberate branch the
`income`/`expense` pair printed a confident 0.00 beside a blank `amount` — one line contradicting
itself — or the category vanished from the P&L while `Net result` still went blank. The pair
goes blank together, and the measured lines on the same page keep their figures.
"""
from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import jsonsafe
from app.models.account import Account
from app.models.category import Category
from app.services.report_planner import _dataset_for_widget, _gross_by_category
from app.services.report_scope import require_scope, scope_for_datasource
from tests.test_report_planner_fx import _FROM, _TO, _by, _seed, _txn

pytestmark = pytest.mark.asyncio


def _chf_account() -> Account:
    """An account in a currency for which NO ExchangeRate row is seeded: nothing in it can be valued."""
    return Account(id="a_chf", iban="NL00CHF0000000001", name="Alps", balance=0.0,
                   currency="CHF", is_active=True, is_manual=False, is_own_account=True)


async def test_a_merchant_with_no_rate_blanks_income_and_expense_together(
    db_session: AsyncSession,
) -> None:
    """Merchant half. `_dataset_top_merchants` keeps `amount` and `net` as not-a-number for a
    rate-less row; the `income`/`expense` pair must go blank on that same row, not print 0.00."""
    await _seed(db_session)
    db_session.add(_chf_account())
    await db_session.flush()
    alps = _txn("m1", "a_chf", -500.0, "CHF", category_id="c_din")
    alps.counterparty_name = "Bergbahn"
    db_session.add_all([_txn("m0", "a_eur", -80.0, "EUR", category_id="c_groc"), alps])
    await db_session.commit()

    rows = await _dataset_for_widget(
        db=db_session, datasource_key="top_merchants",
        from_date=_FROM, to_date=_TO, dimensions=["merchant"],
        metrics=["amount", "income", "expense", "net"], merged_filters={},
    )
    # What the wire carries: the one transform `FiniteJSONResponse` applies to every body.
    wire = jsonsafe.finite(rows)

    berg = _by(wire, "merchant", "Bergbahn")
    assert berg["amount"] is None and berg["net"] is None, berg
    assert berg["income"] is None, f"income printed a figure on a row whose amount is blank: {berg}"
    assert berg["expense"] is None, f"expense printed a figure on a row whose amount is blank: {berg}"
    # THE INSTRUMENT: the rated merchant on the same page still prints — the page is not blank.
    shop = _by(wire, "merchant", "Shop")
    assert shop["amount"] == pytest.approx(80.0)
    assert shop["expense"] == pytest.approx(80.0)
    assert shop["income"] == pytest.approx(0.0)


async def test_a_split_part_with_no_rate_blanks_its_category_on_both_pnl_sides(
    db_session: AsyncSession,
) -> None:
    """Category half. A CHF split parent lands parts in Groceries and Dining; neither may print
    on the income or expense side (Groceries must not show its EUR-only 1000.00 as if the CHF
    part did not exist), both are listed blank under the result, and `Net result` is blank."""
    await _seed(db_session)
    db_session.add_all([_chf_account(), Category(id="c_rent", name="Rent", monthly_budget=0.0)])
    await db_session.flush()
    split = _txn("s_chf", "a_chf", -500.0, "CHF", category_id="c_groc")
    split.splits = [
        {"category_id": "c_groc", "amount": -200.0},
        {"category_id": "c_din", "amount": -300.0},
    ]
    db_session.add_all(
        [
            _txn("g1", "a_eur", -1000.0, "EUR", category_id="c_groc"),
            _txn("r1", "a_eur", -400.0, "EUR", category_id="c_rent"),
            split,
        ]
    )
    await db_session.commit()

    rows = await _dataset_for_widget(
        db=db_session, datasource_key="profit_loss",
        from_date=_FROM, to_date=_TO, dimensions=["line"], metrics=["amount"],
        merged_filters={"compare_to": "none"},
    )
    lines = {(r["group"], r["kind"], r["label"]): r["amount"] for r in rows}

    for label in ("Groceries", "Dining"):
        assert ("expense", "line", label) not in lines, (
            f"{label} printed a confident expense as if the CHF part did not exist: {lines}"
        )
        assert ("income", "line", label) not in lines, lines
        assert ("result", "line", label) in lines, (
            f"{label} left the page instead of going blank on it: {lines}"
        )
        assert lines[("result", "line", label)] is None
    assert lines[("result", "total", "Net result")] is None
    # THE INSTRUMENT: a category the CHF never touched keeps its figure on the same page.
    assert lines[("expense", "line", "Rent")] == pytest.approx(400.0)

    # The pair the category walk hands the statements and the flow: the francs withhold the side
    # they are on, and the side they are not on is a known zero (#2008). Before, that zero was a
    # zero in francs, which withheld it too, and the money flow, which keeps in and out apart
    # since #1686, read Groceries as income it could not measure.
    scoped = require_scope(
        await scope_for_datasource(db_session, "profit_loss", include_internal_transfers=False),
        "profit_loss",
    )
    gross = await _gross_by_category(db_session, _FROM, _TO, scoped=scoped)
    for label in ("Groceries", "Dining"):
        inc, exp = gross[label]
        assert exp is None, f"{label} printed an expense as if the CHF part did not exist"
        assert inc is not None and inc.amount == 0, f"{label} took no income: {gross[label]}"
