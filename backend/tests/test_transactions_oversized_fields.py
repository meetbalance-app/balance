"""A stored value wider than its column must never 500 a listing page.

SQLite does not enforce VARCHAR(n): sync/import can persist a counterparty IBAN or
description longer than the column width, and re-applying the write-side max_length on
the read model turned that single row into a 500 for every page it appeared on (the
symptom: filtering on one category failed while a two-category filter that pushed the
row onto page 2 succeeded).
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.schemas.transaction import TransactionRead


@pytest.fixture
async def _account(db_session: AsyncSession) -> Account:
    account = Account(
        id="acc_oversized_fields",
        iban="NL90ABNA0123456799",
        name="Oversized Fields",
        balance=1000.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
    )
    db_session.add(account)
    await db_session.flush()
    return account


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("description", "D" * 700),          # column is String(500)
        ("counterparty_name", "N" * 400),    # String(255)
        ("counterparty_iban", "I" * 60),     # String(34)
        ("currency", "EURO"),                # String(3)
    ],
)
async def test_list_transactions_survives_oversized_stored_value(
    client: AsyncClient,
    db_session: AsyncSession,
    _account: Account,
    field: str,
    value: str,
) -> None:
    txn = Transaction(
        id=f"imp_stmt_oversized_{field}",
        account_id=_account.id,
        booking_date=date(2026, 6, 15),
        amount=-12.34,
        currency="EUR",
        counterparty_name="Oversized",
        description="Oversized",
        category_id="cat_uncategorized",
        is_manual_override=False,
        is_internal_transfer=False,
    )
    setattr(txn, field, value)
    db_session.add(txn)
    await db_session.commit()

    response = await client.get(
        "/api/v1/transactions",
        params={"category_ids": "cat_uncategorized", "exclude_internal": "false"},
    )

    assert response.status_code == 200, response.text
    items = response.json()["items"]
    stored = next(item for item in items if item["id"] == txn.id)
    assert stored[field] == value  # reported as stored, not rejected or truncated


@pytest.mark.asyncio
async def test_transaction_read_accepts_oversized_stored_row(
    db_session: AsyncSession,
    _account: Account,
) -> None:
    """The read model itself must not re-impose the write-side caps."""
    txn = Transaction(
        id="imp_stmt_oversized_model",
        account_id=_account.id,
        booking_date=date(2026, 6, 15),
        amount=-12.34,
        currency="EURO",
        counterparty_name="N" * 400,
        counterparty_iban="I" * 60,
        description="D" * 700,
        category_id="cat_uncategorized",
        is_manual_override=False,
        is_internal_transfer=False,
    )
    db_session.add(txn)
    await db_session.flush()

    read = TransactionRead.model_validate(txn)

    assert len(read.description or "") == 700
    assert len(read.counterparty_name or "") == 400
    assert len(read.counterparty_iban or "") == 60
    assert read.currency == "EURO"
