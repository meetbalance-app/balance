"""The reconcile WRITE is for linked accounts (#627, rule B, 4 September 2026).

On a hand-kept account the stored balance is the reader's own statement, and the derived figure
sums every row with no `balance_as_of` bound: applying it threw the reader's anchor away and wrote
a figure nobody stated. Only the screen hid the panel; the API did not. The comparison stays
readable — a difference is worth seeing — and the write is refused.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction


async def _manual_account_with_rows(db: AsyncSession) -> Account:
    account = Account(
        id="acc_manual_rec",
        iban="NL01MANU0000000001",
        name="Spaarpot",
        balance=200.0,
        balance_source="user",
        balance_as_of=date(2026, 5, 1),
        currency="EUR",
        is_active=True,
        is_manual=True,
        is_own_account=True,
    )
    db.add(account)
    await db.flush()
    for tid, amount in (("t_rec_1", -25.0), ("t_rec_2", 100.0)):
        db.add(
            Transaction(
                id=tid,
                account_id=account.id,
                booking_date=date(2026, 5, 10),
                value_date=date(2026, 5, 10),
                amount=amount,
                currency="EUR",
                description="row",
            )
        )
    await db.commit()
    return account


@pytest.mark.asyncio
async def test_the_comparison_stays_readable_on_a_manual_account(client: AsyncClient, db_session: AsyncSession) -> None:
    await _manual_account_with_rows(db_session)
    check = await client.get("/api/v1/accounts/acc_manual_rec/reconcile")
    assert check.status_code == 200, check.text
    body = check.json()
    assert body["stored_balance"] == 200.0
    assert body["derived_balance"] == 75.0
    assert body["difference"] == 125.0


@pytest.mark.asyncio
async def test_the_write_is_refused_on_a_manual_account_and_the_statement_stands(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _manual_account_with_rows(db_session)
    applied = await client.post("/api/v1/accounts/acc_manual_rec/reconcile")
    assert applied.status_code == 409, applied.text
    assert "reader's own statement" in applied.json()["detail"]

    await db_session.refresh(await db_session.get(Account, "acc_manual_rec"))
    stored = await db_session.get(Account, "acc_manual_rec")
    assert stored is not None
    assert stored.balance == 200.0
    assert stored.balance_source == "user"
    assert stored.balance_as_of == date(2026, 5, 1)
