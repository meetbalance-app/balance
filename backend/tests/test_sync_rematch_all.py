"""Tests for the /sync/rematch-all endpoint (item 4.2)."""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import CAT_INTERNAL
from app.core.timezone import today_local
from app.models.account import Account
from app.models.rule import Rule
from app.models.transaction import Transaction

IBAN_A = "NL00RMAA0000000001"
IBAN_B = "NL00RMAB0000000002"


@pytest.mark.asyncio
async def test_rematch_all_returns_counts(client: AsyncClient, db_session: AsyncSession) -> None:
    """Two own accounts with one transfer between them, and a payment one rule files. The matcher
    links the transfer's two legs as one pair; the re-sort after it then files three rows: the two
    legs as a transfer, and the payment under the rule's category. The counts are the endpoint's
    own answer: a test that asked only for two numbers at or above zero passed whatever they were
    (#1726)."""
    day = today_local()
    db_session.add_all([
        Account(id="acc_rm_a", iban=IBAN_A, name="Current RM", balance=900.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True),
        Account(id="acc_rm_b", iban=IBAN_B, name="Savings RM", balance=100.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True),
    ])
    await db_session.flush()
    db_session.add_all([
        Transaction(id="rm_out", account_id="acc_rm_a", booking_date=day, value_date=day,
                    amount=-100.0, currency="EUR", counterparty_iban=IBAN_B,
                    counterparty_name="Savings RM", is_internal_transfer=False),
        Transaction(id="rm_in", account_id="acc_rm_b", booking_date=day, value_date=day,
                    amount=100.0, currency="EUR", counterparty_iban=IBAN_A,
                    counterparty_name="Current RM", is_internal_transfer=False),
        Transaction(id="rm_shop", account_id="acc_rm_a", booking_date=day, value_date=day,
                    amount=-12.5, currency="EUR", counterparty_iban="NL00EXTERN0000003",
                    counterparty_name="Rematch Bakery", is_internal_transfer=False),
        Rule(pattern="rematch bakery", match_field="counterparty_name",
             category_id="cat_groceries", priority=5),
    ])
    await db_session.commit()

    resp = await client.post("/api/v1/sync/rematch-all")

    assert resp.status_code == 200
    assert resp.json() == {"matched": 1, "recategorized": 3}
    db_session.expire_all()
    filed = {
        tid: (row.is_internal_transfer, row.category_id)
        for tid in ("rm_out", "rm_in", "rm_shop")
        if (row := await db_session.get(Transaction, tid)) is not None
    }
    assert filed == {
        "rm_out": (True, CAT_INTERNAL),
        "rm_in": (True, CAT_INTERNAL),
        "rm_shop": (False, "cat_groceries"),
    }
