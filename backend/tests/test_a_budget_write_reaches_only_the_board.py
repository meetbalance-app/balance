"""Allocate, adjust and move reach only the envelopes the month's board shows (#2187, point 1).

The three routes refused an income category and nothing else, and `apply_manual_change` wrote an
open row for whatever category it was handed: an archived one, one put aside, a subcategory under a
budgeted parent. The board does not draw such a row, so the money assigned to it left Ready to
assign for an envelope nobody can see. And a change in a month that was already closed wrote a NEW
open row there, which opened the month again: every later close then refused behind it.

Now each route answers 422 with the reason in words, writes nothing, and keeps a closed month
closed. A change to a row a closed month already has still goes through (the designer's ruling of
9 September 2026: a past month may be corrected and the correction works through).
"""

from __future__ import annotations

from datetime import date

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.budget_envelopes import PLANS_RECORDED_KEY

pytestmark = pytest.mark.asyncio

_CLOSED = "2026-08"
_MONTH = "2026-09"
_TODAY = "2026-09-15 12:00:00"

_FOOD = "cat_2187_food"
_HOUSE = "cat_2187_house"
_PARENT = "cat_2187_shopping"
_CHILD = "cat_2187_shoes"
_ARCHIVED = "cat_2187_old_hobby"
_HIDDEN = "cat_2187_wedding"
_EMPTY = "cat_2187_unbudgeted"
_LATE = "cat_2187_budgeted_since"


def _row(month: str, category_id: str, budgeted: float, status: str) -> BudgetEnvelope:
    return BudgetEnvelope(
        id=f"env_2187_{category_id}_{month}", month_key=month, category_id=category_id,
        opening_balance=0.0, budgeted_amount=budgeted, spent_amount=0.0, rollover_in=0.0,
        rollover_out=0.0, closing_balance=budgeted, status=status,
    )


async def _ledger(db: AsyncSession) -> None:
    """Two envelopes on the board (food, house) and a budgeted group (shopping) with a child; an
    archived, a put-aside and an unbudgeted category beside them; August closed with a row for
    food alone, and a category budgeted only since September (no row in August)."""
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(
        Account(
            id="acc_2187", iban="NL91SPN2187000001", name="Payment account", balance=2000.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add_all(
        [
            Category(id=_FOOD, name="Food", monthly_budget=300.0, sort_order=1),
            Category(id=_HOUSE, name="House", monthly_budget=100.0, sort_order=2),
            Category(id=_PARENT, name="Shopping", monthly_budget=200.0, sort_order=3),
            Category(id=_CHILD, name="Shoes", monthly_budget=0.0, parent_id=_PARENT, sort_order=4),
            Category(id=_ARCHIVED, name="Old hobby", monthly_budget=50.0, is_archived=True),
            Category(id=_HIDDEN, name="Wedding", monthly_budget=0.0, is_hidden_from_budgets=True),
            Category(id=_EMPTY, name="Odd jobs", monthly_budget=0.0),
            Category(id=_LATE, name="Garden", monthly_budget=40.0, sort_order=5),
        ]
    )
    await db.flush()
    db.add(_row(_CLOSED, _FOOD, 300.0, "closed"))
    db.add(_row(_CLOSED, _HOUSE, 100.0, "closed"))
    db.add(_row(_CLOSED, _PARENT, 200.0, "closed"))
    db.add(
        Transaction(
            id="txn_2187_food", account_id="acc_2187", booking_date=date(2026, 9, 3),
            value_date=date(2026, 9, 3), amount=-40.0, currency="EUR", category_id=_FOOD,
            counterparty_name="Grocer", is_internal_transfer=False,
        )
    )
    await db.commit()


async def _rows(db: AsyncSession, category_id: str) -> list[tuple[str, str]]:
    result = await db.execute(
        select(BudgetEnvelope.month_key, BudgetEnvelope.status)
        .where(BudgetEnvelope.category_id == category_id)
        .execution_options(populate_existing=True)
    )
    return sorted(result.tuples().all())


async def _manual_postings(db: AsyncSession) -> int:
    result = await db.execute(
        select(BudgetEnvelopePosting).where(BudgetEnvelopePosting.source_type == "manual")
    )
    return len(result.scalars().all())


async def _post(client: AsyncClient, route: str, body: dict) -> tuple[int, str]:
    with time_machine.travel(_TODAY, tick=False):
        response = await client.post(f"/api/v1/budgets/envelopes/{route}", json=body)
    detail = response.json().get("detail", "") if response.status_code != 200 else ""
    return response.status_code, str(detail)


@pytest.mark.parametrize(
    ("category_id", "reason"),
    [
        (_ARCHIVED, "archived"),
        (_HIDDEN, "put aside"),
        (_CHILD, "'Shopping'"),
        (_EMPTY, "no budget"),
    ],
)
async def test_allocate_refuses_a_category_the_board_does_not_show(
    client: AsyncClient, db_session: AsyncSession, category_id: str, reason: str
) -> None:
    await _ledger(db_session)

    status, detail = await _post(
        client, "allocate", {"month_key": _MONTH, "category_id": category_id, "amount": 25}
    )

    assert status == 422
    assert "not on the board of 2026-09" in detail
    assert reason in detail
    assert await _rows(db_session, category_id) == []
    assert await _manual_postings(db_session) == 0


async def test_adjust_refuses_a_category_the_board_does_not_show(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A negative adjust too: taking money out of an envelope nobody sees is no repair either."""
    await _ledger(db_session)

    status, detail = await _post(
        client, "adjust", {"month_key": _MONTH, "category_id": _CHILD, "amount": -10}
    )

    assert status == 422
    assert "'Shoes' is not on the board of 2026-09" in detail
    assert "assign to 'Shopping' instead" in detail
    assert await _rows(db_session, _CHILD) == []
    assert await _manual_postings(db_session) == 0


@pytest.mark.parametrize(("source", "target"), [(_FOOD, _ARCHIVED), (_EMPTY, _FOOD)])
async def test_move_refuses_either_side_off_the_board(
    client: AsyncClient, db_session: AsyncSession, source: str, target: str
) -> None:
    await _ledger(db_session)

    status, detail = await _post(
        client,
        "move",
        {"month_key": _MONTH, "from_category_id": source, "to_category_id": target, "amount": 20},
    )

    assert status == 422
    assert "not on the board of 2026-09" in detail
    assert await _rows(db_session, _FOOD) == [(_CLOSED, "closed")]
    assert await _manual_postings(db_session) == 0


async def test_every_board_envelope_still_takes_a_change(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The refusal is no wider than the board: allocate, adjust and move between two envelopes it
    shows all go through, the one without a stored row in the running month included."""
    await _ledger(db_session)

    allocated = await _post(
        client, "allocate", {"month_key": _MONTH, "category_id": _FOOD, "amount": 25}
    )
    adjusted = await _post(
        client, "adjust", {"month_key": _MONTH, "category_id": _PARENT, "amount": -5}
    )
    moved = await _post(
        client,
        "move",
        {"month_key": _MONTH, "from_category_id": _FOOD, "to_category_id": _HOUSE, "amount": 10},
    )

    assert (allocated, adjusted, moved) == ((200, ""), (200, ""), (200, ""))
    assert await _manual_postings(db_session) == 4


@pytest.mark.parametrize(
    ("route", "body"),
    [
        ("allocate", {"month_key": _CLOSED, "category_id": _LATE, "amount": 15}),
        ("adjust", {"month_key": _CLOSED, "category_id": _LATE, "amount": 15}),
        (
            "move",
            {"month_key": _CLOSED, "from_category_id": _FOOD, "to_category_id": _LATE, "amount": 15},
        ),
    ],
)
async def test_a_closed_month_takes_no_new_row(
    client: AsyncClient, db_session: AsyncSession, route: str, body: dict
) -> None:
    """Garden is on August's board (budgeted now, drawn from its plan) but has no row there. A
    change would write an open row into a closed month and open it again: refused, with why, and
    August stays closed -- the giving side of the move unchanged too."""
    await _ledger(db_session)

    status, detail = await _post(client, route, body)

    assert status == 422
    assert "2026-08 is closed and 'Garden' has no envelope in it" in detail
    assert await _rows(db_session, _LATE) == []
    assert await _rows(db_session, _FOOD) == [(_CLOSED, "closed")]
    assert await _manual_postings(db_session) == 0
    open_in_august = await db_session.execute(
        select(BudgetEnvelope.id).where(
            BudgetEnvelope.month_key == _CLOSED, BudgetEnvelope.status == "open"
        )
    )
    assert open_in_august.scalars().all() == []


async def test_a_row_a_closed_month_has_still_takes_a_correction(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The designer's ruling of 9 September 2026 stands: a past month may be corrected, and the
    correction works through. The row stays closed, so the month does too."""
    await _ledger(db_session)

    allocated = await _post(
        client, "allocate", {"month_key": _CLOSED, "category_id": _FOOD, "amount": 15}
    )
    moved = await _post(
        client,
        "move",
        {"month_key": _CLOSED, "from_category_id": _FOOD, "to_category_id": _HOUSE, "amount": 5},
    )

    assert (allocated, moved) == ((200, ""), (200, ""))
    assert await _rows(db_session, _FOOD) == [(_CLOSED, "closed")]
    assert await _rows(db_session, _HOUSE) == [(_CLOSED, "closed")]


async def test_auto_assign_in_a_closed_month_writes_no_new_row_either(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Auto-assign posts through `apply_manual_change` too. Taking everything back in August would
    reach Garden, which has no row there: the whole run is refused and nothing of it stays."""
    await _ledger(db_session)
    # August's plan is not recorded yet, so Garden stands at its plan there and taking it back
    # reaches it: in a recorded August it would read 0 and give nothing back (#2260).
    db_session.add(AppSetting(key=PLANS_RECORDED_KEY, value="2026-07"))
    await db_session.commit()

    status, detail = await _post(client, "auto-assign", {"month_key": _CLOSED, "strategy": "allBack"})

    assert status == 422
    assert "2026-08 is closed and 'Garden' has no envelope in it" in detail
    assert await _rows(db_session, _LATE) == []
    assert await _manual_postings(db_session) == 0
