"""Two closes of one month cannot both post (#2186, item 1.8).

A close's postings carry no unique source id, so two closes that both found a row open each wrote
a `close` posting and a carry for it. Two guards stand in the way:

  ONE LOCK IN THE PROCESS: every in-process close and reopen -- the scheduled close and the two
  routes -- takes `budget_envelopes.MONTH_CLOSE_LOCK`, so the second waits, finds the month closed
  and posts nothing.
  A CONDITIONAL STATUS CHANGE for another process, the command-line script: the close changes only
  a row still open, and refuses when fewer rows change than its preview holds, so the loser rolls
  back instead of posting a second time.

Every figure is made up.
"""

from __future__ import annotations

import asyncio

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.services import budget_envelopes
from tests import month_close_kinds as kinds

pytestmark = pytest.mark.asyncio


async def _postings_per_source(db: AsyncSession) -> dict[str, int]:
    """How many postings each close source id of `MONTH` holds."""
    result = await db.execute(
        select(BudgetEnvelopePosting.source_id, func.count())
        .where(BudgetEnvelopePosting.source_id.like(f"{kinds.MONTH}:%"))
        .where(BudgetEnvelopePosting.source_type == "month_close")
        .group_by(BudgetEnvelopePosting.source_id)
    )
    return {str(source_id): int(count) for source_id, count in result.all()}


async def test_a_row_another_close_took_between_preview_and_write_refuses_the_close(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Another process closes the parent's row after this close read it open, as the script on the
    command line would: the row is closed in the database and carries that close's posting, while
    this session still holds it open. The close refuses, and posts nothing of its own for it."""
    real = budget_envelopes.preview_month_close
    parent_row = f"env_2186_{kinds.PARENT}_{kinds.MONTH}"
    # The row as this session read it, open: held, so the close's own read finds it as it was.
    held: list[BudgetEnvelope | None] = []

    async def preview(
        db: AsyncSession, *, month_key: str, carry_deficit: bool
    ) -> budget_envelopes.ClosePreview:
        read = await real(db, month_key=month_key, carry_deficit=carry_deficit)
        held.append(await db.get(BudgetEnvelope, parent_row))
        # Then the other close commits: its status and its own close posting.
        await db.execute(
            text("UPDATE budget_envelopes SET status = 'closed' WHERE id = :id"), {"id": parent_row}
        )
        await db.execute(
            text(
                "INSERT INTO budget_envelope_postings "
                "(id, envelope_id, posting_type, amount, source_type, source_id, notes) "
                "VALUES ('envp_2186_other', :id, 'close', 0, 'month_close', :source, 'Month closed.')"
            ),
            {"id": parent_row, "source": f"{kinds.MONTH}:{kinds.PARENT}:close"},
        )
        return read

    with time_machine.travel(kinds.TODAY, tick=False):
        await kinds.board_ledger(db_session)
        await kinds.kind_a(db_session)
        monkeypatch.setattr(budget_envelopes, "preview_month_close", preview)

        with pytest.raises(budget_envelopes.MonthCloseRefused) as refused:
            await budget_envelopes.close_month(db_session, month_key=kinds.MONTH, carry_deficit=True)
        await db_session.flush()

        assert refused.value.reason == "left_open"
        assert refused.value.count == 1
        assert await _postings_per_source(db_session) == {f"{kinds.MONTH}:{kinds.PARENT}:close": 1}


async def test_two_closes_at_once_post_once(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two `POST /envelopes/close-month` for one month at the same moment, each pausing after its
    preview so the other could read the rows open too. The lock lets one close the month; the
    other finds it closed, closes nothing and posts nothing. One set of postings."""
    # A lock of its own: one that waited here would be bound to this test's event loop.
    monkeypatch.setattr(budget_envelopes, "MONTH_CLOSE_LOCK", asyncio.Lock(), raising=False)
    real = budget_envelopes.preview_month_close

    async def slow_preview(
        db: AsyncSession, *, month_key: str, carry_deficit: bool
    ) -> budget_envelopes.ClosePreview:
        read = await real(db, month_key=month_key, carry_deficit=carry_deficit)
        await asyncio.sleep(0.05)
        return read

    async def close() -> dict:
        response = await client.post(
            "/api/v1/budgets/envelopes/close-month",
            json={"month_key": kinds.MONTH, "carry_deficit": True},
        )
        assert response.status_code == 200, response.text
        return response.json()

    with time_machine.travel(kinds.TODAY, tick=False):
        await kinds.board_ledger(db_session)
        await kinds.kind_a(db_session)
        monkeypatch.setattr(budget_envelopes, "preview_month_close", slow_preview)

        first, second = await asyncio.gather(close(), close())

        # The second counts the parent's row as closed already; a closed row off the board is no
        # item of a preview, so the two children are not counted again.
        assert sorted((r["closed_count"], r["already_closed_count"]) for r in (first, second)) == [
            (0, 1),
            (3, 0),
        ]
        postings = await _postings_per_source(db_session)
        assert set(postings.values()) == {1}
        assert f"{kinds.MONTH}:{kinds.PARENT}:rollover_out" in postings
        closed = (
            await db_session.execute(
                select(func.count())
                .select_from(BudgetEnvelope)
                .where(BudgetEnvelope.month_key == kinds.MONTH, BudgetEnvelope.status == "closed")
            )
        ).scalar_one()
        assert closed == 3
