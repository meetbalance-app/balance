"""A budget write the board refuses says why in a code the screens translate (#2227, items 1 and 2).

Allocate, adjust and move refuse a category the month's board does not show, and a new row in a
closed month (#2187). The reason came back as an English sentence only, and the Budgets screens
cannot pass English through to a Dutch reader, so they showed their generic failure line and the
reader never learned why. Each refusal now carries a code beside the sentence, one per reason.

The undo of a move that left an unbudgeted envelope at zero is one of them: the move took the
envelope off the board, so the move back is refused like any other write to a row the board does
not show (the decision of #2227: the board rule of #2187 stays as the owner set it, and the screen
says why instead of failing without a word).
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

_FOOD = "cat_2227_food"
_PARENT = "cat_2227_shopping"
_CHILD = "cat_2227_shoes"
_ARCHIVED = "cat_2227_old_hobby"
_HIDDEN = "cat_2227_wedding"
_EMPTY = "cat_2227_unbudgeted"
_JOBS = "cat_2227_odd_jobs"
_LATE = "cat_2227_garden"


def _row(month: str, category_id: str, budgeted: float, status: str) -> BudgetEnvelope:
    return BudgetEnvelope(
        id=f"env_2227_{category_id}_{month}", month_key=month, category_id=category_id,
        opening_balance=0.0, budgeted_amount=budgeted, spent_amount=0.0, rollover_in=0.0,
        rollover_out=0.0, closing_balance=budgeted, status=status,
    )


async def _ledger(db: AsyncSession) -> None:
    """Food on the board, a budgeted group with a child, an archived, a put-aside and an empty
    unbudgeted category; Odd jobs unbudgeted but carrying 20 out of a closed August; Garden
    budgeted only since September, with no row in August."""
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(
        Account(
            id="acc_2227", iban="NL91SPN2227000001", name="Payment account", balance=2000.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add_all(
        [
            Category(id=_FOOD, name="Food", monthly_budget=300.0, sort_order=1),
            Category(id=_PARENT, name="Shopping", monthly_budget=200.0, sort_order=3),
            Category(id=_CHILD, name="Shoes", monthly_budget=0.0, parent_id=_PARENT, sort_order=4),
            Category(id=_ARCHIVED, name="Old hobby", monthly_budget=50.0, is_archived=True),
            Category(id=_HIDDEN, name="Wedding", monthly_budget=0.0, is_hidden_from_budgets=True),
            Category(id=_EMPTY, name="Spare", monthly_budget=0.0),
            Category(id=_JOBS, name="Odd jobs", monthly_budget=0.0, sort_order=6),
            Category(id=_LATE, name="Garden", monthly_budget=40.0, sort_order=5),
        ]
    )
    await db.flush()
    db.add(_row(_CLOSED, _FOOD, 300.0, "closed"))
    db.add(_row(_CLOSED, _PARENT, 200.0, "closed"))
    db.add(_row(_CLOSED, _JOBS, 20.0, "closed"))
    await db.commit()


async def _post(client: AsyncClient, route: str, body: dict) -> tuple[int, object]:
    with time_machine.travel(_TODAY, tick=False):
        response = await client.post(f"/api/v1/budgets/envelopes/{route}", json=body)
    return response.status_code, response.json().get("detail") if response.status_code != 200 else None


async def _manual_postings(db: AsyncSession) -> int:
    result = await db.execute(
        select(BudgetEnvelopePosting).where(BudgetEnvelopePosting.source_type == "manual")
    )
    return len(result.scalars().all())


@pytest.mark.parametrize(
    ("category_id", "code", "words"),
    [
        (_ARCHIVED, "budgets.off_board.archived", "archived"),
        (_HIDDEN, "budgets.off_board.put_aside", "put aside"),
        (_CHILD, "budgets.off_board.group_budgeted", "'Shopping'"),
        (_EMPTY, "budgets.off_board.no_budget", "no budget"),
    ],
)
async def test_an_off_board_refusal_names_its_reason_in_a_code(
    client: AsyncClient, db_session: AsyncSession, category_id: str, code: str, words: str
) -> None:
    await _ledger(db_session)

    status, detail = await _post(
        client, "allocate", {"month_key": _MONTH, "category_id": category_id, "amount": 25}
    )

    assert status == 422
    assert isinstance(detail, dict)
    assert detail["code"] == code
    assert "not on the board of 2026-09" in detail["message"]
    assert words in detail["message"]
    assert await _manual_postings(db_session) == 0


@pytest.mark.parametrize(
    ("route", "body"),
    [
        ("allocate", {"month_key": _CLOSED, "category_id": _LATE, "amount": 15}),
        ("adjust", {"month_key": _CLOSED, "category_id": _LATE, "amount": -15}),
        (
            "move",
            {"month_key": _CLOSED, "from_category_id": _FOOD, "to_category_id": _LATE, "amount": 15},
        ),
    ],
)
async def test_a_closed_month_refusal_carries_its_code(
    client: AsyncClient, db_session: AsyncSession, route: str, body: dict
) -> None:
    await _ledger(db_session)

    status, detail = await _post(client, route, body)

    assert status == 422
    assert isinstance(detail, dict)
    assert detail["code"] == "budgets.month_closed"
    assert "2026-08 is closed and 'Garden' has no envelope in it" in detail["message"]
    assert await _manual_postings(db_session) == 0


async def test_the_undo_of_a_move_that_emptied_an_unbudgeted_envelope_is_refused_with_why(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Odd jobs carries 20 into September; the reader assigns it 15, it spends 20, and the reader
    moves the 15 left to Food. Assigned nets to zero and nothing is held, so Odd jobs leaves the
    board, and the move back -- what the undo pill sends -- is refused with the board's code,
    writing nothing."""
    await _ledger(db_session)

    assigned, _ = await _post(
        client, "allocate", {"month_key": _MONTH, "category_id": _JOBS, "amount": 15}
    )
    db_session.add(
        Transaction(
            id="txn_2227_jobs", account_id="acc_2227", booking_date=date(2026, 9, 3),
            value_date=date(2026, 9, 3), amount=-20.0, currency="EUR", category_id=_JOBS,
            counterparty_name="Hardware shop", is_internal_transfer=False,
        )
    )
    await db_session.commit()
    moved, _ = await _post(
        client,
        "move",
        {"month_key": _MONTH, "from_category_id": _JOBS, "to_category_id": _FOOD, "amount": 15},
    )
    assert (assigned, moved) == (200, 200)
    written = await _manual_postings(db_session)

    status, detail = await _post(
        client,
        "move",
        {"month_key": _MONTH, "from_category_id": _FOOD, "to_category_id": _JOBS, "amount": 15},
    )

    assert status == 422
    assert isinstance(detail, dict)
    assert detail["code"] == "budgets.off_board.no_budget"
    assert "'Odd jobs' is not on the board of 2026-09" in detail["message"]
    assert await _manual_postings(db_session) == written


async def test_an_auto_assign_into_a_closed_month_carries_its_code(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#2240, item 2: auto-assign posts through the same path, so taking everything back in a
    closed August reaches Garden, which has no row there, and is refused -- with only the English
    sentence, which the menu could not translate. It now carries the code allocate, adjust and move
    give, and writes nothing."""
    await _ledger(db_session)
    # August's plan is not recorded yet, so Garden stands at its plan there and taking it back
    # reaches it: in a recorded August it would read 0 and give nothing back (#2260).
    db_session.add(AppSetting(key=PLANS_RECORDED_KEY, value="2026-07"))
    await db_session.commit()

    status, detail = await _post(
        client, "auto-assign", {"month_key": _CLOSED, "strategy": "allBack"}
    )

    assert status == 422
    assert isinstance(detail, dict)
    assert detail["code"] == "budgets.month_closed"
    assert "2026-08 is closed and 'Garden' has no envelope in it" in detail["message"]
    assert await _manual_postings(db_session) == 0
