"""The month close moves no figure the board reads (#2186, item 1.9): the B2 premise, pinned.

B2 (`budget_rollover`'s module docstring): the running balance the board reads takes the assigned
amount from the rows and the spend from the transactions, and NONE of what the close writes --
`status`, `opening_balance`, `rollover_in`, `rollover_out`, `closing_balance`. That premise is what
lets the close reach every row of its month in place, and lets a late close run at all: closing
changes the close's own columns and nothing the walk reads.

So for every kind of row the close used to leave open (`month_close_kinds`, A to E), these are
identical before and after the close, for the month and the month after it, with spend in both on
the parent the close carries: the walk itself, the board (`GET /budgets/envelopes`: its rows, its
totals and Ready to assign, which the dashboard's Budgets card prints), the walk with standing
budgets (`boards_with_standing_budgets`), and the dashboard's category breakdown
(`GET /dashboard/categories`) -- all of it. The dollar's quote on the
close day differs from its quote on the booking day, so a close that converted a figure the board
reads would show.

THE NEXT MONTH'S DASHBOARD BUDGET TOO (item 1.9, the owner's choice (a) of 9 October 2026). The
breakdown budgeted a month without a stored row at the typed plan with no carry-in, and a month with
one at its assignment plus the walk's carry-in (#1020); the parent's carry writes the next month's
row (#1655), so the next month's `budget`, `effective_budget` and `budget_used_pct` of the carried
parent jumped onto the row's `board_budget` at the close, on c3d8bfa62 too. The breakdown now reads
the walk's carry-in for a month without a row as well, so they sit on `board_budget` before the
close and hold still over it.

If the walk starts reading any of the close's columns, this fails -- and the close of #2186 must
then be weighed again (B3, or #1852 moving the columns).

Every figure is made up.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.budget_envelope import BudgetEnvelope
from app.models.exchange_rate import ExchangeRate, ExchangeRateHistory
from app.models.transaction import Transaction
from app.services import budget_envelopes, budget_rollover
from tests import month_close_kinds as kinds

pytestmark = pytest.mark.asyncio

#: Every money figure of a board row; the row's status is the close's own and left out.
_ROW_FIGURES = (
    "opening_balance",
    "budgeted_amount",
    "spent_amount",
    "available_amount",
    "refunded_amount",
    "own_spent_gross",
    "target_needed",
    "suggested_allocation",
    "expected_end_of_month",
)
#: The board's totals, Ready to assign among them; `closed_on` and the counts are the close's own.
_BOARD_TOTALS = (
    "ready_to_assign",
    "accounts_total",
    "total_budgeted",
    "total_spent",
    "total_available",
    "total_overspent",
    "total_to_target",
    "month_cost",
    "outside_spent",
    "outside_category_ids",
    "hidden",
)


#: The dashboard's periods of the month and the month after, as its category breakdown takes them.
_PERIODS = {kinds.MONTH: ("2026-09-01", "2026-09-30"), kinds.NEXT: ("2026-10-01", "2026-10-31")}


async def _what_the_reader_sees(client: AsyncClient, db: AsyncSession) -> dict[str, Any]:
    seen: dict[str, Any] = {}
    for month, (first, last) in _PERIODS.items():
        response = await client.get(
            "/api/v1/dashboard/categories", params={"from_date": first, "to_date": last}
        )
        assert response.status_code == 200, response.text
        seen[f"dashboard {month}"] = response.json()
    for month in (kinds.MONTH, kinds.NEXT):
        response = await client.get("/api/v1/budgets/envelopes", params={"month_key": month})
        assert response.status_code == 200, response.text
        board = response.json()
        seen[f"board {month}"] = {
            "rows": {
                item["category_id"]: {name: item[name] for name in _ROW_FIGURES}
                for item in board["items"]
            },
            **{name: board[name] for name in _BOARD_TOTALS},
        }
    months = [kinds.MONTH, kinds.NEXT]
    for name, boards in (
        ("walk", await budget_rollover.derived_boards(db, month_keys=months)),
        ("standing", await budget_rollover.boards_with_standing_budgets(db, month_keys=months)),
    ):
        # The figures; `from_plan` says where an assignment came from, and the next month's row
        # the parent's carry writes turns it from the plan into that row with the same amount.
        seen[name] = {
            month: {
                category_id: (row.opening_balance, row.budgeted_amount, row.spent_amount, row.available)
                for category_id, row in board.items()
            }
            for month, board in boards.items()
        }
    return seen


def _the_parents_next_month_row(seen: dict[str, Any]) -> dict[str, Any]:
    """The carried parent's row of the dashboard's breakdown for the month after."""
    rows = [
        item for item in seen[f"dashboard {kinds.NEXT}"]["items"] if item["category_id"] == kinds.PARENT
    ]
    assert len(rows) == 1, rows
    return rows[0]


async def _seen_around_the_close(
    kind: str, client: AsyncClient, db: AsyncSession
) -> tuple[dict[str, Any], dict[str, Any]]:
    """What the reader sees before and after `MONTH`'s close, on a ledger with ``kind``'s row and a
    spend in the month after on the parent the close carries; the close's own outcome checked."""
    left_out = await kinds.a_ledger_with(kind, db, client)
    db.add(
        Transaction(
            id="txn_2186_parent_next", account_id=kinds.ACCOUNT, booking_date=date(2026, 10, 3),
            value_date=date(2026, 10, 3), amount=-40.0, currency="EUR",
            category_id=kinds.PARENT, counterparty_name="Shop", is_internal_transfer=False,
        )
    )
    await db.commit()
    booked = await db.get(ExchangeRateHistory, ("USD", date(2026, 9, 12)))
    today = await db.get(ExchangeRate, "USD")
    assert booked is not None and today is not None and booked.quote != today.quote

    before = await _what_the_reader_sees(client, db)
    result = await budget_envelopes.close_month(db, month_key=kinds.MONTH, carry_deficit=True)
    await db.commit()
    after = await _what_the_reader_sees(client, db)

    assert result.closed_count == 1 + len(left_out)
    assert result.rolled_over_total.amount > 0, "the parent carried, so a carry was written"
    statuses = await db.execute(
        select(BudgetEnvelope.status).where(BudgetEnvelope.month_key == kinds.MONTH)
    )
    assert set(statuses.scalars().all()) == {"closed"}
    return before, after


@pytest.mark.parametrize("kind", kinds.KINDS)
async def test_the_close_moves_no_figure_a_reader_sees(
    kind: str, client: AsyncClient, db_session: AsyncSession
) -> None:
    """Closing `MONTH` -- the board's rows with their carry, every other row in place -- leaves
    every figure of `MONTH` and of the month after where it was, the next month's dashboard budget
    of the parent the close carries among them."""
    with time_machine.travel(kinds.TODAY, tick=False):
        before, after = await _seen_around_the_close(kind, client, db_session)

    assert before["board 2026-09"]["ready_to_assign"] is not None
    # Before the close the month after has no row for the parent; its dashboard budget is the
    # walk's carry-in plus the plan, the row's `board_budget`, as it is once the carry wrote one.
    for row in (_the_parents_next_month_row(before), _the_parents_next_month_row(after)):
        assert row["board_budget"] > 300.0, "the walk carries the month into the next"
        assert row["budget"] == row["effective_budget"] == row["board_budget"]
    assert after == before
