"""The report builder's envelope is the board's envelope (#1578).

`budget_vs_actual_envelope` read three things off the booking's own category where the board reads
the envelope. It kept a subcategory of a budgeted category on a row of its own without a budget, it
gave a split's whole amount to the category the payment was filed under, and it read a month without
an envelope row as the standing budget with nothing carried in. The board folds the branch (#1255),
counts a split per part, leaving out only a part under a category excluded from totals (#1342), and
carries the running balance into a month whether or not it has a row.

The fixture: Food carries a budget of 300 and has a subcategory, Shop. May had a row of 300 and 250
spent in Shop, so 50 carries into June, which has no row. In June 20 is booked on Food and 40 on
Shop; a payment of 100 filed under Other sends 60 of itself to Shop, and one of 50 filed under Moved,
a category excluded from totals, sends 30 of itself to Shop. The board reads 50 + 300 against 150
spent. Before, the report gave Food 300 against 20, Shop a row of 40 without a budget, Other all
100, and nothing of the payment filed under Moved.
"""
from __future__ import annotations

from datetime import date

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_rollover
from app.services.report_planner import _dataset_for_widget

pytestmark = pytest.mark.asyncio

_FOOD, _SHOP, _OTHER, _MOVED = "cat_1578_food", "cat_1578_shop", "cat_1578_other", "cat_1578_moved"


def _paid(tid: str, day: date, amount: float, category_id: str) -> Transaction:
    return Transaction(
        id=tid, account_id="acc_1578_env", booking_date=day, value_date=day, amount=amount,
        currency="EUR", category_id=category_id, counterparty_name="Shop",
        is_internal_transfer=False,
    )


async def _seed(db: AsyncSession) -> None:
    # The test database ships budgeted categories; the board would hold theirs too.
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add_all([
        Account(id="acc_1578_env", iban="NL00ENVE0000015785", name="Current", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True),
        Category(id=_FOOD, name="Food 1578", monthly_budget=300.0),
        Category(id=_OTHER, name="Other 1578", monthly_budget=0.0),
        Category(id=_MOVED, name="Moved 1578", monthly_budget=0.0, is_excluded_from_cashflow=True),
    ])
    await db.flush()
    db.add(Category(id=_SHOP, name="Shop 1578", monthly_budget=0.0, parent_id=_FOOD))
    await db.flush()
    split = _paid("t_1578_split", date(2026, 6, 12), -100.0, _OTHER)
    split.splits = [
        {"category_id": _SHOP, "amount": -60.0},
        {"category_id": _OTHER, "amount": -40.0},
    ]
    moved = _paid("t_1578_moved", date(2026, 6, 15), -50.0, _MOVED)
    moved.splits = [
        {"category_id": _SHOP, "amount": -30.0},
        {"category_id": _MOVED, "amount": -20.0},
    ]
    db.add_all([
        BudgetEnvelope(
            id="env_1578_may", month_key="2026-05", category_id=_FOOD, opening_balance=0.0,
            budgeted_amount=300.0, spent_amount=0.0, closing_balance=300.0, rollover_in=0.0,
            rollover_out=0.0, status="closed",
        ),
        _paid("t_1578_may", date(2026, 5, 8), -250.0, _SHOP),
        _paid("t_1578_food", date(2026, 6, 5), -20.0, _FOOD),
        _paid("t_1578_shop", date(2026, 6, 9), -40.0, _SHOP),
        split,
        moved,
    ])
    await db.commit()


# June is the month we are in, so its standing 300 is drawn without a row: a recorded past month
# without its envelope row assigns 0 (#2260).
@time_machine.travel("2026-06-30 12:00:00", tick=False)
async def test_the_report_envelope_is_the_board_envelope(db_session: AsyncSession) -> None:
    await _seed(db_session)

    rows = await _dataset_for_widget(
        db=db_session, datasource_key="budget_vs_actual_envelope",
        from_date=date(2026, 6, 1), to_date=date(2026, 6, 30), dimensions=["category"],
        metrics=["budget", "actual", "variance", "transaction_count"], merged_filters={},
    )
    boards = await budget_rollover.board_with_standing_budgets(db_session, month_key="2026-06")
    board = boards[_FOOD]
    by_id = {row["category_id"]: row for row in rows}

    opening, budgeted, spent = (
        float(figure.amount) for figure in (board.opening_balance, board.budgeted_amount, board.spent_amount)
    )
    assert (opening, budgeted, spent) == (50.0, 300.0, 150.0)
    food = by_id[_FOOD]
    assert food["budget"] == pytest.approx(opening + budgeted), (
        "a month without a row carries in what the month before left, never the standing 300 alone"
    )
    assert food["actual"] == pytest.approx(spent), (
        "the branch, and every split's part in it, the one filed under Moved included"
    )
    assert food["variance"] == pytest.approx(200.0)
    assert food["transaction_count"] == 4
    assert _SHOP not in by_id, "a subcategory of a budgeted category is in that envelope"
    assert by_id[_OTHER]["actual"] == pytest.approx(40.0), "only the part that stayed there"
    assert by_id[_OTHER]["budget"] is None
    assert _MOVED not in by_id, "a part under a category excluded from totals counts nowhere"


async def test_the_rows_under_an_envelope_are_its_branch(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)
    await _seed(db_session)

    response = await client.post(
        "/api/v1/reports/drilldown",
        json={
            "datasource_key": "budget_vs_actual_envelope",
            "widget_id": "w1",
            "dimensions": ["category"],
            "from_date": "2026-06-01",
            "to_date": "2026-06-30",
            "runtime_filters": {},
            "datasource_filters": {},
            "selected_row": {"category": "Food 1578", "category_id": _FOOD},
            "limit": 50,
        },
    )

    assert response.status_code == 200, response.text
    # The subcategory's booking is under the envelope; a split stays under the category it is
    # filed under, as in every block's list.
    assert {row["id"] for row in response.json()["rows"]} == {"t_1578_food", "t_1578_shop"}
