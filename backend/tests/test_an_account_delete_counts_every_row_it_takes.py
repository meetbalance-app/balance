"""The two reads the delete question counts with hold every row the account's delete erases.

The Delete question of a hand-kept account (`account-card.tsx`, the phone's `mobile-settings.tsx`)
counted what goes with it as the plain list's total, and the delete it then sends (`force=true`)
cascades over every row of the account. The list leaves the transfers between your own accounts out
by default, and every hidden row, so "N transactions will be deleted. This cannot be undone." said
fewer than went, and no number at all when every row was a transfer. Found by the functional audit
of 13 November 2026. The question now counts with `rowsOnAccount` (`lib/account-row-count.ts`): the
listed rows with the transfers, plus the hidden ones; this holds the server's half of that sum.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio


async def test_the_listed_and_the_hidden_rows_are_what_the_delete_erases(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(
        Account(
            id="acc_pot",
            iban="NL00CASH0000000014",
            name="Pot",
            balance=300.0,
            currency="EUR",
            is_active=True,
            is_manual=True,
            manual_account_kind="savings",
        )
    )
    await db_session.flush()
    db_session.add_all(
        [
            Transaction(
                id="pot_gift",
                account_id="acc_pot",
                booking_date=date(2026, 9, 1),
                amount=50.0,
                currency="EUR",
                counterparty_name="Gran",
                is_internal_transfer=False,
            ),
            Transaction(
                id="pot_move",
                account_id="acc_pot",
                booking_date=date(2026, 9, 2),
                amount=250.0,
                currency="EUR",
                counterparty_name="To the pot",
                category_id="cat_internal",
                is_internal_transfer=True,
            ),
            Transaction(
                id="pot_copy",
                account_id="acc_pot",
                booking_date=date(2026, 9, 1),
                amount=50.0,
                currency="EUR",
                counterparty_name="Gran",
                is_internal_transfer=False,
                duplicate_of_id="pot_gift",
            ),
            Transaction(
                id="pot_hidden_move",
                account_id="acc_pot",
                booking_date=date(2026, 9, 3),
                amount=10.0,
                currency="EUR",
                counterparty_name="To the pot",
                category_id="cat_internal",
                is_internal_transfer=True,
                duplicate_of_id="pot_move",
            ),
        ]
    )
    await db_session.commit()

    listed = (
        await client.get(
            "/api/v1/transactions",
            params={
                "account_ids": "acc_pot",
                "exclude_internal": "false",
                "page_size": 1,
            },
        )
    ).json()["total"]
    hidden = (
        await client.get(
            "/api/v1/transactions",
            params={
                "account_ids": "acc_pot",
                "merged_only": "true",
                "exclude_internal": "false",
                "page_size": 1,
            },
        )
    ).json()["total"]

    deleted = await client.delete("/api/v1/accounts/acc_pot", params={"force": "true"})
    assert deleted.status_code == 204, deleted.text
    db_session.expire_all()
    left = await db_session.scalar(
        select(func.count()).select_from(Transaction).where(Transaction.account_id == "acc_pot")
    )

    assert (listed, hidden) == (2, 2)
    assert listed + hidden == 4 - int(left or 0) == 4
