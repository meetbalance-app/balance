"""The automatic close takes the months the plan recording caught up (#1658, after #1655).

Since #1655 the recording writes every month it missed -- a box off for a whole month, a recording
that failed on the 1st -- and the rows it writes there are open. The close took one month, the one
that just ended, so a month caught up stayed open: the line under the board named it, no screen
closed it, and the close refused every month after it. It now closes them, oldest first, through
the month that just ended, and the first month that refuses stops it there.

`own_session` hands the job the test database: it opens its own session.
"""

from __future__ import annotations

from datetime import date

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_envelopes

pytestmark = pytest.mark.asyncio

_CID = "cat_1658_weekly_shop"


async def _one_envelope(db: AsyncSession, *, recorded_through: str) -> None:
    """An account, a board holding one envelope of 400 that carries its surplus, and the marker
    where the recording last stopped."""
    # The test database ships budgeted categories; a board holding them measures theirs too.
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(
        Account(
            id="acc_1658", iban="NL91SPN1658000001", name="Payment account",
            balance=5000.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add(Category(id=_CID, name="Weekly shop", monthly_budget=400.0, rollover_enabled=True))
    db.add(AppSetting(key=budget_envelopes.PLANS_RECORDED_KEY, value=recorded_through))
    await db.commit()


async def _statuses(db: AsyncSession) -> dict[str, set[str]]:
    """Every month holding a row of the envelope, with the statuses its rows hold."""
    found: dict[str, set[str]] = {}
    for month, status in (
        await db.execute(
            select(BudgetEnvelope.month_key, BudgetEnvelope.status).where(
                BudgetEnvelope.category_id == _CID
            )
        )
    ).all():
        found.setdefault(month, set()).add(status)
    return found


async def _postings(db: AsyncSession) -> int:
    return (
        await db.execute(select(func.count()).select_from(BudgetEnvelopePosting))
    ).scalar_one()


async def _open_months(client: AsyncClient) -> list[str]:
    """The months the line under the board names, oldest first."""
    response = await client.get("/api/v1/budgets/envelopes/unclosed-months")
    assert response.status_code == 200, response.text
    return [month["month_key"] for month in response.json()]


async def test_a_box_off_for_a_month_closes_the_month_it_missed_and_the_one_after(
    client: AsyncClient, db_session: AsyncSession, own_session: None
) -> None:
    """The issue's acceptance. The job ran on 1 August -- July recorded and closed, August's row
    written for its carry -- and the box was off all September. On 2 October the recording catches
    August up beside September, and the close takes August and then September: no month before
    October is open and the line under the board names none. It took September alone, which
    refused behind August, and the line named both. A second start records nothing and closes
    nothing again."""
    from app.main import _scheduled_envelope_close

    await _one_envelope(db_session, recorded_through="2026-06")

    with time_machine.travel("2026-08-01 12:00:00", tick=False):
        await _scheduled_envelope_close()
    with time_machine.travel("2026-10-02 12:00:00", tick=False):
        await _scheduled_envelope_close()
        after_first = await _postings(db_session)
        await _scheduled_envelope_close()
        after_second = await _postings(db_session)
        open_months = await _open_months(client)

    assert open_months == []
    statuses = await _statuses(db_session)
    assert {month: kinds for month, kinds in statuses.items() if month < "2026-10"} == {
        "2026-07": {"closed"},
        "2026-08": {"closed"},
        "2026-09": {"closed"},
    }
    assert after_second == after_first
    db_session.expire_all()
    marker = await db_session.get(AppSetting, budget_envelopes.PLANS_RECORDED_KEY)
    assert marker is not None and marker.value == "2026-09"


async def test_a_month_without_a_rate_stops_the_sweep_there(
    client: AsyncClient, db_session: AsyncSession, own_session: None
) -> None:
    """The recording last ran on 1 August and the box was off until 2 November; September holds a
    purchase in dirham, a code the ECB never publishes. The recording catches August, September and
    October up; the close takes August, refuses September -- closing it would carry a 1:1 guess
    forward (#166) -- and stops there, so October stays open behind it and the line names
    September first. It took October alone, which refused behind August, and closed nothing."""
    from app.main import _scheduled_envelope_close

    await _one_envelope(db_session, recorded_through="2026-07")
    db_session.add(
        Transaction(
            id="txn_1658_aed", account_id="acc_1658", booking_date=date(2026, 9, 15),
            value_date=date(2026, 9, 15), amount=-80.0, currency="AED", category_id=_CID,
            counterparty_name="Souk", is_internal_transfer=False,
        )
    )
    await db_session.commit()

    with time_machine.travel("2026-11-02 12:00:00", tick=False):
        await _scheduled_envelope_close()  # the refusal is logged, not raised
        open_months = await _open_months(client)

    assert await _statuses(db_session) == {
        "2026-08": {"closed"},
        "2026-09": {"open"},
        "2026-10": {"open"},
    }
    assert open_months == ["2026-09", "2026-10"]
