"""Hiding an account sticks: the bank's word and the reader's word are two columns (#579).

`is_active` carried both meanings — "the bank still returns this account" and "the reader does
not want to see it" — and the sync, which only knows the first, set it back to True on every run
(`sync_service.py`: `existing.is_active = True`, unconditionally, for every account the bank
returns). So hiding never stuck. `hidden_by_user` is the reader's column: the sync does not touch
it, `GET /accounts` filters on both, `include_hidden=true` lists the hidden ones for a restore.

The sync itself is a guarded path and is not driven here; what it does to the row is one
assignment, and that assignment is replayed on the row between the two reads. A manual account
can be hidden the same way — the reversible alternative to deleting it with its history.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account

pytestmark = pytest.mark.asyncio


async def _synced(db: AsyncSession, id_: str, name: str) -> None:
    db.add(
        Account(
            id=id_, iban=f"NL91HIDE{id_[-6:].upper():0>6}0", name=name, balance=10.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )


async def _names(client: AsyncClient, **params: object) -> list[str]:
    rows = (await client.get("/api/v1/accounts", params=params)).json()
    return sorted(row["name"] for row in rows)


async def test_a_hidden_synced_account_stays_hidden_after_the_bank_returns_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _synced(db_session, "acc_hide_a", "Spaar")
    await _synced(db_session, "acc_hide_b", "Betaal")
    await db_session.commit()

    resp = await client.delete("/api/v1/accounts/acc_hide_a")
    assert resp.status_code in (200, 204), resp.text
    assert await _names(client) == ["Betaal"]

    # What the next sync does to the row, verbatim from sync_service: the bank returned it.
    row = await db_session.get(Account, "acc_hide_a")
    assert row is not None
    row.is_active = True
    await db_session.commit()

    assert await _names(client) == ["Betaal"], "the sync must not un-hide what the reader hid"
    assert await _names(client, include_hidden="true") == ["Betaal", "Spaar"]
    hidden = next(
        r for r in (await client.get("/api/v1/accounts", params={"include_hidden": "true"})).json()
        if r["id"] == "acc_hide_a"
    )
    assert hidden["hidden_by_user"] is True and hidden["is_active"] is True


async def test_the_reader_restores_a_hidden_account(client: AsyncClient, db_session: AsyncSession) -> None:
    await _synced(db_session, "acc_hide_c", "Spaar")
    await db_session.commit()
    await client.delete("/api/v1/accounts/acc_hide_c")
    assert await _names(client) == []

    resp = await client.patch("/api/v1/accounts/acc_hide_c", json={"hidden_by_user": False})
    assert resp.status_code == 200, resp.text
    assert resp.json()["hidden_by_user"] is False
    assert await _names(client) == ["Spaar"]


async def test_a_manual_account_can_be_hidden_instead_of_deleted(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(
        Account(
            id="acc_hide_m", iban="MANUAL-HIDE-1", name="Contant", balance=50.0, currency="EUR",
            is_active=True, is_manual=True, is_own_account=True,
        )
    )
    await db_session.commit()

    resp = await client.patch("/api/v1/accounts/acc_hide_m", json={"hidden_by_user": True})
    assert resp.status_code == 200, resp.text
    assert await _names(client) == []
    assert await _names(client, include_hidden="true") == ["Contant"]
    row = await db_session.get(Account, "acc_hide_m")
    assert row is not None and row.is_manual, "hiding is not deleting: the row and its history stay"
