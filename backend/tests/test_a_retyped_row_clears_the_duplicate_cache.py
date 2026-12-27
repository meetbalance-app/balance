"""Re-typing a hand-typed row clears the duplicates screen's cache (#2148, item 1).

The screen caches its answer for ten minutes, and `patch_transaction` cleared it only when the tags
changed. A row re-typed to another amount, date or account (#1066) went on showing as a duplicate
suspect on what it said before, or not showing on what it says now, until the cache ran out.
Each test primes the cache with the pair, re-types one row out of it and asks again: on the old
code the cached pair came back.
"""

from __future__ import annotations

from datetime import date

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
    db.add_all(
        [
            Account(
                id="acc_cash_2148", iban="MANUAL-CASH-2148", name="Contant", balance=100.0,
                currency="EUR", is_active=True, is_manual=True, is_own_account=True,
            ),
            Account(
                id="acc_jar_2148", iban="MANUAL-JAR-2148", name="Potje", balance=10.0,
                currency="EUR", is_active=True, is_manual=True, is_own_account=True,
            ),
        ]
    )
    await db.commit()
    ids = []
    for _ in range(2):
        resp = await client.post(
            "/api/v1/transactions/manual",
            json={"account_id": "acc_cash_2148", "booking_date": "2026-09-12", "amount": -25.0,
                  "description": "Markt", "counterparty_name": "Groenteman"},
        )
        assert resp.status_code == 201, resp.text
        ids.append(str(resp.json()["id"]))
    return ids[0], ids[1]


async def _paired(client: AsyncClient, first: str, second: str) -> bool:
    resp = await client.get("/api/v1/transactions/duplicate-suspects")
    assert resp.status_code == 200, resp.text
    return any({first, second} <= {t["id"] for t in group} for group in resp.json()["groups"])


@pytest.mark.parametrize(
    "retyped",
    [
        pytest.param({"amount": -900.0}, id="amount"),
        pytest.param({"booking_date": date(2026, 6, 1).isoformat()}, id="date"),
        pytest.param({"account_id": "acc_jar_2148"}, id="account"),
        pytest.param({"counterparty_name": "Bloemist"}, id="counterparty"),
    ],
)
async def test_a_retyped_row_leaves_the_pair_it_no_longer_makes(
    client: AsyncClient, db_session: AsyncSession, retyped: dict[str, object]
) -> None:
    first, second = await _two_typed_alike(client, db_session)
    assert await _paired(client, first, second), "the two rows typed alike are a suspect pair"

    resp = await client.patch(f"/api/v1/transactions/{second}", json=retyped)
    assert resp.status_code == 200, resp.text

    assert not await _paired(client, first, second), (
        "the row was re-typed out of the pair, and the cached answer still offered it"
    )


async def test_a_retyped_row_joins_the_pair_it_now_makes(client: AsyncClient, db_session: AsyncSession) -> None:
    first, second = await _two_typed_alike(client, db_session)
    resp = await client.patch(f"/api/v1/transactions/{second}", json={"amount": -900.0})
    assert resp.status_code == 200, resp.text
    assert not await _paired(client, first, second)

    resp = await client.patch(f"/api/v1/transactions/{second}", json={"amount": -25.0})
    assert resp.status_code == 200, resp.text

    assert await _paired(client, first, second), "typed back alike, the pair is offered again at once"
