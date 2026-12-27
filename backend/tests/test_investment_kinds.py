"""Crypto has one home: a wallet under Settings → Crypto wallets, never an investment kind (#1221).

An investment of kind `crypto` was a second way to enter the same coins — a value typed by hand,
linked to no address — so a wallet and a holding for the same bitcoin both counted in net worth,
and nothing on either screen said which one was meant. The kind left the write schemas; a row that
already carries it must still read, because a list response model validates every row and one
stored value it refuses would take the whole list down.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.investment import Investment
from app.services import demo_data


@pytest.mark.asyncio
async def test_create_refuses_the_crypto_kind(client: AsyncClient) -> None:
    response = await client.post(
        "/api/v1/investments",
        json={"name": "Bitcoin", "kind": "crypto", "current_value": 5000.0, "currency": "EUR"},
    )
    assert response.status_code == 422, response.text


@pytest.mark.asyncio
async def test_update_refuses_the_crypto_kind(client: AsyncClient, db_session: AsyncSession) -> None:
    db_session.add(
        Investment(
            id="inv_world", name="World ETF", kind="etf", current_value=1000.0,
            currency="EUR", is_active=True,
        )
    )
    await db_session.commit()

    response = await client.patch("/api/v1/investments/inv_world", json={"kind": "crypto"})

    assert response.status_code == 422, response.text


@pytest.mark.asyncio
async def test_a_stored_crypto_row_still_reads_in_the_list(
    client: AsyncClient, db_session: AsyncSession,
) -> None:
    """Two rows, not one: a per-row check is also green on a list that dies at the second."""
    db_session.add_all([
        Investment(
            id="inv_old_crypto", name="Bitcoin", kind="crypto", current_value=5000.0,
            currency="EUR", is_active=True,
        ),
        Investment(
            id="inv_world", name="World ETF", kind="etf", current_value=1000.0,
            currency="EUR", is_active=True,
        ),
    ])
    await db_session.commit()

    response = await client.get("/api/v1/investments")

    assert response.status_code == 200, response.text
    assert {row["kind"] for row in response.json()} == {"crypto", "etf"}


@pytest.mark.asyncio
async def test_the_demo_holds_its_bitcoin_in_a_wallet_only() -> None:
    """The demo seeded both — a wallet AND a holding of kind crypto — which is the double count
    the issue describes, shown to every reviewer of the public sandbox."""
    maker = await demo_data.get_demo_sessionmaker()
    async with maker() as session:
        kinds = set((await session.execute(select(Investment.kind))).scalars())

    assert kinds and "crypto" not in kinds
