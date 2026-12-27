"""Correcting what an account holds moves Ready to assign, and leaves no trace in the ledger.

WHY THIS FILE EXISTS: a study said the wrong thing and this is what settled it. The budget study
of 9 September recorded "cash reconciliation" as a gap on the grounds that a counted balance never
reaches the budget. That was reasoned from the endpoint -- `POST /accounts/{id}/reconcile` refuses a
manual account, "a manual account's balance is the reader's own statement" -- and not measured.

Under the stock pool it is wrong. Ready to assign is `accounts_total - sum(available)`, and
`account_balances_in_base` reads manual accounts like any other. So stating a higher balance raises the
pool by exactly that much, with no endpoint and no transaction involved. The money DOES reach the
budget.

WHAT WAS ACTUALLY MISSING was narrower: the correction had no counterpart in the LEDGER. The money
was in the pool and in no month's income -- invisible to cashflow, to the reports and to the
transaction list -- so a reader who counted their cash tin and found fifty euro more saw Ready to
assign grow and could never answer "where did that come from".

BOTH HALVES ARE PINNED HERE because the repair had to keep the first and close the second, and one
that wrote a transaction WITHOUT knowing the first would count the same fifty euro twice: once in
the balance and once in the row. It does not: the pool reads `Account.balance`, and this row is not
summed into it.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import exact_figures, fx
from app.services.budget_envelopes import compute_ready_to_assign
from app.services.budget_rollover import derived_board

pytestmark = pytest.mark.asyncio

_MONTH = "2026-06"


async def _pool(db: AsyncSession, *, month_key: str = _MONTH) -> float:
    """Ready to assign for the month, through the same call the board makes, as a float."""
    base = await fx.get_base_currency(db)
    available = [
        row.available
        for row in (await derived_board(db, month_key=month_key)).values()
    ]
    zero = exact_figures.add([], base)
    assert zero is not None
    overspent = exact_figures.add(
        (zero - figure for figure in available if figure is not None and figure.amount < 0), base
    )
    assert overspent is not None
    answer = await compute_ready_to_assign(
        db,
        month_key,
        envelopes_total=exact_figures.add(available, base),
        overspent_total=overspent,
        envelope_count=len(available),
    )
    assert answer.amount is not None, "a withheld pool would make this test measure nothing"
    return float(answer.amount.amount)


async def _seed_a_cash_tin(db: AsyncSession) -> Account:
    """One manual account and an empty board, so the pool is the account and nothing else."""
    for category in (await db.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    account = Account(
        id="acc_tin", iban="NL91SPNRTIN00001", name="Cash tin",
        balance=100.0, currency="EUR", is_active=True, is_manual=True,
        is_own_account=True, balance_source="user",
    )
    db.add(account)
    await db.commit()
    return account


async def test_stating_a_higher_balance_raises_ready_to_assign(
    db_session: AsyncSession,
) -> None:
    """THE HALF THE STUDY GOT WRONG. No endpoint, no transaction: the pool is the complement of the
    envelopes against what the accounts hold, so what an account holds IS an input to it."""
    account = await _seed_a_cash_tin(db_session)
    before = await _pool(db_session)

    account.balance = 150.0
    await db_session.commit()

    assert await _pool(db_session) == pytest.approx(before + 50.0)

async def test_the_correction_still_writes_no_transaction(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """AND THE HALF THAT IS STILL OPEN. Fifty euro in the pool, nothing in the ledger.

    THIS IS A RECORD OF A DECISION, not of an oversight. A counter-entry was built here and taken
    back out the same day: it cannot be made neutral to the transfer matcher, and the module
    docstring above carries both measurements. When a repair does land -- most likely by surfacing
    the `AccountBalanceAdjustment` rows the app already keeps, rather than by forging a transaction
    -- this assertion is where it announces itself.
    """
    account = await _seed_a_cash_tin(db_session)

    response = await client.patch(
        f"/api/v1/accounts/{account.id}",
        json={"balance": 150.0, "balance_change_reason": "Counted the tin"},
    )
    assert response.status_code == 200, response.text

    rows = (
        await db_session.execute(
            select(Transaction).where(Transaction.account_id == account.id)
        )
    ).scalars().all()

    assert rows == [], "the restatement is audited on the account and nowhere in the ledger"
