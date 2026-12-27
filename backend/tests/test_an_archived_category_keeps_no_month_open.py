"""A category archived since keeps no month open (#1659, after #1655).

The close went through the board's rows, and the board shows no archived category, so the row such
a category had in a month before its archiving stayed open. The month never closed, every later
close refused while it stood open, and the line under the board named it with no screen to resolve
it. The close now closes that row too, on what it holds -- carrying it only into a row it has
(#2187) -- and the preview counts the same rows (the rule of #1655).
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
from app.services import history_health

pytestmark = pytest.mark.asyncio

_SHOP = "cat_1659_weekly_shop"
_HOBBY = "cat_1659_old_hobby"


def _row(month: str, category_id: str, budgeted: float, spent: float) -> BudgetEnvelope:
    """A stored, open envelope row."""
    return BudgetEnvelope(
        id=f"env_1659_{category_id}_{month}", month_key=month, category_id=category_id,
        opening_balance=0.0, budgeted_amount=budgeted, spent_amount=spent,
        rollover_in=0.0, rollover_out=0.0, closing_balance=budgeted - spent, status="open",
    )


async def _a_hobby_archived_in_april(db: AsyncSession) -> None:
    """A weekly shop of 400 with rows in March and April, and a hobby of 50 with a row in March
    alone -- 20 spent there, 30 to carry -- archived in April. Both carry their surplus."""
    # The test database ships budgeted categories; a board holding them measures theirs too.
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(
        Account(
            id="acc_1659", iban="NL91SPN1659000001", name="Payment account",
            balance=5000.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add(Category(id=_SHOP, name="Weekly shop", monthly_budget=400.0, rollover_enabled=True))
    db.add(
        Category(
            id=_HOBBY, name="Old hobby", monthly_budget=50.0, rollover_enabled=True,
            is_archived=True,
        )
    )
    await db.flush()
    db.add(_row("2026-03", _SHOP, 400.0, 0.0))
    db.add(_row("2026-04", _SHOP, 400.0, 0.0))
    db.add(_row("2026-03", _HOBBY, 50.0, 20.0))
    await db.commit()


async def _stored(db: AsyncSession, month: str, category_id: str) -> list[BudgetEnvelope]:
    result = await db.execute(
        select(BudgetEnvelope).where(
            BudgetEnvelope.month_key == month, BudgetEnvelope.category_id == category_id
        )
    )
    return list(result.scalars().all())


async def _close(client: AsyncClient, month: str) -> dict:
    response = await client.post(
        "/api/v1/budgets/envelopes/close-month",
        json={"month_key": month, "carry_deficit": True},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_march_closes_with_the_archived_row_and_april_follows(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The issue's example. The hobby has a row in March and is archived in April. March's close
    left that row open, so April's refused: March was still open. March's close closes it now, on
    what it holds, and April's follows; no month is left for the line or the alert to name."""
    await _a_hobby_archived_in_april(db_session)

    # Closed late by hand while April runs: the month a new row would be written into.
    with time_machine.travel("2026-04-20 12:00:00", tick=False):
        march = await _close(client, "2026-03")
    with time_machine.travel("2026-05-01 12:00:00", tick=False):
        april = await _close(client, "2026-04")
    with time_machine.travel("2026-05-15 12:00:00", tick=False):
        unclosed = await client.get("/api/v1/budgets/envelopes/unclosed-months")

    assert march["closed_count"] == 2
    (hobby,) = await _stored(db_session, "2026-03", _HOBBY)
    assert hobby.status == "closed"
    # It closes on what it holds, 50 assigned less 20 spent; with no row in April to receive it,
    # nothing is rolled out (#2187).
    assert hobby.rollover_out == pytest.approx(0.0)
    assert hobby.closing_balance == pytest.approx(30.0)
    # An archived category gets no new row to carry into.
    assert await _stored(db_session, "2026-04", _HOBBY) == []
    assert april["closed_count"] == 1
    assert unclosed.status_code == 200, unclosed.text
    assert unclosed.json() == []
    assert await history_health.unclosed_past_months(db_session, today=date(2026, 5, 15)) == []


async def test_the_preview_counts_the_archived_row_the_close_closes(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The rule of #1655, kept. The preview of March listed the weekly shop alone; now that the
    close closes the hobby's row too, the preview counts it as well, and it carries what the close
    rolls: the shop's 400, and nothing of the hobby's 30, which no April row receives (#2187)."""
    await _a_hobby_archived_in_april(db_session)

    with time_machine.travel("2026-05-15 12:00:00", tick=False):
        preview = await client.get(
            "/api/v1/budgets/envelopes/close-preview",
            params={"month_key": "2026-03", "carry_deficit": True},
        )
        closed = await _close(client, "2026-03")

    assert preview.status_code == 200, preview.text
    items = preview.json()["items"]
    assert sorted(item["category_id"] for item in items) == sorted([_SHOP, _HOBBY])
    assert len(items) == closed["closed_count"]
    assert preview.json()["total_rollover_out"] == pytest.approx(closed["rolled_over_total"])
    assert closed["rolled_over_total"] == pytest.approx(400.0)


async def test_a_spend_without_a_rate_on_the_archived_row_does_not_refuse_the_close(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The close takes the archived row as it stands and converts nothing of it, so a dirham
    booking on the hobby in March -- a code the test ledger has no rate for -- neither refuses the
    month nor moves the row's spend. Refusing would keep March open once more."""
    await _a_hobby_archived_in_april(db_session)
    db_session.add(
        Transaction(
            id="txn_1659_aed", account_id="acc_1659", booking_date=date(2026, 3, 12),
            value_date=date(2026, 3, 12), amount=-80.0, currency="AED", category_id=_HOBBY,
            counterparty_name="Hobby shop", is_internal_transfer=False,
        )
    )
    await db_session.commit()

    with time_machine.travel("2026-05-15 12:00:00", tick=False):
        closed = await _close(client, "2026-03")

    assert closed["closed_count"] == 2
    (hobby,) = await _stored(db_session, "2026-03", _HOBBY)
    assert hobby.status == "closed"
    assert hobby.spent_amount == pytest.approx(20.0)
