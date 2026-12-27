"""A hand-typed row on an account deleted while the request ran is a 404, not a 500 (#2167, item 7).

`create_manual_transaction` reads the account once, moves its balance and commits. When the account
is deleted between the two, the balance's UPDATE matches no row and the commit raises
`StaleDataError`, which nothing caught: the reader got a 500 for an account that is simply gone.
The test keeps the account in the session's identity map, so the route's lookup finds it without
asking the database, and deletes its row underneath, the race the issue describes.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account

pytestmark = pytest.mark.asyncio


async def _gone_under_the_lookup(db: AsyncSession) -> Account:
    """An account the session still holds, whose row is no longer there. The caller keeps the
    object: the identity map holds it only while something else does."""
    account = Account(
        id="acc_gone_2167", iban="MANUAL-GONE-2167", name="Contant", balance=100.0,
        currency="EUR", is_active=True, is_manual=True, is_own_account=True,
    )
    db.add(account)
    await db.commit()
    await db.execute(text("DELETE FROM accounts WHERE id = 'acc_gone_2167'"))
    await db.commit()
    assert db.identity_map.get(db.identity_key(Account, "acc_gone_2167")) is account
    return account


@pytest.mark.parametrize(
    "category",
    [pytest.param({"category_id": "cat_groceries"}, id="filed-by-the-reader"),
     pytest.param({}, id="filed-by-the-engine")],
)
async def test_a_row_on_an_account_deleted_mid_request_is_a_404(
    client: AsyncClient, db_session: AsyncSession, category: dict[str, str]
) -> None:
    held = await _gone_under_the_lookup(db_session)

    resp = await client.post(
        "/api/v1/transactions/manual",
        json={"account_id": "acc_gone_2167", "booking_date": "2026-09-12", "amount": -25.0,
              "description": "Markt", "counterparty_name": "Groenteman", **category},
    )

    # Before: a 500, the StaleDataError of the balance's UPDATE.
    assert resp.status_code == 404, resp.text
    assert resp.json()["detail"] == "Account not found."
    rows = await db_session.execute(text("SELECT count(*) FROM transactions WHERE account_id = 'acc_gone_2167'"))
    assert rows.scalar_one() == 0
    assert held is not None
