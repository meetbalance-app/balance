"""The dashboard's category breakdown reads the carry-in of a month without a stored row (#2186,
item 1.9, the owner's choice (a) of 9 October 2026).

It budgeted a month that had an envelope row at its assignment plus the walk's carry-in (#1020),
and a month without one at the typed plan with NO carry-in, so the figure jumped the day a row was
written -- by the close's carry, or by a board read -- while the board, the alert and the row's own
`board_budget` held still. Now the carry-in is the walk's for every category it figures, and the
breakdown's `budget` is the board's capacity whether or not the row exists yet. A carry-in the walk
withholds still withholds the effective budget
(`test_welzijn_and_reports_read_the_board.py::test_a_ceiling_the_board_withheld_withholds_the_percentage`).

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

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

CATEGORY = "cat_2186_norow"
TODAY = "2026-09-15 12:00:00"


async def _seed(db: AsyncSession, *, rows: tuple[str, ...]) -> None:
    """A plan of 300; July has a row and spent 100, so 200 carries into August. ``rows`` names the
    later months that hold a stored row; every other month has none, and in a recorded past month
    that assigns 0 (#2260)."""
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(
        Account(
            id="acc_2186_norow", iban="NL91NORW0000021861", name="Payment", balance=1000.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add(Category(id=CATEGORY, name="Groceries 2186", monthly_budget=300.0))
    await db.flush()
    for month in ("2026-07", *rows):
        db.add(
            BudgetEnvelope(
                id=f"env_2186_norow_{month}", month_key=month, category_id=CATEGORY,
                budgeted_amount=300.0,
            )
        )
    for txn_id, day, amount in (
        ("t2186_norow_jul", date(2026, 7, 10), -100.0),
        ("t2186_norow_aug", date(2026, 8, 10), -50.0),
        ("t2186_norow_sep", date(2026, 9, 10), -40.0),
    ):
        db.add(
            Transaction(
                id=txn_id, account_id="acc_2186_norow", booking_date=day, value_date=day,
                amount=amount, currency="EUR", category_id=CATEGORY, counterparty_name="Shop",
                is_internal_transfer=False,
            )
        )
    await db.commit()


async def _row(client: AsyncClient, first: str, last: str) -> dict[str, Any]:
    response = await client.get(
        "/api/v1/dashboard/categories", params={"from_date": first, "to_date": last}
    )
    assert response.status_code == 200, response.text
    rows = [item for item in response.json()["items"] if item["category_id"] == CATEGORY]
    assert len(rows) == 1, rows
    return rows[0]


async def test_a_month_without_a_row_is_budgeted_with_its_carry_in(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """August has no row: the board gives it July's 200 carried in. The breakdown gave it the plan
    alone, 300, and no effective budget. August is a recorded past month, so it assigns 0 rather
    than the standing 300 (#2260, the owner's decision of 9 November 2026): 200 in all, and the 50
    spent is 25% of it."""
    with time_machine.travel(TODAY, tick=False):
        await _seed(db_session, rows=())
        row = await _row(client, "2026-08-01", "2026-08-31")

    assert row["board_budget"] == pytest.approx(200.0)
    assert row["budget"] == pytest.approx(200.0)
    assert row["effective_budget"] == pytest.approx(200.0)
    assert row["budget_used_pct"] == pytest.approx(25.0)


async def test_a_row_written_later_moves_no_budget(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The same August, once a row is stored for it with the plan's assignment: the same figures,
    as the close's carry or a board read would write it."""
    with time_machine.travel(TODAY, tick=False):
        await _seed(db_session, rows=("2026-08",))
        row = await _row(client, "2026-08-01", "2026-08-31")

    assert (row["budget"], row["effective_budget"], row["board_budget"]) == pytest.approx(
        (500.0, 500.0, 500.0)
    )


async def test_a_period_whose_first_month_has_no_row_carries_in_like_the_board(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """August and September, a row in September only: the board's capacity is August's carry-in
    plus both months' assignments. The breakdown took the carry-in from the first month's row
    alone, so with none it missed the 200. August, a recorded past month without its row, assigns 0
    (#2260, the owner's decision of 9 November 2026): 200 + 0 + 300 = 500."""
    with time_machine.travel(TODAY, tick=False):
        await _seed(db_session, rows=("2026-09",))
        row = await _row(client, "2026-08-01", "2026-09-30")

    assert row["board_budget"] == pytest.approx(500.0)
    assert row["budget"] == pytest.approx(500.0)
    assert row["effective_budget"] == pytest.approx(500.0)
