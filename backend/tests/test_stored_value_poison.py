"""Values a write path accepts must never be values a read path refuses.

Each test below encodes a chain that was proven end-to-end: an input the API accepted,
stored, and then could not serialize — permanently 500ing a list endpoint — or stored as a
non-finite float, which serializes to `null` and silently deletes money.
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.investment import Investment
from app.services.assistant_agent import execute_action


@pytest.mark.asyncio
async def test_investment_rejects_negative_quantity(client: AsyncClient) -> None:
    """A negative quantity multiplied by a live price yields a negative current_value,
    which InvestmentRead (ge=0) cannot serialize — the whole list dies."""
    response = await client.post(
        "/api/v1/investments",
        json={"name": "Short", "kind": "stock", "quantity": -10, "current_value": 0.0,
              "currency": "EUR"},
    )
    assert response.status_code == 422, response.text


@pytest.mark.asyncio
async def test_copilot_rejects_negative_category_budget(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """execute_action wrote any int/float straight to monthly_budget (CategoryRead: ge=0),
    so one confirmed copilot action 500'd every category read afterwards."""
    category = (await db_session.execute(select(Category).limit(1))).scalars().first()
    assert category is not None

    ok, message = await execute_action(
        db_session, "set_category_budget",
        {"category": category.name, "monthly_amount": -50},
    )

    assert ok is False, message
    assert (await client.get("/api/v1/categories")).status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize("literal", ["1e999", "-1e999", "NaN", "Infinity"])
async def test_manual_transaction_rejects_non_finite_amount(
    client: AsyncClient,
    db_session: AsyncSession,
    literal: str,
) -> None:
    """`1e999` parses to inf, stores fine in SQLite and serializes to null — the amount and
    every total built on it silently disappear. Sent as a raw body: a client can put these
    literals on the wire, and json.loads accepts every one of them."""
    account = Account(
        id="acc_non_finite", iban="NL90ABNA0123456788", name="Cash", balance=100.0,
        currency="EUR", is_active=True, is_manual=True,
    )
    db_session.add(account)
    await db_session.commit()

    response = await client.post(
        "/api/v1/transactions/manual",
        content=(
            f'{{"account_id": "{account.id}", "booking_date": "{date(2026, 6, 20)}", '
            f'"amount": {literal}, "description": "huge"}}'
        ),
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 422, response.text
    await db_session.refresh(account)
    assert account.balance == 100.0  # balance untouched


@pytest.mark.asyncio
async def test_already_damaged_rows_stay_readable(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """A DB that already took the damage must recover on update, not need a hand-edit."""
    db_session.add(
        Investment(
            id="inv_damaged", name="Damaged", kind="stock", quantity=-10.0,
            current_value=-1591.2, cost_basis=None, currency="EUR", is_active=True,
        )
    )
    category = (await db_session.execute(select(Category).limit(1))).scalars().first()
    assert category is not None
    category.monthly_budget = -50.0
    await db_session.commit()

    assert (await client.get("/api/v1/investments")).status_code == 200
    assert (await client.get("/api/v1/categories")).status_code == 200


@pytest.mark.asyncio
async def test_validation_error_on_non_finite_input_is_422_not_500(client: AsyncClient) -> None:
    """The 422 detail echoes the rejected input, and JSONResponse renders with
    allow_nan=False — so a non-finite body value made the rejection itself raise."""
    response = await client.post(
        "/api/v1/assets",
        content='{"name": "X", "kind": "property", "current_value": -1e999, "currency": "EUR"}',
        headers={"Content-Type": "application/json"},
    )

    assert response.status_code == 422, response.text
    assert response.json()["error"]["code"]


@pytest.mark.parametrize("raw", ["1e999", "9" * 400, "1E999"])
def test_import_amount_parsers_reject_non_finite(raw: str) -> None:
    """Both statement-import parsers turned an absurd magnitude into inf instead of
    rejecting the row (a non-conformant amount fails closed)."""
    from app.api.v1.endpoints.transactions import _parse_import_amount
    from app.services.bank_importers import _parse_amount_nl

    for parse in (_parse_import_amount, _parse_amount_nl):
        with pytest.raises(ValueError):
            parse(raw)
