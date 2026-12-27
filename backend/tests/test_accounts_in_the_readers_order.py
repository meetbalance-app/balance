"""The accounts come back in the order the reader gave them (#1078, F40).

Every list of accounts was sorted by name and nothing could change it, so the account a reader opens
every day stood wherever the alphabet put it. `accounts.sort_order` is the reader's order, written
whole by `POST /accounts/reorder` -- the shape of `POST /categories/reorder` -- and `GET /accounts`
reads it the way the budget board reads its categories: `(sort_order, name)`, NULLs last. An install
nobody has reordered therefore lists exactly as it did, and an account added after a reorder stands
under the placed ones until the reader places it too.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account

pytestmark = pytest.mark.asyncio


def _account(id_: str, iban: str, name: str, *, manual: bool = False) -> Account:
    return Account(
        id=id_, iban=iban, name=name, balance=0.0, currency="EUR",
        is_active=True, is_manual=manual, is_own_account=True,
    )


async def _listed(client: AsyncClient) -> list[str]:
    return [row["id"] for row in (await client.get("/api/v1/accounts")).json()]


async def test_the_list_comes_back_in_the_order_the_reader_gave_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add_all(
        [
            _account("acc_ord_z", "NL91ORDR0000000001", "Zakelijk"),
            _account("acc_ord_b", "NL91ORDR0000000002", "Betaal"),
            _account("acc_ord_s", "NL91ORDR0000000003", "Spaar"),
            _account("acc_ord_c", "MANUAL-ORDR-1", "Contant", manual=True),
        ]
    )
    await db_session.commit()
    # Nobody has placed anything yet: the name decides, as it always did.
    assert await _listed(client) == ["acc_ord_b", "acc_ord_c", "acc_ord_s", "acc_ord_z"]

    response = await client.post(
        "/api/v1/accounts/reorder", json={"account_ids": ["acc_ord_z", "acc_ord_s"]}
    )
    assert response.status_code == 204, response.text

    # What was placed stands where it was put; the two nobody placed follow by name.
    rows = (await client.get("/api/v1/accounts")).json()
    assert [row["id"] for row in rows] == ["acc_ord_z", "acc_ord_s", "acc_ord_b", "acc_ord_c"]
    assert [row["sort_order"] for row in rows] == [0, 1, None, None]


async def test_an_id_that_is_not_an_account_writes_nothing_at_all(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A PARTIAL RENUMBER IS AN ORDER NOBODY CHOSE, and afterwards it looks deliberate. So every id
    is checked before anything is written, and a bad one leaves the list exactly as it was."""
    db_session.add_all(
        [
            _account("acc_keep_s", "NL91KEEP0000000001", "Spaar"),
            _account("acc_keep_b", "NL91KEEP0000000002", "Betaal"),
        ]
    )
    await db_session.commit()

    response = await client.post(
        "/api/v1/accounts/reorder", json={"account_ids": ["acc_keep_s", "acc_nope"]}
    )
    assert response.status_code == 404

    rows = (await client.get("/api/v1/accounts")).json()
    assert [row["id"] for row in rows] == ["acc_keep_b", "acc_keep_s"], "still the alphabet"
    assert [row["sort_order"] for row in rows] == [None, None], "nothing was written"
