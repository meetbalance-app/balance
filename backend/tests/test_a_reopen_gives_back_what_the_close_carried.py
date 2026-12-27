"""A reopen gives back everything the close carried, a row in the next month or not (#2234, item 1).

The close carries an envelope's balance into a PAST next month that has no row (#2222, item 2):
it writes no row there (#1655), posts `rollover_out` on the closed row and counts it in
`rolled_over_total`, and whichever writes the next month's row later -- the recording or a
change -- opens it at that carry. The stored chain holds the carry on the closed row. The reopen
took back only what a next-month row had received, so it reported less than the close carried.

And a next-month row the recording wrote after the close holds that carry under the recording's
own posting (`{next}:{category}:carry_in`): the reopen took the carry off the row and left the
posting, and closing again posted the carry a second time beside it.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.models.category import Category
from app.models.transaction import Transaction
from app.services.budget_envelopes import close_month, record_month_plan, reopen_month
from app.services.budget_rollover import compare_with_stored

pytestmark = pytest.mark.asyncio

_JAN, _FEB = "2026-01", "2026-02"
_TODAY = "2026-04-20 12:00:00"
_SHOP = "cat_groceries"
_RENT = "cat_2234_rent"


def _row(month: str, category_id: str, budgeted: float, spent: float) -> BudgetEnvelope:
    return BudgetEnvelope(
        id=f"env_2234_{category_id}_{month}", month_key=month, category_id=category_id,
        opening_balance=0.0, budgeted_amount=budgeted, spent_amount=spent,
        rollover_in=0.0, rollover_out=0.0, closing_balance=budgeted - spent, status="open",
    )


async def _january(db: AsyncSession, *, rent_has_february: bool) -> None:
    """Groceries: 300 in January, 100 spent, no February row. Rent: 100 in January, nothing spent,
    and with ``rent_has_february`` a February row to receive its carry."""
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    groceries = await db.get(Category, _SHOP)
    assert groceries is not None
    groceries.monthly_budget = 300.0
    groceries.target_amount = None
    groceries.is_archived = False
    groceries.is_hidden_from_budgets = False
    groceries.parent_id = None
    db.add(Category(id=_RENT, name="Rent 2234", monthly_budget=100.0))
    db.add(
        Account(
            id="acc_2234_reopen", iban="NL91ABNA0417162234", name="Reopen test account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add(
        Transaction(
            id="txn_2234_jan", account_id="acc_2234_reopen",
            booking_date=date(2026, 1, 11), value_date=date(2026, 1, 11),
            amount=-100.0, currency="EUR", category_id=_SHOP,
        )
    )
    await db.flush()
    db.add_all([_row(_JAN, _SHOP, 300.0, 100.0), _row(_JAN, _RENT, 100.0, 0.0)])
    if rent_has_february:
        db.add(_row(_FEB, _RENT, 100.0, 0.0))
    await db.commit()


async def _rows(db: AsyncSession) -> dict[tuple[str, str], tuple[Any, ...]]:
    """Every row: status, opening, rollover in, rollover out, closing balance."""
    result = await db.execute(select(BudgetEnvelope).execution_options(populate_existing=True))
    return {
        (row.month_key, row.category_id): (
            row.status,
            round(row.opening_balance, 2),
            round(row.rollover_in, 2),
            round(row.rollover_out, 2),
            round(row.closing_balance, 2),
        )
        for row in result.scalars().all()
    }


async def _postings(db: AsyncSession) -> list[tuple[str, str, float]]:
    result = await db.execute(
        select(
            BudgetEnvelopePosting.posting_type,
            BudgetEnvelopePosting.source_id,
            BudgetEnvelopePosting.amount,
        ).order_by(BudgetEnvelopePosting.source_id)
    )
    return [(kind, source, round(amount, 2)) for kind, source, amount in result.tuples().all()]


async def _carried_in(db: AsyncSession, month: str, category_id: str) -> float:
    """What a row's carry-in postings add up to, whoever wrote them."""
    total = (
        await db.execute(
            select(func.coalesce(func.sum(BudgetEnvelopePosting.amount), 0.0))
            .join(BudgetEnvelope, BudgetEnvelope.id == BudgetEnvelopePosting.envelope_id)
            .where(
                BudgetEnvelope.month_key == month,
                BudgetEnvelope.category_id == category_id,
                BudgetEnvelopePosting.posting_type == "rollover_in",
            )
        )
    ).scalar_one()
    return round(float(total), 2)


async def _board(client: AsyncClient, month: str, category_id: str) -> dict[str, Any]:
    resp = await client.get("/api/v1/budgets/envelopes", params={"month_key": month})
    assert resp.status_code == 200, resp.text
    return next(item for item in resp.json()["items"] if item["category_id"] == category_id)


async def _close(client: AsyncClient) -> dict[str, Any]:
    resp = await client.post(
        "/api/v1/budgets/envelopes/close-month", json={"month_key": _JAN, "carry_deficit": True}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _reopen(client: AsyncClient) -> dict[str, Any]:
    resp = await client.post("/api/v1/budgets/envelopes/reopen-month", json={"month_key": _JAN})
    assert resp.status_code == 200, resp.text
    return resp.json()


def _gaps(divergences: list[Any]) -> list[tuple[str, Any, Any, tuple[str, ...]]]:
    return [(d.category_id, d.stored_opening, d.derived_opening, d.reasons) for d in divergences]


async def test_a_reopen_takes_back_the_carry_into_a_past_month_without_its_row(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """February is past and has no groceries row: the close carries the 200 left over and counts it
    beside rent's 100, and the reopen gives back all 300 -- not only the 100 a row received. The
    stored chain stands as the board does: after the close the closed row carries what the board
    opens February at and February compares clean, and after the reopen January is the row it was."""
    await _january(db_session, rent_has_february=True)
    with time_machine.travel(_TODAY, tick=False):
        before = await _rows(db_session)
        february_before = _gaps(await compare_with_stored(db_session, month_key=_FEB))

        closed = await _close(client)
        assert closed["rolled_over_total"] == pytest.approx(300.0)
        after_close = await _rows(db_session)
        assert after_close[(_JAN, _SHOP)][3] == pytest.approx(
            (await _board(client, _FEB, _SHOP))["opening_balance"]
        ), "the closed row carries what the board opens February at"
        assert await compare_with_stored(db_session, month_key=_JAN) == []
        assert february_before != []
        assert await compare_with_stored(db_session, month_key=_FEB) == [], (
            "February's stored side opens at January's carry, as its recording will write it"
        )

        reopened = await _reopen(client)
        assert reopened["rollback_total"] == pytest.approx(closed["rolled_over_total"])
        assert await _rows(db_session) == before
        assert [p for p in await _postings(db_session) if p[1].startswith(f"{_JAN}:")] == []
        board_january = await _board(client, _JAN, _SHOP)
        stored_january = before[(_JAN, _SHOP)]
        assert (board_january["opening_balance"], board_january["available_amount"]) == (
            pytest.approx(stored_january[1]),
            pytest.approx(stored_january[4]),
        )
        assert await compare_with_stored(db_session, month_key=_JAN) == []
        # February's comparison is where the close found it: the close and the reopen moved nothing
        # on the board, which reads the walk, and nothing in the stored rows the reopen restored.
        assert _gaps(await compare_with_stored(db_session, month_key=_FEB)) == february_before


async def test_close_reopen_close_is_the_first_close_again(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The round trip with no February row anywhere: the second close reports, writes and posts
    exactly what the first did, and the reopen between them gave back what the first carried."""
    await _january(db_session, rent_has_february=False)
    with time_machine.travel(_TODAY, tick=False):
        first = await _close(client)
        assert await compare_with_stored(db_session, month_key=_FEB) == []
        rows, postings = await _rows(db_session), await _postings(db_session)
        reopened = await _reopen(client)
        second = await _close(client)

    assert first["rolled_over_total"] == pytest.approx(300.0)
    assert reopened["rollback_total"] == pytest.approx(first["rolled_over_total"])
    assert (second["closed_count"], second["rolled_over_total"]) == (
        first["closed_count"],
        pytest.approx(first["rolled_over_total"]),
    )
    assert await _rows(db_session) == rows
    assert await _postings(db_session) == postings


async def test_a_reopen_takes_back_the_carry_a_later_recording_wrote_into_the_next_month(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Closed while February had no row, then February recorded: its groceries row opens at the 200
    under the recording's own carry-in posting. The reopen takes the 200 off the row AND that
    posting, and closing again posts the carry once -- February holds it once, as the board does."""
    await _january(db_session, rent_has_february=False)
    with time_machine.travel(_TODAY, tick=False):
        first = await _close(client)
        await record_month_plan(db_session, _FEB)
        await db_session.commit()
        recorded = await _rows(db_session)
        assert recorded[(_FEB, _SHOP)][1:3] == (200.0, 200.0)
        assert await _carried_in(db_session, _FEB, _SHOP) == 200.0
        assert await compare_with_stored(db_session, month_key=_FEB) == []

        reopened = await _reopen(client)
        assert reopened["rollback_total"] == pytest.approx(first["rolled_over_total"])
        assert (await _rows(db_session))[(_FEB, _SHOP)][1:3] == (0.0, 0.0)
        assert await _carried_in(db_session, _FEB, _SHOP) == 0.0, "the row's carry-in posting goes too"

        second = await _close(client)
        assert second["rolled_over_total"] == pytest.approx(first["rolled_over_total"])
        assert await _rows(db_session) == recorded
        assert await _carried_in(db_session, _FEB, _SHOP) == 200.0, "carried once, not twice"
        assert await compare_with_stored(db_session, month_key=_FEB) == []
        assert (await _board(client, _FEB, _SHOP))["opening_balance"] == pytest.approx(200.0)


@pytest.mark.xfail(strict=True, reason="#2266 item 6")
async def test_a_reopen_takes_back_a_stale_carry_in_beside_a_rollover_in(
    db_session: AsyncSession,
) -> None:
    """February opens at the 200 under its carry_in posting, then gets a stale state where its row
    has a rollover_in posting and a higher opening balance. The reopen takes both postings off and
    brings the opening back to 0, and closing again carries once and leaves it clean."""
    await _january(db_session, rent_has_february=False)
    with time_machine.travel(_TODAY, tick=False):
        await close_month(db_session, month_key=_JAN, carry_deficit=True)
        await record_month_plan(db_session, _FEB)
        await db_session.commit()

        envelope = (
            await db_session.execute(
                select(BudgetEnvelope).where(
                    BudgetEnvelope.month_key == _FEB, BudgetEnvelope.category_id == _SHOP
                )
            )
        ).scalar_one_or_none()
        assert envelope is not None

        db_session.add(
            BudgetEnvelopePosting(
                id=f"pos_{_FEB}_rollover_in",
                envelope_id=envelope.id,
                posting_type="rollover_in",
                amount=200.0,
                source_type="month_close",
                source_id=f"{_JAN}:{_SHOP}:rollover_in:{_FEB}",
            )
        )
        envelope.opening_balance += 200.0
        envelope.rollover_in += 200.0
        await db_session.commit()

        await reopen_month(db_session, month_key=_JAN)
        await db_session.commit()

        envelope = (
            await db_session.execute(
                select(BudgetEnvelope).where(
                    BudgetEnvelope.month_key == _FEB, BudgetEnvelope.category_id == _SHOP
                )
            )
        ).scalar_one_or_none()
        assert envelope is not None
        assert envelope.opening_balance == 0.0
        assert envelope.rollover_in == 0.0
        assert await _carried_in(db_session, _FEB, _SHOP) == 0.0

        await close_month(db_session, month_key=_JAN, carry_deficit=True)
        await db_session.commit()

        assert await _carried_in(db_session, _FEB, _SHOP) == 200.0
        assert await compare_with_stored(db_session, month_key=_FEB) == []
