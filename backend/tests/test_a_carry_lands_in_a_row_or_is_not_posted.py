"""A carry the close posts lands in a row, or the close does not post it (#2187, point 4).

Since #1659 the close takes the row of an archived or put-aside category with the rest of its month,
"on what it holds and with its own carry-over". But such a category gets no new row in the month
after (#1659: the close writes none for it, the recording writes only the board's), so its carry
was posted as `rollover_out`, counted in `rolled_over_total` and in the preview's total, and landed
nowhere -- the shape #273 named: money reported as carried that no row received.

Now the carry of a category that has no open row in the month after and will get none is not
posted: the row closes on what it holds (`closing_balance`), with nothing rolled out, and the
totals count only what a row receives. A put-aside category that does have the next month's row
still carries into it. A board category without one yet still posts, because the row the recording
or a change writes there takes the closed month's carry (`test_a_surplus_carries_through_the_close`).
"""

from __future__ import annotations

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.models.category import Category

pytestmark = pytest.mark.asyncio

_SHOP = "cat_2187_weekly_shop"
_ARCHIVED = "cat_2187_old_hobby"
_ASIDE = "cat_2187_house_move"


def _row(month: str, category_id: str, budgeted: float, spent: float) -> BudgetEnvelope:
    return BudgetEnvelope(
        id=f"env_2187_{category_id}_{month}", month_key=month, category_id=category_id,
        opening_balance=0.0, budgeted_amount=budgeted, spent_amount=spent,
        rollover_in=0.0, rollover_out=0.0, closing_balance=budgeted - spent, status="open",
    )


async def _march(db: AsyncSession, *, aside_has_april: bool) -> None:
    """A weekly shop of 400 with rows in March and April; an archived hobby holding 30 in March
    (50 assigned, 20 spent); a house move put aside holding 60 in March, with or without a row in
    April."""
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db.add(
        Account(
            id="acc_2187_carry", iban="NL91SPN2187000004", name="Payment account",
            balance=5000.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    db.add_all(
        [
            Category(id=_SHOP, name="Weekly shop", monthly_budget=400.0),
            Category(id=_ARCHIVED, name="Old hobby", monthly_budget=50.0, is_archived=True),
            Category(id=_ASIDE, name="House move", monthly_budget=0.0, is_hidden_from_budgets=True),
        ]
    )
    await db.flush()
    db.add_all(
        [
            _row("2026-03", _SHOP, 400.0, 0.0),
            _row("2026-04", _SHOP, 400.0, 0.0),
            _row("2026-03", _ARCHIVED, 50.0, 20.0),
            _row("2026-03", _ASIDE, 60.0, 0.0),
        ]
    )
    if aside_has_april:
        db.add(_row("2026-04", _ASIDE, 0.0, 0.0))
    await db.commit()


async def _preview_and_close(client: AsyncClient) -> tuple[dict, dict]:
    with time_machine.travel("2026-04-20 12:00:00", tick=False):
        preview = await client.get(
            "/api/v1/budgets/envelopes/close-preview",
            params={"month_key": "2026-03", "carry_deficit": True},
        )
        closed = await client.post(
            "/api/v1/budgets/envelopes/close-month",
            json={"month_key": "2026-03", "carry_deficit": True},
        )
    assert preview.status_code == 200, preview.text
    assert closed.status_code == 200, closed.text
    return preview.json(), closed.json()


async def _stored(db: AsyncSession, month: str, category_id: str) -> BudgetEnvelope | None:
    result = await db.execute(
        select(BudgetEnvelope)
        .where(BudgetEnvelope.month_key == month, BudgetEnvelope.category_id == category_id)
        .execution_options(populate_existing=True)
    )
    return result.scalar_one_or_none()


async def _carries(db: AsyncSession) -> tuple[set[str], set[str]]:
    """The categories March's close posted a carry out of, and those it posted one into April for."""
    result = await db.execute(
        select(BudgetEnvelopePosting.posting_type, BudgetEnvelopePosting.source_id).where(
            BudgetEnvelopePosting.source_type == "month_close",
            BudgetEnvelopePosting.posting_type.in_(["rollover_out", "rollover_in"]),
        )
    )
    out: set[str] = set()
    into: set[str] = set()
    for posting_type, source_id in result.tuples().all():
        category_id = source_id.split(":")[1]
        (out if posting_type == "rollover_out" else into).add(category_id)
    return out, into


async def test_a_carry_no_row_receives_is_not_posted_nor_counted(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The archived hobby and the put-aside house move have no April row and will get none: each
    closes on what it holds, nothing rolled out, and neither is in the totals."""
    await _march(db_session, aside_has_april=False)

    preview, closed = await _preview_and_close(client)

    assert closed["closed_count"] == 3
    assert closed["rolled_over_total"] == pytest.approx(400.0)
    assert preview["total_rollover_out"] == pytest.approx(closed["rolled_over_total"])
    for category_id, held in ((_ARCHIVED, 30.0), (_ASIDE, 60.0)):
        row = await _stored(db_session, "2026-03", category_id)
        assert row is not None and row.status == "closed"
        assert (row.rollover_out, row.closing_balance) == (pytest.approx(0.0), pytest.approx(held))
        assert await _stored(db_session, "2026-04", category_id) is None
    out, into = await _carries(db_session)
    assert out == into == {_SHOP}


async def test_a_put_aside_category_with_next_months_row_still_carries_into_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The house move has an April row: its 60 is posted out of March and into April, both."""
    await _march(db_session, aside_has_april=True)

    preview, closed = await _preview_and_close(client)

    assert closed["rolled_over_total"] == pytest.approx(460.0)
    assert preview["total_rollover_out"] == pytest.approx(closed["rolled_over_total"])
    april = await _stored(db_session, "2026-04", _ASIDE)
    assert april is not None and april.rollover_in == pytest.approx(60.0)
    out, into = await _carries(db_session)
    assert out == into == {_SHOP, _ASIDE}


async def test_a_reopen_takes_back_what_the_close_carried_and_nothing_more(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """R14's undo still round-trips: what comes back out of April is what the close reported."""
    await _march(db_session, aside_has_april=False)
    _, closed = await _preview_and_close(client)

    with time_machine.travel("2026-04-20 12:00:00", tick=False):
        reopened = await client.post(
            "/api/v1/budgets/envelopes/reopen-month", json={"month_key": "2026-03"}
        )

    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["rollback_total"] == pytest.approx(closed["rolled_over_total"])
    assert await _carries(db_session) == (set(), set())



# A BOARD CATEGORY WITHOUT A ROW IN A PAST NEXT MONTH (#2222, item 2). The close writes no row there
# (#1655), yet the carry is received: the board's walk opens that month at it, and a row the
# recording or a change writes there later takes it from the closed row
# (`test_a_surplus_carries_through_the_close.py`). Not posting it would make the close say "stays
# behind" while the board shows it carried.
_GYM = "cat_2222_gym"


async def test_a_carry_into_a_past_month_without_its_row_is_the_carry_the_board_shows(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The gym, budgeted at 50, holds its 50 in March and has no April row. Closed in June, April is
    past: the close carries the 50, and the board opens the gym's April at exactly that."""
    await _march(db_session, aside_has_april=False)
    db_session.add(Category(id=_GYM, name="Gym", monthly_budget=50.0))
    await db_session.flush()
    db_session.add(_row("2026-03", _GYM, 50.0, 0.0))
    await db_session.commit()

    with time_machine.travel("2026-06-20 12:00:00", tick=False):
        preview = await client.get(
            "/api/v1/budgets/envelopes/close-preview",
            params={"month_key": "2026-03", "carry_deficit": True},
        )
        closed = await client.post(
            "/api/v1/budgets/envelopes/close-month",
            json={"month_key": "2026-03", "carry_deficit": True},
        )
        april = await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-04"})
    assert preview.status_code == closed.status_code == april.status_code == 200

    gym = next(item for item in preview.json()["items"] if item["category_id"] == _GYM)
    assert gym["rollover_out"] == pytest.approx(50.0)
    assert closed.json()["rolled_over_total"] == pytest.approx(450.0)
    assert preview.json()["total_rollover_out"] == pytest.approx(closed.json()["rolled_over_total"])
    on_the_board = next(item for item in april.json()["items"] if item["category_id"] == _GYM)
    assert on_the_board["opening_balance"] == pytest.approx(gym["next_opening_balance"])
    assert await _stored(db_session, "2026-04", _GYM) is None
