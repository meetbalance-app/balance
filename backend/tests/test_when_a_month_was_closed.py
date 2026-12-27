"""When a month was closed, and why that is derived rather than stored (designer's §2 kicker).

Her kicker reads "september 2026 · afgesloten op 1 september · 16 enveloppen". The middle clause
had nothing to read: the board published `closed_count` and never a date, so it dropped out of
every past month. It matters more since the close became automatic on the 1st -- a reader who
pressed nothing arrives to find last month closed, and this is the only thing that says when.

THE CASES BELOW ARE THE ONES A STORED COLUMN WOULD GET WRONG. A reopen has to take the date with
it; a close posting written onto THIS month by the PREVIOUS month's close must not date it; and a
timestamp in the last hours of a UTC day must read as the local day the reader lived through.
"""

from __future__ import annotations

from datetime import date, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.models.category import Category
from app.services import budget_envelopes

_MONTH = "2026-05"
_NEXT = "2026-06"


async def _envelope(
    db: AsyncSession, month: str, category_id: str, *, budgeted: float, spent: float = 0.0
) -> str:
    envelope_id = f"env_{category_id}_{month}"
    db.add(
        BudgetEnvelope(
            id=envelope_id, month_key=month, category_id=category_id,
            opening_balance=0.0, budgeted_amount=budgeted, spent_amount=spent,
            closing_balance=budgeted - spent, rollover_in=0.0, rollover_out=0.0, status="open",
        )
    )
    return envelope_id


async def _one_envelope(db: AsyncSession) -> str:
    """A month with exactly one envelope, so nothing else can close it."""
    for cat in (await db.execute(select(Category))).scalars().all():
        cat.monthly_budget = 0.0
    groceries = await db.get(Category, "cat_groceries")
    assert groceries is not None
    groceries.monthly_budget = 300.0
    groceries.rollover_enabled = True
    envelope_id = await _envelope(db, _MONTH, "cat_groceries", budgeted=300.0, spent=100.0)
    await db.commit()
    return envelope_id


async def _board(client: AsyncClient, month: str = _MONTH) -> dict:
    resp = await client.get("/api/v1/budgets/envelopes", params={"month_key": month})
    assert resp.status_code == 200, resp.text
    return resp.json()


@pytest.mark.asyncio
async def test_an_open_month_has_no_close_date(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _one_envelope(db_session)

    assert (await _board(client))["closed_on"] is None


@pytest.mark.asyncio
@pytest.mark.wall_clock("the close posting is stamped by SQLite's func.now()")
async def test_a_closed_month_carries_the_day_it_was_closed(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _one_envelope(db_session)

    resp = await client.post(
        "/api/v1/budgets/envelopes/close-month",
        json={"month_key": _MONTH, "carry_deficit": False},
    )
    assert resp.status_code == 200, resp.text

    board = await _board(client)
    assert board["closed_count"] >= 1
    # The close ran just now, so the day it names is today in the reader's own timezone.
    from app.core.timezone import today_local

    assert board["closed_on"] == today_local().isoformat()


@pytest.mark.asyncio
async def test_reopening_takes_the_date_with_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """THE CASE A STORED COLUMN GETS WRONG. A reopen removes the close's own postings, so the date
    has to disappear with them -- a month that reads open while still naming the day it closed is
    two answers to one question."""
    await _one_envelope(db_session)
    await client.post(
        "/api/v1/budgets/envelopes/close-month",
        json={"month_key": _MONTH, "carry_deficit": False},
    )
    assert (await _board(client))["closed_on"] is not None

    reopened = await client.post(
        "/api/v1/budgets/envelopes/reopen-month", json={"month_key": _MONTH}
    )
    assert reopened.status_code == 200, reopened.text

    board = await _board(client)
    assert board["closed_on"] is None
    assert board["closed_count"] == 0


@pytest.mark.asyncio
async def test_the_carry_in_from_an_older_close_does_not_date_this_month(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A `rollover_in` posting sits on THIS month's envelope and is `month_close` too -- it was
    written by the PREVIOUS month's close. Reading it would date every month by the close of the
    one before it, and every month after a close would read as closed."""
    await _one_envelope(db_session)
    # June's row, as its recording writes it: the close writes next month's row only while that
    # month is the one we are in (#1655), and the carry-in needs a row to land on.
    await _envelope(db_session, _NEXT, "cat_groceries", budgeted=300.0)
    await db_session.commit()
    await client.post(
        "/api/v1/budgets/envelopes/close-month",
        json={"month_key": _MONTH, "carry_deficit": False},
    )

    # June received the carry-in, and June was never closed.
    carried = (
        await db_session.execute(
            select(BudgetEnvelopePosting)
            .join(BudgetEnvelope, BudgetEnvelope.id == BudgetEnvelopePosting.envelope_id)
            .where(
                BudgetEnvelope.month_key == _NEXT,
                BudgetEnvelopePosting.source_type == "month_close",
            )
        )
    ).scalars().all()
    assert carried, "the fixture must actually carry something forward, or this proves nothing"

    assert (await _board(client, _NEXT))["closed_on"] is None


@pytest.mark.asyncio
async def test_a_close_late_at_night_names_the_local_day_not_the_utc_one(
    db_session: AsyncSession
) -> None:
    """`posted_at` is naive UTC. A close at 00:30 on 1 June in Amsterdam is 22:30 on 31 May in UTC,
    and a bare `.date()` would print the day before the one the reader lived through."""
    envelope_id = await _one_envelope(db_session)
    db_session.add(
        BudgetEnvelopePosting(
            id="envp_late", envelope_id=envelope_id, posting_type="close", amount=0.0,
            source_type="month_close", source_id=f"{_MONTH}:cat_groceries:close",
            # 31 May 22:30 UTC == 1 June 00:30 in Europe/Amsterdam (CEST, UTC+2).
            posted_at=datetime(2026, 5, 31, 22, 30, 0),
        )
    )
    await db_session.commit()

    assert await budget_envelopes.month_closed_on(db_session, _MONTH) == date(2026, 6, 1)


@pytest.mark.asyncio
async def test_it_names_the_earliest_close_posting(db_session: AsyncSession) -> None:
    """Envelopes close in one pass, but a re-close after a reopen writes a second set. The date is
    the moment the close STARTED, not whichever row the database happened to hand back first."""
    envelope_id = await _one_envelope(db_session)
    for suffix, stamp in (
        ("a", datetime(2026, 6, 2, 9, 0, 0)),
        ("b", datetime(2026, 6, 1, 9, 0, 0)),
        ("c", datetime(2026, 6, 3, 9, 0, 0)),
    ):
        db_session.add(
            BudgetEnvelopePosting(
                id=f"envp_{suffix}", envelope_id=envelope_id, posting_type="close", amount=0.0,
                source_type="month_close", source_id=f"{_MONTH}:cat_groceries:close:{suffix}",
                posted_at=stamp,
            )
        )
    await db_session.commit()

    assert await budget_envelopes.month_closed_on(db_session, _MONTH) == date(2026, 6, 1)
