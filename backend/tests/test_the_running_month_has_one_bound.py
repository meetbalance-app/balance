"""In the running month the board, the alert and the category figures end on one day: today (#1578).

The owner's decision (a) of 27 September 2026. From #1020 the envelope board and the overrun alert
counted the whole calendar month, so a row dated later in the running month -- a debit the bank
booked ahead, a row typed in advance on an account kept by hand -- was spent on the board while the
category figures, which end today, did not have it yet, and the help carried a table row saying so.
The board's spend filters now stop at `today_local()`: a row spends its envelope on its own day. A
month that has ended still counts whole, and a month still to come counts nothing yet.

Shown able to fail: over the whole calendar month the board read 305 on the 10th with 15 back, the
alert fired critical at 102 % of 300, the copilot said 305, and October's board read 60 in
September.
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
from app.models.category import Category
from app.models.transaction import Transaction
from app.schemas.money import money_number
from app.services import assistant, exact_figures
from app.services.alerts import budget_overrun_alerts, detect_alerts
from app.services.budget_envelopes import PLANS_RECORDED_KEY

pytestmark = pytest.mark.asyncio

_CID = "cat_1578_bound"
_BANK = "acc_1578_bank"
_CASH = "acc_1578_cash"


async def _seed(db: AsyncSession) -> None:
    # The test database ships budgeted categories; the board would hold theirs too.
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add_all([
        Account(id=_BANK, iban="NL00BOUN0000015784", name="Current", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True),
        Account(id=_CASH, iban="MANUAL-1578-CASH", name="Cash", balance=0.0,
                currency="EUR", is_active=True, is_manual=True, is_own_account=True),
        Category(id=_CID, name="Bound 1578", monthly_budget=300.0),
    ])
    await db.flush()
    for tid, account, day, amount in (
        ("t_1578_now", _BANK, date(2026, 9, 5), -200.0),
        # Typed in advance on the account kept by hand.
        ("t_1578_typed", _CASH, date(2026, 9, 20), -40.0),
        # A refund dated ahead comes back on its own day too.
        ("t_1578_back", _BANK, date(2026, 9, 25), 15.0),
        # A debit the bank booked ahead, on the 28th.
        ("t_1578_ahead", _BANK, date(2026, 9, 28), -80.0),
        # Next month's, dated before that month began.
        ("t_1578_next", _BANK, date(2026, 10, 5), -60.0),
    ):
        db.add(
            Transaction(
                id=tid, account_id=account, booking_date=day, value_date=day,
                amount=amount, currency="EUR", category_id=_CID, counterparty_name="Shop",
                is_internal_transfer=False,
            )
        )
    await db.commit()


async def _row(client: AsyncClient, month_key: str) -> dict:
    response = await client.get("/api/v1/budgets/envelopes", params={"month_key": month_key})
    assert response.status_code == 200, response.text
    return next(item for item in response.json()["items"] if item["category_id"] == _CID)


@time_machine.travel("2026-09-10 12:00:00", tick=False)
async def test_a_row_dated_later_this_month_is_spent_nowhere_yet(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)

    row = await _row(client, "2026-09")
    assert row["spent_amount"] == pytest.approx(200.0), "the board stops at today"
    assert row["refunded_amount"] == pytest.approx(0.0), "a refund dated ahead has not come back yet"

    # No period asked is the dashboard's running month: the 1st up to today.
    categories = (await client.get("/api/v1/dashboard/categories")).json()
    item = next(entry for entry in categories["items"] if entry["category_id"] == _CID)
    assert item["total"] == pytest.approx(row["spent_amount"]), "one bound: the category figures agree"

    fired = await detect_alerts(db_session, low_balance_threshold=0.0)
    overrun = [a for a in fired if a.kind == "budget_overrun" and a.category_id == _CID]
    assert overrun == [], "200 of 300 is no overrun: what is dated later this month is not spent yet"

    # The copilot's board spend over the whole calendar month (#1579) says what the board says.
    asked = await assistant._board_spend(
        db_session, _CID, date(2026, 9, 1), date(2026, 9, 30), await exact_figures.conversion(db_session)
    )
    assert asked is not None and float(asked.amount) == pytest.approx(row["spent_amount"])


async def test_a_row_counts_from_its_own_day(client: AsyncClient, db_session: AsyncSession) -> None:
    with time_machine.travel("2026-09-10 12:00:00", tick=False):
        await _seed(db_session)
        before = await _row(client, "2026-09")
    with time_machine.travel("2026-09-28 12:00:00", tick=False):
        after = await _row(client, "2026-09")

    assert before["spent_amount"] == pytest.approx(200.0)
    # The 28th has come: the hand-kept row of the 20th, the refund of the 25th and today's debit.
    assert after["spent_amount"] == pytest.approx(200.0 + 40.0 - 15.0 + 80.0)
    assert after["refunded_amount"] == pytest.approx(15.0)


async def test_a_month_that_has_ended_counts_whole_and_one_to_come_counts_nothing_yet(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    with time_machine.travel("2026-09-10 12:00:00", tick=False):
        await _seed(db_session)
        # Plans recorded through August; September's recording has not run by the 3rd of October,
        # so its plan of 300 stands there: a recorded past month without its row reads 0 (#2260).
        db_session.add(AppSetting(key=PLANS_RECORDED_KEY, value="2026-08"))
        await db_session.commit()
        to_come = await _row(client, "2026-10")
    with time_machine.travel("2026-10-03 12:00:00", tick=False):
        ended = await _row(client, "2026-09")
        overrun = [
            a for a in await budget_overrun_alerts(db_session, date(2026, 9, 30)) if a.category_id == _CID
        ]

    assert to_come["spent_amount"] == pytest.approx(0.0), "October's row is not spent before its day"
    assert ended["spent_amount"] == pytest.approx(305.0), "September has ended: all of it counts"
    assert len(overrun) == 1, "and the alert for a day in September reads September whole"
    assert money_number(overrun[0].amount) == pytest.approx(305.0)
