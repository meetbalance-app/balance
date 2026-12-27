"""Marking a row reviewed in bulk, or as an internal transfer, clears the duplicates cache (#2167,
item 6).

The duplicates screen caches its answer for ten minutes and leaves out rows tagged
'duplicate-reviewed' and internal transfers. The bulk tag route never cleared the cache, and a PATCH
cleared it only for a re-typed row or new tags, so a pair the reader had just dealt with either way
stayed on the screen until the cache ran out. Each test primes the cache with the pair, marks one
row and asks again: on the old code the cached pair came back.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import transactions as txn_endpoints
from app.models.account import Account

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _cold_cache():
    txn_endpoints._invalidate_duplicate_cache()
    yield
    txn_endpoints._invalidate_duplicate_cache()


async def _two_typed_alike(client: AsyncClient, db: AsyncSession) -> tuple[str, str]:
    db.add(
        Account(
            id="acc_cash_2167", iban="MANUAL-CASH-2167", name="Contant", balance=100.0,
            currency="EUR", is_active=True, is_manual=True, is_own_account=True,
        )
    )
    await db.commit()
    ids = []
    for _ in range(2):
        resp = await client.post(
            "/api/v1/transactions/manual",
            json={"account_id": "acc_cash_2167", "booking_date": "2026-09-12", "amount": -25.0,
                  "description": "Markt", "counterparty_name": "Groenteman"},
        )
        assert resp.status_code == 201, resp.text
        ids.append(str(resp.json()["id"]))
    return ids[0], ids[1]


async def _paired(client: AsyncClient, first: str, second: str) -> bool:
    resp = await client.get("/api/v1/transactions/duplicate-suspects")
    assert resp.status_code == 200, resp.text
    return any({first, second} <= {t["id"] for t in group} for group in resp.json()["groups"])


async def test_a_bulk_reviewed_tag_takes_the_pair_off_at_once(client: AsyncClient, db_session: AsyncSession) -> None:
    first, second = await _two_typed_alike(client, db_session)
    assert await _paired(client, first, second), "the two rows typed alike are a suspect pair"

    resp = await client.post(
        "/api/v1/transactions/bulk-tags", json={"transaction_ids": [second], "add": ["duplicate-reviewed"]}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"updated": 1}

    assert not await _paired(client, first, second), (
        "the row was marked reviewed in bulk, and the cached answer still offered the pair"
    )


async def test_a_row_marked_an_internal_transfer_leaves_the_pair_at_once(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    first, second = await _two_typed_alike(client, db_session)
    assert await _paired(client, first, second)

    resp = await client.patch(f"/api/v1/transactions/{second}", json={"is_internal_transfer": True})
    assert resp.status_code == 200, resp.text
    assert resp.json()["is_internal_transfer"] is True

    assert not await _paired(client, first, second), (
        "the row was marked an internal transfer, and the cached answer still offered the pair"
    )


async def test_a_row_no_longer_a_transfer_joins_the_pair_at_once(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    first, second = await _two_typed_alike(client, db_session)
    resp = await client.patch(f"/api/v1/transactions/{second}", json={"is_internal_transfer": True})
    assert resp.status_code == 200, resp.text
    assert not await _paired(client, first, second)

    resp = await client.patch(f"/api/v1/transactions/{second}", json={"is_internal_transfer": False})
    assert resp.status_code == 200, resp.text

    assert await _paired(client, first, second), "back from a transfer, the pair is offered again at once"
