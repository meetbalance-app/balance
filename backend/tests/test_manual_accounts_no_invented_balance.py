"""No invented balance on `POST /accounts` (#629, decision B of 4 September 2026).

The import dialog creates an account it never asked a balance for. It used to send `balance: 0`,
and the force branch wrote that zero as `user` — a figure nobody typed, marked as typed, with no
audit row, on an account quietly reactivated. Three facts now: an omitted balance on
`?force=true` leaves the existing account's balance, source and date alone; a stated one is a
restatement and logs an adjustment; a new account without a balance is `absent`, not zero.
"""

from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.account_balance_adjustment import AccountBalanceAdjustment

IBAN = "NL44ABNA0123456789"


async def _adjustments(db: AsyncSession, account_id: str) -> list[AccountBalanceAdjustment]:
    rows = await db.execute(select(AccountBalanceAdjustment).where(AccountBalanceAdjustment.account_id == account_id))
    return list(rows.scalars().all())


@pytest.mark.asyncio
async def test_force_without_a_balance_keeps_the_existing_figure_source_and_date(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(
        Account(
            id="manual_dormant",
            iban=IBAN,
            name="Oude Spaarrekening",
            balance=10.0,
            balance_source="user",
            balance_as_of=date(2026, 3, 1),
            currency="EUR",
            is_active=False,
            is_manual=True,
        )
    )
    await db_session.flush()

    resp = await client.post(
        "/api/v1/accounts?force=true",
        json={"iban": IBAN, "name": "Spaarrekening", "account_kind": "savings", "currency": "EUR"},
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["id"] == "manual_dormant"
    assert payload["is_active"] is True
    assert payload["balance"] == 10.0
    assert payload["balance_source"] == "user"
    assert payload["balance_as_of"] == "2026-03-01"
    assert await _adjustments(db_session, "manual_dormant") == []


@pytest.mark.asyncio
async def test_force_with_a_balance_is_a_restatement_and_logs_the_change(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(
        Account(
            id="manual_dormant",
            iban=IBAN,
            name="Oude Spaarrekening",
            balance=10.0,
            balance_source="user",
            balance_as_of=date(2026, 3, 1),
            currency="EUR",
            is_active=False,
            is_manual=True,
        )
    )
    await db_session.flush()

    resp = await client.post(
        "/api/v1/accounts?force=true",
        json={"iban": IBAN, "name": "Spaarrekening", "balance": 250.5, "balance_as_of": "2026-09-01", "currency": "EUR"},
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["balance"] == 250.5
    assert payload["balance_source"] == "user"
    assert payload["balance_as_of"] == "2026-09-01"
    rows = await _adjustments(db_session, "manual_dormant")
    assert [(r.old_balance, r.new_balance, round(r.delta, 2)) for r in rows] == [(10.0, 250.5, 240.5)]


@pytest.mark.asyncio
async def test_a_new_account_without_a_balance_is_absent_not_zero(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    resp = await client.post(
        "/api/v1/accounts",
        json={"iban": IBAN, "name": "Nieuwe rekening", "account_kind": "checking", "currency": "EUR"},
    )
    assert resp.status_code == 201
    payload = resp.json()
    assert payload["balance"] == 0.0
    assert payload["balance_source"] == "absent"
    assert payload["balance_as_of"] is None

    stored = (await db_session.execute(select(Account).where(Account.iban == IBAN))).scalar_one()
    assert stored.balance_source == "absent"
    assert await _adjustments(db_session, stored.id) == []


@pytest.mark.asyncio
async def test_a_stated_zero_is_still_the_readers_figure(client: AsyncClient) -> None:
    """Zero typed by the reader is a measurement (F12); only an OMITTED balance is absent."""
    resp = await client.post(
        "/api/v1/accounts",
        json={"iban": IBAN, "name": "Lege rekening", "balance": 0, "currency": "EUR"},
    )
    assert resp.status_code == 201
    payload = resp.json()
    assert payload["balance"] == 0.0
    assert payload["balance_source"] == "user"
    assert payload["balance_as_of"] is not None
