"""A board row exists if and only if the walk has a figure for it (#1257, her rule of 20 September 2026).

Measured on the review ledger after #1256: the row *Test* — an archived category with
`monthly_budget` 1000 — printed `budgeted 1000` from its stored row and `opening 0 · spent 0 ·
available 0` from a fallback month. The board's identity (available = opening + budgeted − spent)
failed on that row, and the dashboard card said "€ 0 / € 1.000". Two filters said different things:
the categories came through four conditions, the rows through two.

Her rule, in her words: "Een categorie krijgt een rij als ze door de wandeling komt of als ze
beschikbaar ≠ 0 heeft. Gearchiveerd en verborgen blijven uitgesloten. Een envelop zonder begroting
die nog geld houdt, is een envelop. Een envelop zonder begroting en zonder geld is deze maand geen
envelop." And: "Een cijfer dat het bord niet heeft berekend, wordt nooit als 0 getekend."

Four cases, each red before the change:
- an ARCHIVED category with a stored row and a budget is not on the board, and its balance is out
  of the envelopes total (it went back to Ready to assign);
- a parent whose budget moved to its child — budget 0, still holding money — keeps its row, with
  budgeted 0 and the identity intact (before: no row, the money unfindable);
- the same parent with nothing left is not a row this month;
- a row the walk does not know is left off the board and logged, never drawn as zeros.
"""

from __future__ import annotations

import logging
from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_envelopes
from app.services.budget_envelopes import month_key_for_date, shift_month_key

pytestmark = pytest.mark.asyncio


def _months() -> tuple[str, str]:
    current = month_key_for_date(today_local())
    return shift_month_key(current, -1), current


def _row(month: str, category_id: str, *, budgeted: float, spent: float, status: str = "closed") -> BudgetEnvelope:
    return BudgetEnvelope(
        id=f"env_{category_id}_{month}",
        month_key=month,
        category_id=category_id,
        opening_balance=0.0,
        budgeted_amount=budgeted,
        spent_amount=spent,
        rollover_in=0.0,
        rollover_out=0.0,
        closing_balance=round(budgeted - spent, 2),
        status=status,
    )


async def _clear_seeded_budgets(db: AsyncSession) -> None:
    # The test database ships budgeted categories; a board holding them measures theirs too.
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(
        Account(
            id="acc_walk", iban="NL91SPNAWALK0001", name="Payment account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    await db.flush()


async def _board(client: AsyncClient, month: str) -> dict:
    response = await client.get("/api/v1/budgets/envelopes", params={"month_key": month})
    assert response.status_code == 200, response.text
    return response.json()


async def test_an_archived_category_with_a_stored_row_is_not_a_board_row(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    previous, current = _months()
    await _clear_seeded_budgets(db_session)
    # The review ledger's shape: archived, still budgeted 1000, a row for last month holding 900.
    db_session.add(Category(id="cat_test_archived", name="Test", monthly_budget=1000.0, is_archived=True))
    db_session.add(Category(id="cat_live", name="Live", monthly_budget=100.0))
    await db_session.flush()
    db_session.add(_row(previous, "cat_test_archived", budgeted=1000.0, spent=100.0))
    db_session.add(_row(current, "cat_test_archived", budgeted=1000.0, spent=0.0, status="open"))
    await db_session.commit()

    board = await _board(client, current)
    ids = [item["category_id"] for item in board["items"]]
    assert "cat_test_archived" not in ids, "an archived category is not a row, whatever its stored row says"
    assert "cat_live" in ids
    for item in board["items"]:
        assert item["available_amount"] == pytest.approx(
            item["opening_balance"] + item["budgeted_amount"] - item["spent_amount"]
        ), "the board's identity holds on every row it shows"
    assert len(board["items"]) == 1


async def test_an_unbudgeted_parent_that_still_holds_money_keeps_its_row(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    previous, current = _months()
    await _clear_seeded_budgets(db_session)
    # The budget moved from the parent to the child: parent 0, child 200. The parent held 120
    # from last month and spent nothing since.
    db_session.add(Category(id="cat_parent", name="Home", monthly_budget=0.0))
    db_session.add(Category(id="cat_child", name="Garden", monthly_budget=200.0, parent_id="cat_parent"))
    await db_session.flush()
    db_session.add(_row(previous, "cat_parent", budgeted=300.0, spent=180.0))
    # The walk folds spend from the bookings, never from the stored column: the 180 is a booking.
    prev_day = date(int(previous[:4]), int(previous[5:7]), 12)
    db_session.add(
        Transaction(
            id="txn_parent_prev", account_id="acc_walk", booking_date=prev_day, value_date=prev_day,
            amount=-180.0, currency="EUR", category_id="cat_parent",
            counterparty_name="Bouwmarkt", is_internal_transfer=False,
        )
    )
    await db_session.commit()

    board = await _board(client, current)
    rows = {item["category_id"]: item for item in board["items"]}
    assert "cat_parent" in rows, "an envelope without a budget that still holds money is an envelope"
    parent = rows["cat_parent"]
    assert parent["budgeted_amount"] == pytest.approx(0.0)
    assert parent["opening_balance"] == pytest.approx(120.0)
    assert parent["available_amount"] == pytest.approx(120.0)
    assert parent["available_amount"] == pytest.approx(
        parent["opening_balance"] + parent["budgeted_amount"] - parent["spent_amount"]
    )
    assert "cat_child" in rows
    # The child's own budget stands beside it — no double count of the branch.
    assert rows["cat_child"]["budgeted_amount"] == pytest.approx(200.0)


async def test_an_unbudgeted_category_with_nothing_left_is_not_a_row_this_month(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    previous, current = _months()
    await _clear_seeded_budgets(db_session)
    db_session.add(Category(id="cat_spent_out", name="Old plan", monthly_budget=0.0))
    db_session.add(Category(id="cat_live", name="Live", monthly_budget=100.0))
    await db_session.flush()
    # Last month it held 50; this month a booking of 50 empties it. On the 1st, because a booking
    # spends from its own day (#1578) and the 3rd has not come on the first two days of a month.
    db_session.add(_row(previous, "cat_spent_out", budgeted=50.0, spent=0.0))
    day = date(int(current[:4]), int(current[5:7]), 1)
    db_session.add(
        Transaction(
            id="txn_spent_out", account_id="acc_walk", booking_date=day, value_date=day,
            amount=-50.0, currency="EUR", category_id="cat_spent_out",
            counterparty_name="Winkel", is_internal_transfer=False,
        )
    )
    await db_session.commit()

    board = await _board(client, current)
    ids = [item["category_id"] for item in board["items"]]
    assert "cat_spent_out" not in ids, "an envelope without a budget and without money is no envelope this month"
    assert ids == ["cat_live"]


async def test_a_row_the_walk_does_not_know_is_withheld_and_logged_never_drawn_as_zero(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _, current = _months()
    await _clear_seeded_budgets(db_session)
    db_session.add(Category(id="cat_live", name="Live", monthly_budget=100.0))
    db_session.add(Category(id="cat_ghost", name="Ghost", monthly_budget=100.0))
    await db_session.commit()

    # THE SEAM. The service filters its rows on the walk's keys, so the only way a row without a
    # figure can reach the endpoint is a service that hands over a row it has no walk for — which
    # is what this stand-in does: the real rows, the real walk minus one category.
    real = budget_envelopes.month_rows_and_walk

    async def forgetful(db, month_key):
        rows, walked = await real(db, month_key)
        walked = {category_id: month for category_id, month in walked.items() if category_id != "cat_ghost"}
        return rows, walked

    monkeypatch.setattr(budget_envelopes, "month_rows_and_walk", forgetful)
    with caplog.at_level(logging.ERROR):
        board = await _board(client, current)
    ids = [item["category_id"] for item in board["items"]]
    assert "cat_ghost" not in ids, "a figure the board did not compute is never drawn as 0"
    assert ids == ["cat_live"]
    assert any("cat_ghost" in record.getMessage() and "no walk" in record.getMessage() for record in caplog.records), (
        "the miss is audible in the log, not silent"
    )
