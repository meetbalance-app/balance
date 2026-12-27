"""An envelope figure stored as an infinity before #1624 refused one breaks no write (#3017).

Such a figure has no exact twin, and `_column` refuses it. Three writes read one and did not
catch it: a category's budget change compared every open month with the old default (a 500), the
first change in the month after a legacy close opened the new row at that carry, and a reopen of
that close took the carry back. Now a figure that is no amount equals no default, so its month is
left as it is; the new row is refused with a message that names the way out; and the reopen takes
back what it can state, refusing only where a later row took the carry, before anything changes.
None of them reads the infinity as a zero.
"""

from __future__ import annotations

import math

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.models.category import Category
from app.services import budget_envelopes

pytestmark = pytest.mark.asyncio

_NOW = "2026-08-20 12:00:00"
_JUL, _AUG, _SEP = "2026-07", "2026-08", "2026-09"
_CAT = "cat_3017_food"


def _row(month: str, budgeted: float, *, status: str = "open") -> BudgetEnvelope:
    return BudgetEnvelope(
        id=f"env_3017_{month}", month_key=month, category_id=_CAT, opening_balance=0.0,
        budgeted_amount=budgeted, spent_amount=0.0, rollover_in=0.0, rollover_out=0.0,
        closing_balance=budgeted, status=status,
    )


async def _seed(db: AsyncSession, *rows: BudgetEnvelope, budget: float = 100.0) -> None:
    db.add(Category(id=_CAT, name="Food 3017", color="#71717a", monthly_budget=budget))
    await db.flush()
    db.add_all(rows)
    await db.commit()


async def _make_infinite(db: AsyncSession, month: str, name: str) -> None:
    """Store an infinity the way a row before #1624 holds one: the trigger writes it no twin."""
    await db.execute(
        update(BudgetEnvelope).where(BudgetEnvelope.id == f"env_3017_{month}").values({name: math.inf})
    )
    await db.commit()
    twin = getattr(BudgetEnvelope, f"{name}_minor")
    assert (await db.execute(select(twin).where(BudgetEnvelope.id == f"env_3017_{month}"))).scalar_one() is None


async def _envelope(db: AsyncSession, month: str) -> BudgetEnvelope | None:
    """The row as the database holds it now, twins included."""
    envelope = (
        await db.execute(
            select(BudgetEnvelope).where(BudgetEnvelope.month_key == month, BudgetEnvelope.category_id == _CAT)
        )
    ).scalar_one_or_none()
    if envelope is not None:
        await db.refresh(envelope)
    return envelope


@time_machine.travel(_NOW, tick=False)
async def test_a_budget_change_leaves_a_month_whose_figure_is_no_amount(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The PATCH answered a 500. A figure that is no amount is not the old default: its month is
    left as it stands, and a month that does follow the old default still takes the new one."""
    await _seed(db_session, _row(_AUG, 480.0), _row(_SEP, 480.0), budget=480.0)
    await _make_infinite(db_session, _AUG, "budgeted_amount")

    patched = await client.patch(f"/api/v1/categories/{_CAT}", json={"monthly_budget": 600})

    assert patched.status_code == 200, patched.text
    august, september = await _envelope(db_session, _AUG), await _envelope(db_session, _SEP)
    assert august is not None and september is not None
    assert august.budgeted_amount == math.inf and august.budgeted_amount_minor is None
    assert september.budgeted_amount_minor == 60000


@time_machine.travel(_NOW, tick=False)
async def test_a_change_after_a_legacy_close_is_refused_by_name_and_the_reopen_clears_the_way(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The first change in August opened its row at July's carry, an infinity, and raised. It is
    refused with a 422 that names the way out, writes no row, and reopening July -- which has no
    later row to take the carry from -- opens it, after which the change applies."""
    await _seed(db_session, _row(_JUL, 100.0, status="closed"))
    await _make_infinite(db_session, _JUL, "rollover_out")
    change = {"month_key": _AUG, "category_id": _CAT, "amount": 25}

    refused = await client.post("/api/v1/budgets/envelopes/allocate", json=change)

    assert refused.status_code == 422, refused.text
    assert f"Reopen {_JUL} and close it again" in refused.json()["detail"], refused.text
    assert await _envelope(db_session, _AUG) is None

    reopened = await client.post("/api/v1/budgets/envelopes/reopen-month", json={"month_key": _JUL})

    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["reopened_count"] == 1
    assert reopened.json()["rollback_total"] == 0
    july = await _envelope(db_session, _JUL)
    assert july is not None and july.status == "open" and july.rollover_out_minor == 0

    applied = await client.post("/api/v1/budgets/envelopes/allocate", json=change)

    assert applied.status_code == 200, applied.text
    august = await _envelope(db_session, _AUG)
    assert august is not None and august.rollover_in_minor == 0


@time_machine.travel(_NOW, tick=False)
@pytest.mark.parametrize("took", ["carry_in", "posting"])
async def test_a_reopen_refuses_a_carry_that_is_no_amount_when_a_later_row_took_it(
    client: AsyncClient, db_session: AsyncSession, took: str
) -> None:
    """A carry that is no amount cannot be taken back out of the row that took it -- one whose
    carry-in is no amount either, or that holds the close's carry posting: the reopen says so with
    a 422 and changes nothing, so July stays closed and August as it was."""
    await _seed(db_session, _row(_JUL, 100.0, status="closed"), _row(_AUG, 100.0))
    await _make_infinite(db_session, _JUL, "rollover_out")
    if took == "carry_in":
        await _make_infinite(db_session, _AUG, "rollover_in")
    else:
        db_session.add(
            BudgetEnvelopePosting(
                id="post_3020_carry", envelope_id=f"env_3017_{_AUG}", posting_type="rollover_in",
                amount=1.0, source_type="system", source_id=f"{_JUL}:{_CAT}:rollover_in:{_AUG}",
            )
        )
        await db_session.commit()

    refused = await client.post("/api/v1/budgets/envelopes/reopen-month", json={"month_key": _JUL})

    assert refused.status_code == 422, refused.text
    assert "cannot be taken back out exactly" in refused.json()["detail"], refused.text
    july, august = await _envelope(db_session, _JUL), await _envelope(db_session, _AUG)
    assert july is not None and july.status == "closed" and july.rollover_out == math.inf
    assert august is not None and august.opening_balance_minor == 0 and august.closing_balance_minor == 10000


@time_machine.travel(_NOW, tick=False)
async def test_the_recording_after_a_legacy_close_leaves_the_carry_to_the_reopen(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The month's recording opened August without July's carry, which is no amount, and the
    reopen of July then refused for good (#3020). August still records its plan, holds no carry
    posting, and every other category records as before; the reopen opens July, and July's next
    close carries a real amount into August."""
    other = "cat_3020_rent"
    await _seed(db_session, _row(_JUL, 100.0, status="closed"))
    db_session.add(Category(id=other, name="Rent 3020", color="#71717a", monthly_budget=50.0))
    await db_session.flush()
    db_session.add(
        BudgetEnvelope(
            id="env_3020_rent_jul", month_key=_JUL, category_id=other, opening_balance=0.0,
            budgeted_amount=50.0, spent_amount=0.0, rollover_in=0.0, rollover_out=50.0,
            closing_balance=0.0, status="closed",
        )
    )
    await db_session.commit()
    await _make_infinite(db_session, _JUL, "rollover_out")

    await budget_envelopes.record_month_plan(db_session, _AUG)
    await db_session.commit()

    august = await _envelope(db_session, _AUG)
    assert august is not None and august.budgeted_amount_minor == 10000 and august.rollover_in_minor == 0
    rent = (
        await db_session.execute(
            select(BudgetEnvelope).where(BudgetEnvelope.month_key == _AUG, BudgetEnvelope.category_id == other)
        )
    ).scalar_one()
    assert rent.rollover_in_minor == 5000 and rent.budgeted_amount_minor == 5000

    reopened = await client.post("/api/v1/budgets/envelopes/reopen-month", json={"month_key": _JUL})

    assert reopened.status_code == 200, reopened.text
    rent_after = (
        await db_session.execute(
            select(BudgetEnvelope).where(BudgetEnvelope.month_key == _AUG, BudgetEnvelope.category_id == other)
        )
    ).scalar_one()
    await db_session.refresh(rent_after)
    assert rent_after.rollover_in_minor == 0
    await budget_envelopes.close_month(db_session, month_key=_JUL, carry_deficit=True)
    await db_session.commit()
    august = await _envelope(db_session, _AUG)
    assert august is not None and august.rollover_in_minor == 10000 and august.closing_balance_minor == 20000


@time_machine.travel(_NOW, tick=False)
async def test_a_reopen_passes_over_a_row_written_at_a_zero_carry(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A row the recording wrote at a zero carry before #3020 took nothing: no carry posting, a
    carry-in of zero. The reopen opens July and leaves August as it is, and July's next close
    carries into it."""
    await _seed(db_session, _row(_JUL, 100.0, status="closed"), _row(_AUG, 100.0))
    await _make_infinite(db_session, _JUL, "rollover_out")

    reopened = await client.post("/api/v1/budgets/envelopes/reopen-month", json={"month_key": _JUL})

    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["reopened_count"] == 1
    assert reopened.json()["rollback_total"] == 0
    july, august = await _envelope(db_session, _JUL), await _envelope(db_session, _AUG)
    assert july is not None and july.status == "open" and july.rollover_out_minor == 0
    assert august is not None and august.rollover_in_minor == 0 and august.closing_balance_minor == 10000

    closed = await budget_envelopes.close_month(db_session, month_key=_JUL, carry_deficit=True)
    await db_session.commit()

    assert closed.closed_count == 1
    august = await _envelope(db_session, _AUG)
    assert august is not None and august.rollover_in_minor == 10000 and august.closing_balance_minor == 20000
