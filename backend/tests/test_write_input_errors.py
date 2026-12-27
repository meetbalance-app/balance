"""Input the database rejects must come back as a client error, not a 500.

Found by fuzzing every write operation: an unknown foreign key, a duplicate unique value, a
NULL into a NOT NULL column and an integer past the driver's range all reached the driver
and surfaced as unhandled exceptions.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account


@pytest.mark.asyncio
async def test_rule_with_unknown_category_is_client_error(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/rules",
        json={"pattern": "x", "match_field": "description", "category_id": "does_not_exist"},
    )

    assert response.status_code < 500, response.text
    assert response.json()["error"]["code"]


@pytest.mark.asyncio
async def test_transaction_patch_with_unknown_category_is_client_error(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """This one arrives wrapped in an ExceptionGroup — the failed commit plus the error the
    session teardown then raises — so no typed handler matched it."""
    from datetime import date

    from app.models.transaction import Transaction

    account = Account(
        id="acc_patch_fk", iban="NL90ABNA0123456766", name="Cash", balance=100.0,
        currency="EUR", is_active=True, is_manual=True,
    )
    db_session.add(account)
    await db_session.flush()
    db_session.add(
        Transaction(
            id="txn_patch_fk", account_id=account.id, booking_date=date(2026, 6, 15),
            amount=-10.0, currency="EUR", category_id="cat_uncategorized",
            is_manual_override=False, is_internal_transfer=False,
        )
    )
    await db_session.commit()

    response = await client.patch(
        "/api/v1/transactions/txn_patch_fk", json={"category_id": "no_such_category"}
    )

    assert response.status_code < 500, response.text


@pytest.mark.asyncio
async def test_integer_beyond_driver_range_is_client_error(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/rules",
        content=(
            '{"pattern": "x", "match_field": "description", '
            '"category_id": "cat_groceries", "priority": 999999999999999999999}'
        ),
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code < 500, response.text


@pytest.mark.asyncio
async def test_category_with_null_required_column_is_client_error(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/categories",
        content='{"id": "cat_null_color", "name": "No colour", "color": null}',
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code < 500, response.text


@pytest.mark.asyncio
@pytest.mark.parametrize("literal", ["NaN", "1e999"])
async def test_account_balance_rejects_non_finite(
    client: AsyncClient,
    db_session: AsyncSession,
    literal: str,
) -> None:
    """SQLite stores NaN as NULL, so a non-finite balance hit the NOT NULL constraint."""
    account = Account(
        id="acc_non_finite_patch", iban="NL90ABNA0123456777", name="Cash", balance=100.0,
        currency="EUR", is_active=True, is_manual=True,
    )
    db_session.add(account)
    await db_session.commit()

    response = await client.patch(
        f"/api/v1/accounts/{account.id}",
        content=f'{{"balance": {literal}}}',
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 422, response.text
    await db_session.refresh(account)
    assert account.balance == 100.0
