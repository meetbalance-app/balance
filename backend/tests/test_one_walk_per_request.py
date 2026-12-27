"""The dashboard reads a period from ONE envelope walk (#1532).

`dashboard/categories` asked for the board once for every month of its period and once more for
the first month's carry-in, and each walk sent two to three statements for every month of history:
measured on a copy of the owner's ledger, 174 statements for one month and 856 for twelve. One walk
reads every month of the period now. These hold both halves of the acceptance: the statements do
not grow with the months, and every amount is the one the month-by-month reading gave, compared
with a tolerance as money is (ADR-0003).
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import budget_rollover
from tests.conftest import USD_QUOTE, USD_RATE, test_engine

pytestmark = pytest.mark.asyncio

GROCERIES, DINING, TRANSPORT, TRAVEL = "cat_groceries", "cat_dining", "cat_transport", "cat_travel"
LEFT_OUT = "cat_left_out_1532"


async def _board(db: AsyncSession, budgets: dict[str, float]) -> None:
    """An account, and a board holding exactly these budgets: the test database ships nine
    budgeted categories, and a walk over them would measure envelopes nobody here put there."""
    db.add(Account(id="acc_1532", iban="NL91WALK0000015321", name="Payment", balance=0.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = budgets.get(category.id, 0.0)
    await db.flush()


def _envelope(month: str, category_id: str, budgeted: float) -> BudgetEnvelope:
    return BudgetEnvelope(id=f"env_1532_{month}_{category_id}", month_key=month,
                          category_id=category_id, budgeted_amount=budgeted, status="open")


def _spend(tid: str, day: date, amount: float, category_id: str, currency: str = "EUR") -> Transaction:
    return Transaction(id=f"txn_1532_{tid}", account_id="acc_1532", booking_date=day, value_date=day,
                       amount=-amount, currency=currency, category_id=category_id)


async def test_the_breakdown_asks_as_much_for_twelve_months_as_for_one(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _board(db_session, {GROCERIES: 300.0})
    for index in range(12):
        db_session.add(_envelope(f"2025-{index + 1:02d}", GROCERIES, 300.0))
        db_session.add(_spend(f"m{index}", date(2025, index + 1, 10), 100.0 + index, GROCERIES))
    await db_session.commit()

    async def breakdown(from_date: str) -> tuple[int, dict]:
        # A session that starts empty, so neither span inherits the rows the other one loaded.
        db_session.expunge_all()
        selects = {"n": 0}

        def _on_exec(conn, cursor, statement, params, context, executemany):  # noqa: ANN001 — SQLAlchemy's event signature, untyped by the library
            if statement.lstrip().upper().startswith("SELECT"):
                selects["n"] += 1

        event.listen(test_engine.sync_engine, "before_cursor_execute", _on_exec)
        try:
            response = await client.get(
                "/api/v1/dashboard/categories",
                params={"from_date": from_date, "to_date": "2025-12-31"},
            )
        finally:
            event.remove(test_engine.sync_engine, "before_cursor_execute", _on_exec)
        assert response.status_code == 200, response.text
        item = next(i for i in response.json()["items"] if i["category_id"] == GROCERIES)
        return selects["n"], item

    await breakdown("2025-12-01")  # whatever a first call pays once, it pays here
    one_month, december = await breakdown("2025-12-01")
    twelve_months, year = await breakdown("2025-01-01")

    assert one_month == twelve_months, f"{one_month} SELECTs for one month, {twelve_months} for twelve"
    # The amounts the month-by-month reading gave. December: 111 spent against its own 300 and the
    # 2,145 that January to November left over. The year: 1,266 spent against twelve times 300,
    # with nothing carried in, since January is the envelope's first month.
    assert (december["board_spent"], december["board_budget"]) == (
        pytest.approx(111.0),
        pytest.approx(2445.0),
    )
    assert (year["board_spent"], year["board_budget"]) == (pytest.approx(1266.0), pytest.approx(3600.0))


async def test_every_month_of_one_walk_is_the_month_read_on_its_own(db_session: AsyncSession) -> None:
    """Every shape a month can take, each read from the one walk and against the month read alone.
    Groceries runs from before the period, goes red in January and gets a refund, a split part and
    dollars; dining's first envelope row is in the period's third month; transport has no row at
    all, so it assigns nothing in any month; travel carries no budget and holds what December gave it
    until February spends it, so it is an envelope in January only. Every month of the period is a
    recorded past month, and there a month without its row assigns 0, never the standing plan
    (#2260, the owner's decision of 9 November 2026)."""
    await _board(db_session, {GROCERIES: 300.0, DINING: 200.0, TRANSPORT: 100.0})
    db_session.add(Category(id=LEFT_OUT, name="Left out 1532", is_excluded_from_cashflow=True))
    for month in ("2025-11", "2025-12", "2026-01", "2026-02", "2026-03", "2026-04"):
        db_session.add(_envelope(month, GROCERIES, 300.0))
    for month in ("2026-03", "2026-04"):
        db_session.add(_envelope(month, DINING, 250.0))
    db_session.add(_envelope("2025-12", TRAVEL, 50.0))
    split = _spend("split", date(2026, 2, 14), 100.0, DINING)
    split.splits = [
        {"category_id": GROCERIES, "amount": -60.0},
        {"category_id": LEFT_OUT, "amount": -40.0},
    ]
    db_session.add_all([
        _spend("g1", date(2025, 11, 4), 120.0, GROCERIES),
        _spend("g2", date(2026, 1, 9), 900.0, GROCERIES),
        _spend("g3", date(2026, 2, 7), -12.5, GROCERIES),
        _spend("g4", date(2026, 3, 9), 25.0, GROCERIES, currency="USD"),
        split,
        ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"),
        _spend("d1", date(2026, 1, 20), 30.0, DINING),
        _spend("d2", date(2026, 3, 20), 90.0, DINING),
        _spend("t1", date(2026, 2, 3), 80.0, TRANSPORT),
        _spend("v1", date(2026, 2, 11), 50.0, TRAVEL),
    ])
    await db_session.commit()
    months = ["2026-01", "2026-02", "2026-03", "2026-04"]

    walked = await budget_rollover.boards_with_standing_budgets(db_session, month_keys=months)

    assert list(walked) == months
    for month in months:
        alone = await budget_rollover.board_with_standing_budgets(db_session, month_key=month)
        assert list(walked[month]) == list(alone), month
        for category_id, row in alone.items():
            got = walked[month][category_id]
            assert (got.month_key, got.category_id) == (row.month_key, row.category_id)
            assert (
                got.opening_balance, got.budgeted_amount, got.spent_amount, got.available
            ) == (row.opening_balance, row.budgeted_amount, row.spent_amount, row.available), (
                month, category_id
            )
    # The figures themselves. Groceries: 480 carried into January, 900 spent, red at -120 and
    # nothing carried out of it; February's split part of 60 less the 12.50 back; March's $25 at
    # 1.25 to the euro. Dining: nothing assigned in January and February, so January's 30 is red
    # and not carried; from March the rows. Transport: nothing assigned, February's 80 red.
    groceries = [walked[month][GROCERIES] for month in months]
    assert [float(g.opening_balance.amount) for g in groceries] == [480.0, 0.0, 252.5, 532.5]
    assert [float(g.available.amount) for g in groceries] == [-120.0, 252.5, 532.5, 832.5]
    assert [float(walked[m][DINING].available.amount) for m in months] == [-30.0, 0.0, 160.0, 410.0]
    assert [float(walked[m][TRANSPORT].available.amount) for m in months] == [0.0, -80.0, 0.0, 0.0]
    assert [TRAVEL in walked[m] for m in months] == [True, False, False, False]
