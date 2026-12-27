"""Reading the budget board writes no envelope row, and a month's plan is recorded apart from its
close (#1643).

#1607 stopped a look at a month BEFORE an envelope began from writing one. The rest stayed: a past
month AFTER the envelope began with no row of its own -- a gap -- got the monthly budget as a new
row the first time it was shown, and a category with no row at all got one wherever it was read
first. The running balance counts a row's budget in every month after it, so a look moved them.
The issue's own route into a gap: page back two months, change an amount in the oldest, then page
forward through the month between.

A read now writes no row. A month's plan is written by a change there or, for a month nobody
changed, by its recording once the month has ended: apart from the close, so a refusal there stops
no plan; once, so a later start writes no budget set since; and not at all on the first run, which
would write a reader's first budgets into the month before. Until then the walk counts the plan of
the month we are in, so looking ahead does not offer it twice, and recording it moves nothing.
"""

from __future__ import annotations

from datetime import date

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_rollover
from app.services.budget_envelopes import PLANS_RECORDED_KEY, month_key_for_date, shift_month_key

pytestmark = pytest.mark.asyncio

_CID = "cat_1643_weekly_shop"


def _spend(tid: str, day: date, amount: float) -> Transaction:
    return Transaction(
        id=tid, account_id="acc_1643", booking_date=day, value_date=day, amount=-amount,
        currency="EUR", category_id=_CID, counterparty_name="Supermarket",
        is_internal_transfer=False,
    )


async def _one_envelope(db: AsyncSession) -> None:
    """An account, and a board holding one envelope of 400 with no row anywhere yet."""
    # The test database ships budgeted categories; a board holding them measures theirs too.
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(
        Account(
            id="acc_1643", iban="NL91SPN1643000001", name="Payment account",
            balance=5000.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add(Category(id=_CID, name="Weekly shop", monthly_budget=400.0))
    await db.flush()


async def _seed(db: AsyncSession) -> tuple[str, str, str]:
    """Two months back, last month and this month, as month keys, with 300 spent under the
    envelope's category last month."""
    current = month_key_for_date(today_local())
    oldest, gap = shift_month_key(current, -2), shift_month_key(current, -1)
    await _one_envelope(db)
    db.add(_spend("txn_1643_gap", date(int(gap[:4]), int(gap[5:7]), 10), 300.0))
    await db.commit()
    return oldest, gap, current


def _recorded_through(month: str) -> AppSetting:
    """The marker as the recording leaves it once it has written ``month``."""
    return AppSetting(key=PLANS_RECORDED_KEY, value=month)


async def _board(client: AsyncClient, month: str) -> dict:
    response = await client.get("/api/v1/budgets/envelopes", params={"month_key": month})
    assert response.status_code == 200, response.text
    return response.json()


def _row(board: dict) -> dict:
    return next(item for item in board["items"] if item["category_id"] == _CID)


async def _stored(db: AsyncSession, month: str, category_id: str = _CID) -> list[BudgetEnvelope]:
    result = await db.execute(
        select(BudgetEnvelope).where(
            BudgetEnvelope.month_key == month, BudgetEnvelope.category_id == category_id
        )
    )
    return list(result.scalars().all())


async def test_paging_through_a_gap_leaves_this_month_where_it_was(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The issue's acceptance. Adding 50 two months back starts the envelope there, so last month
    is a gap; this month reads the same before and after a look at it, figure by figure. Both past
    months are recorded, so since #2260 (the owner's decision of 9 November 2026) the new row starts
    from 0 assigned and the gap assigns nothing: 50 less 300 is a shortfall, which does not roll."""
    oldest, gap, current = await _seed(db_session)
    added = await client.post(
        "/api/v1/budgets/envelopes/allocate",
        json={"month_key": oldest, "category_id": _CID, "amount": 50.0},
    )
    assert added.status_code == 200, added.text
    before = await _board(client, current)
    # 50 two months back, nothing assigned in the gap and 300 spent there: this month opens on 0.
    assert _row(before)["opening_balance"] == pytest.approx(0.0)

    await _board(client, gap)
    after = await _board(client, current)

    for figure in ("opening_balance", "budgeted_amount", "spent_amount", "available_amount"):
        assert _row(after)[figure] == pytest.approx(_row(before)[figure]), figure
    assert after["ready_to_assign"] == pytest.approx(before["ready_to_assign"])
    assert await _stored(db_session, gap) == []


async def test_a_category_with_no_row_is_drawn_and_written_nowhere(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The envelope has no row anywhere. A look at last month shows it there and writes
    nothing; this month draws its plan, stores nothing, and opens on nothing. Last month is
    recorded, so since #2260 (the owner's decision of 9 November 2026) it shows 0 assigned there,
    not its plan, and the 300 short."""
    _, gap, current = await _seed(db_session)

    shown = _row(await _board(client, gap))
    now = _row(await _board(client, current))

    assert shown["budgeted_amount"] == pytest.approx(0.0)
    assert shown["available_amount"] == pytest.approx(-300.0)
    assert now["opening_balance"] == pytest.approx(0.0)
    assert now["budgeted_amount"] == pytest.approx(400.0)
    assert now["available_amount"] == pytest.approx(400.0)
    assert await _stored(db_session, gap) == []
    assert await _stored(db_session, current) == []


async def test_the_close_preview_writes_no_row_either(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The preview is a read too: it writes nothing, and it shows what closing would do -- which
    for an envelope with no row in the month is nothing, since the close writes none (#1655)."""
    _, gap, _ = await _seed(db_session)

    response = await client.get(
        "/api/v1/budgets/envelopes/close-preview", params={"month_key": gap}
    )

    assert response.status_code == 200, response.text
    assert [i for i in response.json()["items"] if i["category_id"] == _CID] == []
    assert await _stored(db_session, gap) == []


async def test_next_month_opens_on_what_this_month_s_plan_leaves(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Looking ahead. This month is not recorded before it ends, and next month still opens on
    what its plan leaves: 400 less the 100 spent today. Opened at nothing, next month's Ready to
    assign would offer the 300 still in this month's envelope a second time."""
    _, _, current = await _seed(db_session)
    db_session.add(_spend("txn_1643_today", today_local(), 100.0))
    await db_session.commit()

    board = await _board(client, shift_month_key(current, 1))

    assert _row(board)["opening_balance"] == pytest.approx(300.0)
    assert _row(board)["available_amount"] == pytest.approx(700.0)
    assert board["total_available"] == pytest.approx(700.0)
    assert board["ready_to_assign"] == pytest.approx(board["accounts_total"] - 700.0)
    assert await _stored(db_session, current) == []


async def test_the_first_recording_writes_nothing_into_the_month_before(
    db_session: AsyncSession, own_session: None
) -> None:
    """A reader's first budget month. The scheduled close runs at every start; on a database it
    has never run on it marks last month as it stands, and this month's 400 lands in none of it --
    at the first start or the next."""
    from app.main import _scheduled_envelope_close

    _, gap, current = await _seed(db_session)

    await _scheduled_envelope_close()
    await _scheduled_envelope_close()

    db_session.expire_all()
    assert await _stored(db_session, gap) == []
    marker = await db_session.get(AppSetting, PLANS_RECORDED_KEY)
    assert marker is not None and marker.value == gap
    walked = await budget_rollover.derived_board(db_session, month_key=current)
    # Written into last month, its 400 less the 300 spent there would open this month on 100.
    assert float(walked[_CID].opening_balance.amount) == pytest.approx(0.0)
    assert float(walked[_CID].available.amount) == pytest.approx(400.0)


async def test_a_close_that_refuses_still_leaves_the_plan_recorded(
    db_session: AsyncSession, own_session: None
) -> None:
    """The close refuses every month while an older one is open, and nothing on the screen closes
    that one. The recording runs apart from it, so last month's plan still reaches this month."""
    from app.main import _scheduled_envelope_close

    oldest, gap, current = await _seed(db_session)
    db_session.add(_recorded_through(oldest))
    db_session.add(Category(id="cat_1643_old", name="Long ago", monthly_budget=0.0))
    await db_session.flush()
    db_session.add(
        BudgetEnvelope(
            id="env_1643_old", month_key="2019-01", category_id="cat_1643_old",
            opening_balance=0.0, budgeted_amount=10.0, spent_amount=0.0,
            rollover_in=0.0, rollover_out=0.0, closing_balance=10.0, status="open",
        )
    )
    await db_session.commit()

    await _scheduled_envelope_close()  # the close refuses, and says so in the log

    db_session.expire_all()
    (recorded,) = await _stored(db_session, gap)
    assert recorded.budgeted_amount == pytest.approx(400.0)
    assert recorded.status == "open", "the close refused, as it has to"
    walked = await budget_rollover.derived_board(db_session, month_key=current)
    # 400 recorded last month, 300 spent there: this month opens on the 100 left.
    assert float(walked[_CID].opening_balance.amount) == pytest.approx(100.0)


async def test_a_month_is_recorded_once(
    db_session: AsyncSession, own_session: None
) -> None:
    """The close runs again at every start. A budget set after last month was recorded is this
    month's: the next start writes it into last month nowhere, so this month does not open on it."""
    from app.main import _scheduled_envelope_close

    oldest, gap, current = await _seed(db_session)
    db_session.add(_recorded_through(oldest))
    await db_session.commit()
    await _scheduled_envelope_close()
    db_session.add(Category(id="cat_1643_late", name="Late plan", monthly_budget=250.0))
    await db_session.commit()

    await _scheduled_envelope_close()

    db_session.expire_all()
    assert [row.budgeted_amount for row in await _stored(db_session, gap)] == [
        pytest.approx(400.0)
    ]
    assert await _stored(db_session, gap, "cat_1643_late") == []
    walked = await budget_rollover.derived_board(db_session, month_key=current)
    assert float(walked["cat_1643_late"].opening_balance.amount) == pytest.approx(0.0)


async def test_recording_a_month_moves_no_figure(
    client: AsyncClient, db_session: AsyncSession, own_session: None
) -> None:
    """April read in the middle of March, and again once March has ended and been recorded: the
    same opening, because the walk counted March's plan all along and the recording writes exactly
    that."""
    from app.main import _scheduled_envelope_close

    await _one_envelope(db_session)
    db_session.add(_spend("txn_1643_march", date(2026, 3, 10), 100.0))
    await db_session.commit()

    with time_machine.travel("2026-03-15 12:00:00", tick=False):
        await _scheduled_envelope_close()
        during = _row(await _board(client, "2026-04"))
    with time_machine.travel("2026-04-01 12:00:00", tick=False):
        await _scheduled_envelope_close()
        after = _row(await _board(client, "2026-04"))

    assert during["opening_balance"] == pytest.approx(300.0)
    assert after["opening_balance"] == pytest.approx(during["opening_balance"])
    assert after["available_amount"] == pytest.approx(during["available_amount"])
    db_session.expire_all()
    assert [row.budgeted_amount for row in await _stored(db_session, "2026-03")] == [
        pytest.approx(400.0)
    ]
