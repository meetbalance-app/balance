"""The automatic month close, which until now had no test at all.

WHY IT HAD NONE, and it is not an oversight anybody could see: `_scheduled_envelope_close` is
reachable only through the FastAPI lifespan, and `conftest`'s client is a bare ASGITransport with
no lifespan — so nothing in the suite could ever have run it. Its three decisions were unpinned:
which month it closes, which carry choice it makes, and what it does with a refusal.

THE CARRY CHOICE IS THE ONE THAT MATTERED. It passed `carry_deficit=False` while the designer's
§10 marks that box *(aan)* and `budgets-close-footer.tsx` ticks it by default — so the same month
ended differently depending on whether a reader pressed the button or the clock did, and since the
close is automatic the machine's answer was the one that almost always applied.

The session factory is swapped for the test one: the function opens its OWN session from
`app.core.database`, which in a test process points at the developer's database.
"""

from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_envelopes


async def _one_red_envelope(db: AsyncSession, month: str) -> None:
    """One envelope, overspent, with rollover on — the case the carry choice is about.

    THE OVERSPEND IS A REAL TRANSACTION, not a `spent_amount` typed onto the row. `close_month`
    goes through `ensure_month_envelopes`, which folds the month's spend from transactions onto
    its open rows — so a hand-set `spent_amount` is overwritten and the envelope the close sees is
    a 200 surplus rather than a 150 deficit. The first version of this file did exactly that and
    passed a carry of +200 while claiming to measure a deficit.

    THE MONTH BEFORE IS MARKED RECORDED, as the recording leaves it once it has run, so the job
    records this month's plan before it closes it (#1643). On a database the recording has never
    run on it records nothing, and there would be no envelope to close.
    """
    for cat in (await db.execute(select(Category))).scalars().all():
        cat.monthly_budget = 0.0
    groceries = await db.get(Category, "cat_groceries")
    assert groceries is not None
    groceries.monthly_budget = 200.0
    groceries.rollover_enabled = True
    groceries.target_amount = None
    db.add(
        Account(
            id="acc_autoclose", iban="NL91ABNA0417164301", name="Auto-close test account",
            balance=0.0, currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    year, mon = (int(part) for part in month.split("-"))
    db.add(
        Transaction(
            id=f"txn_autoclose_{month}", account_id="acc_autoclose",
            booking_date=date(year, mon, 11), value_date=date(year, mon, 11),
            amount=-350.0, currency="EUR", category_id="cat_groceries",
        )
    )
    db.add(
        AppSetting(
            key=budget_envelopes.PLANS_RECORDED_KEY,
            value=budget_envelopes.shift_month_key(month, -1),
        )
    )
    await db.commit()


def _previous_month() -> str:
    from app.core.timezone import today_local

    return budget_envelopes.shift_month_key(
        budget_envelopes.month_key_for_date(today_local()), -1
    )


@pytest.mark.asyncio
async def test_it_closes_the_month_that_just_ended(
    db_session: AsyncSession, own_session: None
) -> None:
    """THE PREVIOUS MONTH, and with no month caught up by the recording that one alone (#1658). A
    month closed months late is not caught up but rewritten — foreign spend converts at today's
    rates and a category archived since is left out of it."""
    from app.main import _scheduled_envelope_close

    previous = _previous_month()
    await _one_red_envelope(db_session, previous)

    await _scheduled_envelope_close()

    db_session.expire_all()
    row = (
        await db_session.execute(
            select(BudgetEnvelope).where(BudgetEnvelope.month_key == previous)
        )
    ).scalars().one()
    assert row.status == "closed"


@pytest.mark.asyncio
async def test_it_carries_the_deficit_the_way_the_screen_says_it_will(
    db_session: AsyncSession, own_session: None
) -> None:
    """HER §10, and the case this test was written for. `Rode enveloppen op nul; het tekort komt
    uit oktober` — the red envelope ends at zero and the shortfall becomes a negative opening
    balance on the SAME envelope next month. Read the other way (the choice off), the envelope
    would keep its negative closing balance and next month's Ready to assign would pay."""
    from app.main import _scheduled_envelope_close

    previous = _previous_month()
    following = budget_envelopes.shift_month_key(previous, 1)
    await _one_red_envelope(db_session, previous)

    await _scheduled_envelope_close()

    db_session.expire_all()
    closed = (
        await db_session.execute(
            select(BudgetEnvelope).where(BudgetEnvelope.month_key == previous)
        )
    ).scalars().one()
    assert closed.closing_balance == pytest.approx(0.0), "the red envelope goes to zero"
    assert closed.rollover_out == pytest.approx(-150.0)

    carried = (
        await db_session.execute(
            select(BudgetEnvelope).where(BudgetEnvelope.month_key == following)
        )
    ).scalars().one()
    assert carried.opening_balance == pytest.approx(-150.0), "and the shortfall lands there"


@pytest.mark.asyncio
async def test_a_refusal_is_logged_and_not_raised(
    db_session: AsyncSession, own_session: None
) -> None:
    """It runs from the lifespan and from a cron, so a raise would take the startup down or kill
    the job. `close_month` refuses while an OLDER month is open — that is the commonest refusal and
    the one a reader can create."""
    from app.main import _scheduled_envelope_close

    previous = _previous_month()
    await _one_red_envelope(db_session, previous)
    # An older month, still open: the close must refuse rather than skip ahead.
    db_session.add(
        BudgetEnvelope(
            id="env_ancient", month_key="2019-01", category_id="cat_groceries",
            opening_balance=0.0, budgeted_amount=10.0, spent_amount=0.0,
            closing_balance=10.0, rollover_in=0.0, rollover_out=0.0, status="open",
        )
    )
    await db_session.commit()

    await _scheduled_envelope_close()  # must not raise

    db_session.expire_all()
    rows = (
        await db_session.execute(
            select(BudgetEnvelope).where(BudgetEnvelope.month_key == previous)
        )
    ).scalars().all()
    # Either the month was never materialised, or it was and is untouched — never half-closed.
    assert not any(r.status == "closed" for r in rows), (
        "the refusal has to leave the month alone"
    )
    ancient = await db_session.get(BudgetEnvelope, "env_ancient")
    assert ancient is not None and ancient.status == "open", (
        "and it must not have closed the old month instead"
    )


@pytest.mark.asyncio
async def test_running_it_twice_changes_nothing_the_second_time(
    db_session: AsyncSession, own_session: None
) -> None:
    """Two callers — the cron on the 1st and the catch-up at every startup — so a boot on the 1st
    runs it twice within a minute."""
    from app.main import _scheduled_envelope_close

    previous = _previous_month()
    following = budget_envelopes.shift_month_key(previous, 1)
    await _one_red_envelope(db_session, previous)

    await _scheduled_envelope_close()
    await _scheduled_envelope_close()

    db_session.expire_all()
    carried = (
        await db_session.execute(
            select(BudgetEnvelope).where(BudgetEnvelope.month_key == following)
        )
    ).scalars().one()
    # Twice the carry would read -300: the second run must find the month already closed.
    assert carried.opening_balance == pytest.approx(-150.0)


@pytest.mark.asyncio
async def test_a_month_nobody_budgeted_is_a_quiet_no_op(
    db_session: AsyncSession, own_session: None
) -> None:
    """Most installs have no envelopes at all, and this runs on every boot for all of them."""
    from app.main import _scheduled_envelope_close

    for cat in (await db_session.execute(select(Category))).scalars().all():
        cat.monthly_budget = 0.0
    await db_session.commit()

    await _scheduled_envelope_close()  # must not raise

    rows = (await db_session.execute(select(BudgetEnvelope))).scalars().all()
    assert all(r.status == "open" for r in rows) or not rows
