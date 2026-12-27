"""#2055 — two matching rows typed by hand are offered as a possible duplicate at once.

WHAT WAS WRONG. `list_duplicate_suspects` keeps its answer for ten minutes, and every write that can
change it forgets that answer: delete, merge, hide, import, sync. Typing a row by hand did not. Two
matching rows typed by hand therefore stayed off the duplicates screen, and off the button on
Transactions, for up to ten minutes whenever the list had been read shortly before.

WHAT HOLDS NOW. `create_manual_transaction` forgets the kept answer after its commit, as
`delete_manual_transaction` does, so the next read of the list carries the pair. Each case primes
the real cache with a read of its own first (the `client` fixture starts with it empty) and patches
neither the cache nor its clock.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account

pytestmark = pytest.mark.asyncio

_SUSPECTS = "/api/v1/transactions/duplicate-suspects"


async def _cash(db: AsyncSession) -> None:
    db.add(
        Account(
            id="acc_cash", iban="MANUAL-CASH-1", name="Contant", balance=100.0, currency="EUR",
            is_active=True, is_manual=True, is_own_account=True,
        )
    )
    await db.commit()


async def _typed(client: AsyncClient) -> str:
    # The same account, day, amount, description and counterparty, and no category: one booking
    # by the import's own rule, typed twice.
    resp = await client.post(
        "/api/v1/transactions/manual",
        json={"account_id": "acc_cash", "booking_date": "2026-09-12", "amount": -25.0,
              "description": "Markt", "counterparty_name": "Groenteman"},
    )
    assert resp.status_code == 201, resp.text
    return str(resp.json()["id"])


async def _suspects(client: AsyncClient) -> dict[str, object]:
    resp = await client.get(_SUSPECTS)
    assert resp.status_code == 200, resp.text
    body: dict[str, object] = resp.json()
    return body


def _group_ids(body: dict[str, object]) -> list[set[str]]:
    groups = body["groups"]
    assert isinstance(groups, list)
    return [{str(row["id"]) for row in group} for group in groups]


async def test_a_pair_typed_after_a_read_is_offered_at_once(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _cash(db_session)
    before = await _suspects(client)
    assert before["total_groups"] == 0

    first = await _typed(client)
    second = await _typed(client)

    after = await _suspects(client)
    assert after["total_groups"] == 1
    assert _group_ids(after) == [{first, second}]


async def test_the_second_row_of_a_pair_is_offered_at_once(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _cash(db_session)
    first = await _typed(client)
    # One row alone is no pair; this read also keeps that empty answer in the cache.
    alone = await _suspects(client)
    assert alone["total_groups"] == 0

    second = await _typed(client)

    after = await _suspects(client)
    assert after["total_groups"] == 1
    assert _group_ids(after) == [{first, second}]
