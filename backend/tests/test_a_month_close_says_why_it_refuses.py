"""A month close that does not close its month fails, and says why (#2186, items 1.4 to 1.6).

The close used to return normally whatever it left: a month half closed was logged by the
scheduled close as `closed=N`, which reads as success, and every later month then refused behind
it. What has to hold now:

  A CLOSE THAT LEAVES A ROW OPEN FAILS (1.4): it counts the month's open rows after it wrote and
  raises when any remain, so nothing of it is kept -- not by the route (a 422), not by the
  scheduled close -- and the month is still the oldest open one.
  EVERY REFUSAL CARRIES ITS REASON (1.5): `not_ended`, `older_open`, `no_rate` or `left_open`, with
  the blocking month, the currency codes or the count of rows, in the words it always had.
  ONE ANSWER TO WHICH CURRENCIES A MONTH SPENDS (1.6): the foreign codes, and those without a rate.

Every figure is made up.
"""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import date

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.models.transaction import Transaction
from app.services import budget_envelopes
from tests import month_close_kinds as kinds

pytestmark = pytest.mark.asyncio


def _dropping(monkeypatch: pytest.MonkeyPatch, category_id: str) -> None:
    """Make the close's preview leave out ``category_id``'s row: a close that does not reach it."""
    real = budget_envelopes.preview_month_close

    async def preview(
        db: AsyncSession, *, month_key: str, carry_deficit: bool
    ) -> budget_envelopes.ClosePreview:
        full = await real(db, month_key=month_key, carry_deficit=carry_deficit)
        return replace(full, items=[i for i in full.items if i.category_id != category_id])

    monkeypatch.setattr(budget_envelopes, "preview_month_close", preview)


async def _close_postings(db: AsyncSession, month: str) -> int:
    result = await db.execute(
        select(func.count())
        .select_from(BudgetEnvelopePosting)
        .join(BudgetEnvelope, BudgetEnvelope.id == BudgetEnvelopePosting.envelope_id)
        .where(BudgetEnvelope.month_key == month, BudgetEnvelopePosting.posting_type == "close")
    )
    return int(result.scalar_one())


def _spend(txn_id: str, day: date, currency: str, category_id: str = kinds.PARENT) -> Transaction:
    return Transaction(
        id=txn_id, account_id=kinds.ACCOUNT, booking_date=day, value_date=day, amount=-40.0,
        currency=currency, category_id=category_id, counterparty_name="Market",
        is_internal_transfer=False,
    )


async def _a_month_with_a_row_out_of_reach(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The board ledger with a kind-B row in `MONTH` that the close's preview leaves out."""
    await kinds.board_ledger(db)
    await kinds.kind_b(db)
    _dropping(monkeypatch, kinds.GIFTS)


async def test_a_close_that_leaves_a_row_open_raises(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """1.4 and 1.5: the close writes the rows it reaches, counts what is still open, and raises
    `left_open` with the count; rolled back, the month is still the oldest open one."""
    with time_machine.travel(kinds.TODAY, tick=False):
        await _a_month_with_a_row_out_of_reach(db_session, monkeypatch)

        with pytest.raises(budget_envelopes.MonthCloseRefused) as refused:
            await budget_envelopes.close_month(db_session, month_key=kinds.MONTH, carry_deficit=True)
        await db_session.rollback()

        assert refused.value.reason == "left_open"
        assert refused.value.count == 1
        assert str(refused.value) == "its close leaves 1 row(s) open that it does not reach"
        assert await budget_envelopes.oldest_open_month(db_session) == kinds.MONTH
        assert await _close_postings(db_session, kinds.MONTH) == 0


async def test_the_route_refuses_such_a_close_and_keeps_nothing_of_it(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """1.4: `POST /envelopes/close-month` answers 422 and rolls back, so the board row it did close
    is open again and no close posting stands."""
    with time_machine.travel(kinds.TODAY, tick=False):
        await _a_month_with_a_row_out_of_reach(db_session, monkeypatch)

        response = await client.post(
            "/api/v1/budgets/envelopes/close-month",
            json={"month_key": kinds.MONTH, "carry_deficit": True},
        )

        assert response.status_code == 422, response.text
        assert response.json()["detail"] == "its close leaves 1 row(s) open that it does not reach"
        assert await kinds.open_rows(db_session, kinds.MONTH) == sorted([kinds.GIFTS, kinds.PARENT])
        assert await _close_postings(db_session, kinds.MONTH) == 0
        assert await budget_envelopes.oldest_open_month(db_session) == kinds.MONTH


async def test_the_scheduled_close_keeps_nothing_of_such_a_close_and_says_it_failed(
    db_session: AsyncSession,
    own_session: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """1.4: the close nobody presses rolls such a month back instead of logging `closed=N`."""
    from app.main import _scheduled_envelope_close

    with time_machine.travel(kinds.TODAY, tick=False):
        await _a_month_with_a_row_out_of_reach(db_session, monkeypatch)

        with caplog.at_level(logging.INFO, logger="app.main"):
            await _scheduled_envelope_close()

        assert await kinds.open_rows(db_session, kinds.MONTH) == sorted([kinds.GIFTS, kinds.PARENT])
        assert await _close_postings(db_session, kinds.MONTH) == 0
    assert "closed=" not in caplog.text
    assert "Envelope auto-close failed" in caplog.text


async def test_a_month_still_running_refuses_as_not_ended(db_session: AsyncSession) -> None:
    """1.5: `not_ended`, naming the month, in the words of #1978."""
    with time_machine.travel(kinds.TODAY, tick=False):
        await kinds.board_ledger(db_session)

        with pytest.raises(budget_envelopes.MonthCloseRefused) as refused:
            await budget_envelopes.close_month(db_session, month_key=kinds.NEXT, carry_deficit=True)

    assert (refused.value.reason, refused.value.month) == ("not_ended", kinds.NEXT)
    assert str(refused.value) == "2026-10 has not ended yet; a month closes once it is over"


async def test_an_older_open_month_refuses_as_older_open(db_session: AsyncSession) -> None:
    """1.5: `older_open`, naming the month that blocks, in the words it always had."""
    with time_machine.travel(kinds.TODAY, tick=False):
        await kinds.board_ledger(db_session)
        august = await kinds.stored(db_session, "2026-08", kinds.PARENT)
        assert august is not None
        august.status = "open"
        await db_session.commit()

        with pytest.raises(budget_envelopes.MonthCloseRefused) as refused:
            await budget_envelopes.close_month(db_session, month_key=kinds.MONTH, carry_deficit=True)

    assert (refused.value.reason, refused.value.month) == ("older_open", "2026-08")
    assert str(refused.value) == (
        "2026-08 is still open; close it first — closing 2026-09 now would credit its rollover to "
        "a month that no longer accepts it"
    )


async def test_a_spend_without_a_rate_refuses_as_no_rate(db_session: AsyncSession) -> None:
    """1.5: `no_rate`, with the codes that have none, in the words of #166."""
    with time_machine.travel(kinds.TODAY, tick=False):
        await kinds.board_ledger(db_session)
        db_session.add(_spend("txn_2186_aed", date(2026, 9, 18), "AED"))
        await db_session.commit()

        with pytest.raises(budget_envelopes.MonthCloseRefused) as refused:
            await budget_envelopes.close_month(db_session, month_key=kinds.MONTH, carry_deficit=True)

    assert (refused.value.reason, refused.value.currencies) == ("no_rate", ("AED",))
    assert str(refused.value) == (
        "No rate from AED into EUR; month not closed — closing would carry a 1:1 estimate into "
        "next month's opening balance"
    )


async def test_a_month_names_the_foreign_codes_it_spends_and_those_without_a_rate(
    db_session: AsyncSession,
) -> None:
    """1.6: the board ledger spends euros (the base) and dollars (a rate) in `MONTH`; a dirham and
    a franc are added without one, and a pound without one in the month before. The month's
    foreign codes are the dollar, the dirham and the franc; the dirham and the franc have no rate."""
    with time_machine.travel(kinds.TODAY, tick=False):
        await kinds.board_ledger(db_session)
        db_session.add(_spend("txn_2186_aed", date(2026, 9, 18), "AED"))
        db_session.add(_spend("txn_2186_chf", date(2026, 9, 19), "chf", category_id=kinds.PARENT))
        db_session.add(_spend("txn_2186_gbp", date(2026, 8, 19), "GBP"))
        await db_session.commit()

        spend = await budget_envelopes.month_spend_currencies(db_session, kinds.MONTH)

    assert spend.foreign == ("AED", "CHF", "USD")
    assert spend.without_rate == ("AED", "CHF")
