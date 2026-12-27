"""Taking a month close back (designer's §10, R14).

WHY THIS EXISTS, and it is not a convenience. R14 is "do it, and let it be taken back", and its
sequencing clause is the load-bearing half: the undo is built BEFORE the confirmation is removed.
Closing a month already had no confirmation dialog -- on the stated reasoning that it is reversible
until the first of the next month -- and nothing existed to reverse it with. That is the one
arrangement R14 forbids: an irreversible act with nothing in front of it.

WHAT IS WORTH ASSERTING is not that a reopen "works" but that it is EXACT. A close moves money into
the next month's opening balances; an undo that returns a figure a cent out, or that leaves one of
its three postings behind, is a second event rather than the absence of the first.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.models.category import Category
from app.models.transaction import Transaction


async def _seed(db: AsyncSession) -> None:
    """A month with something to carry: groceries budgeted, spent 100, rollover on.

    THE ENVELOPES ARE WRITTEN HERE rather than left to a GET to materialise. `ensure_month_envelopes`
    creates them lazily and the endpoint persists them with a BEST-EFFORT commit, so a test that
    reads its "before" state through a GET is measuring rows that exist only because that commit
    happened to succeed. `check_read_before_write.py` runs the suite with every best-effort commit
    skipped and caught exactly that: the before-snapshot came back empty and the comparison passed
    against nothing.
    """
    db.add(
        Account(
            id="acc_reopen", iban="NL91SPNREOPEN00001", name="Payment account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    groceries = await db.get(Category, "cat_groceries")
    assert groceries is not None
    groceries.rollover_enabled = True
    db.add(
        Transaction(
            id="txn_reopen_may", account_id="acc_reopen", booking_date=date(2026, 5, 15),
            value_date=date(2026, 5, 15), amount=-100.0, currency="EUR",
            category_id="cat_groceries",
        )
    )
    for month, budgeted, spent in (("2026-05", 480.0, 100.0), ("2026-06", 480.0, 0.0)):
        db.add(
            BudgetEnvelope(
                id=f"env_reopen_{month}",
                month_key=month,
                category_id="cat_groceries",
                opening_balance=0.0,
                budgeted_amount=budgeted,
                spent_amount=spent,
                closing_balance=budgeted - spent,
                rollover_in=0.0,
                rollover_out=0.0,
                status="open",
            )
        )
    await db.commit()


async def _row(db: AsyncSession, month: str, category: str) -> BudgetEnvelope | None:
    return (
        await db.execute(
            select(BudgetEnvelope).where(
                BudgetEnvelope.month_key == month, BudgetEnvelope.category_id == category
            )
        )
    ).scalar_one_or_none()


async def _snapshot(db: AsyncSession, month: str) -> dict[str, tuple]:
    rows = (
        await db.execute(select(BudgetEnvelope).where(BudgetEnvelope.month_key == month))
    ).scalars().all()
    return {
        r.category_id: (
            r.status,
            round(r.opening_balance, 2),
            round(r.budgeted_amount, 2),
            round(r.spent_amount, 2),
            round(r.rollover_in, 2),
            round(r.rollover_out, 2),
            round(r.closing_balance, 2),
        )
        for r in rows
    }


@pytest.mark.asyncio
async def test_closing_and_reopening_leaves_every_figure_where_it_was(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """THE ROUND TRIP IS THE WHOLE CLAIM. Both months are read before and after, field by field --
    an undo that returns a figure a cent out is a second event, not the absence of the first."""
    await _seed(db_session)
    db_session.expire_all()
    before_may = await _snapshot(db_session, "2026-05")
    before_june = await _snapshot(db_session, "2026-06")

    closed = await client.post(
        "/api/v1/budgets/envelopes/close-month",
        json={"month_key": "2026-05", "carry_deficit": False},
    )
    assert closed.status_code == 200, closed.text
    assert closed.json()["rolled_over_total"] > 0, "nothing carried — this would measure nothing"

    reopened = await client.post(
        "/api/v1/budgets/envelopes/reopen-month", json={"month_key": "2026-05"}
    )
    assert reopened.status_code == 200, reopened.text
    body = reopened.json()
    assert body["reopened_count"] > 0
    assert body["rollback_total"] == pytest.approx(closed.json()["rolled_over_total"])

    db_session.expire_all()
    after_may = await _snapshot(db_session, "2026-05")
    after_june = await _snapshot(db_session, "2026-06")

    # EVERY ROW THAT EXISTED IS WHERE IT WAS. The comparison is over the rows the month HAD, because
    # closing materialises an envelope for every other budgeted category on its way through the
    # preview -- those are new rows, not changed ones.
    assert {k: after_may[k] for k in before_may} == before_may
    assert {k: after_june[k] for k in before_june} == before_june
    # AND WHAT THE CLOSE MADE ALONG THE WAY IS OPEN AND CARRYING NOTHING, so a change cannot hide in
    # a row this comparison does not cover.
    for key, row in after_may.items():
        if key not in before_may:
            assert row[0] == "open" and row[5] == 0.0, f"{key} was left closed or carrying"


@pytest.mark.asyncio
async def test_the_close_leaves_no_posting_behind(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A TRUE UNDO, NOT A COMPENSATING ENTRY. The reader is saying the close never happened; a
    ledger holding both halves of that is a record of something else."""
    await _seed(db_session)
    await client.post(
        "/api/v1/budgets/envelopes/close-month",
        json={"month_key": "2026-05", "carry_deficit": False},
    )
    db_session.expire_all()
    after_close = (
        await db_session.execute(
            select(BudgetEnvelopePosting).where(BudgetEnvelopePosting.source_type == "month_close")
        )
    ).scalars().all()
    assert after_close, "the close wrote no postings — this would measure nothing"

    await client.post("/api/v1/budgets/envelopes/reopen-month", json={"month_key": "2026-05"})

    db_session.expire_all()
    left = (
        await db_session.execute(
            select(BudgetEnvelopePosting).where(BudgetEnvelopePosting.source_type == "month_close")
        )
    ).scalars().all()
    assert left == []


@pytest.mark.asyncio
async def test_a_hand_made_adjustment_survives_the_reopen(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The postings are removed BY SOURCE ID, which is what makes this the undo of one close rather
    than of whatever happens to look like one. A manual change carries `manual:<uuid>` and can
    never match."""
    await _seed(db_session)
    allocated = await client.post(
        "/api/v1/budgets/envelopes/allocate",
        json={"month_key": "2026-05", "category_id": "cat_groceries", "amount": 25.0},
    )
    assert allocated.status_code == 200, allocated.text
    await client.post(
        "/api/v1/budgets/envelopes/close-month",
        json={"month_key": "2026-05", "carry_deficit": False},
    )
    await client.post("/api/v1/budgets/envelopes/reopen-month", json={"month_key": "2026-05"})

    db_session.expire_all()
    manual = (
        await db_session.execute(
            select(BudgetEnvelopePosting).where(BudgetEnvelopePosting.source_type == "manual")
        )
    ).scalars().all()
    assert len(manual) == 1
    assert manual[0].amount == pytest.approx(25.0)


@pytest.mark.asyncio
async def test_a_month_whose_successor_is_closed_refuses_to_reopen(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """THE MIRROR OF THE CLOSE'S OWN ORDERING RULE. Once June is closed its opening balance has
    been rolled onward, so taking May's carry back out of it would change a figure July is built
    on. The close refuses while an OLDER month is open, for the same reason from the other side."""
    await _seed(db_session)
    for month in ("2026-05", "2026-06"):
        assert (
            await client.post(
                "/api/v1/budgets/envelopes/close-month",
                json={"month_key": month, "carry_deficit": False},
            )
        ).status_code == 200

    refused = await client.post(
        "/api/v1/budgets/envelopes/reopen-month", json={"month_key": "2026-05"}
    )

    assert refused.status_code == 422, refused.text
    assert "already closed" in refused.json()["detail"]
    # And May is still closed — a refusal that half-ran would be worse than one that refused.
    db_session.expire_all()
    may = await _row(db_session, "2026-05", "cat_groceries")
    assert may is not None and may.status == "closed"


@pytest.mark.asyncio
async def test_reopening_an_open_month_does_nothing_and_says_so(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Idempotence from the other end: pressing it twice, or on a month nobody closed, is not an
    error and is not a second undo."""
    await _seed(db_session)

    first = await client.post(
        "/api/v1/budgets/envelopes/reopen-month", json={"month_key": "2026-05"}
    )

    assert first.status_code == 200, first.text
    assert first.json()["reopened_count"] == 0
    assert first.json()["rollback_total"] == pytest.approx(0.0)
