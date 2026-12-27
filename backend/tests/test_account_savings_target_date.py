"""A savings target date can be removed again, and clearing one field does not clear its neighbour.

THE DEFECT THIS PINS. `PATCH /accounts/{id}` applied the target date under `if body.savings_target_date
is not None`. Emptying the box sends `null`, `null` is indistinguishable from "field absent" under
that test, and the date stayed — so the field the reader had just cleared filled itself back in on
the next render, with nothing anywhere saying why.

Three fields in that endpoint meant three different things by "empty": `savings_goal` clears on a
zero, `low_balance_threshold` clears on a null through `model_fields_set`, and the target date could
not be cleared at all. The middle one was already right; this brings the third to it and leaves the
first alone, because zero is a way out that the frontend already sends.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account


async def _seed(db: AsyncSession) -> Account:
    account = Account(
        id="acc_goal",
        iban="NL01GOAL0000000001",
        name="Vakantiepot",
        balance=250.0,
        currency="EUR",
        is_active=True,
        is_manual=True,
        manual_account_kind="savings",
        savings_goal=1000.0,
        savings_target_date=None,
    )
    db.add(account)
    await db.commit()
    await db.refresh(account)
    return account


@pytest.mark.asyncio
async def test_a_target_date_can_be_set_and_then_removed(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    account = await _seed(db_session)

    set_resp = await client.patch(
        f"/api/v1/accounts/{account.id}", json={"savings_target_date": "2026-12-31"}
    )
    assert set_resp.status_code == 200, set_resp.text
    assert set_resp.json()["savings_target_date"] == "2026-12-31"

    clear_resp = await client.patch(
        f"/api/v1/accounts/{account.id}", json={"savings_target_date": None}
    )
    assert clear_resp.status_code == 200, clear_resp.text
    assert clear_resp.json()["savings_target_date"] is None, (
        "emptying the field sent null and the date stayed — the box refills itself on the next "
        "render and nothing says why"
    )


@pytest.mark.asyncio
async def test_a_request_that_does_not_mention_the_date_leaves_it_alone(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The other half. Reading a null as 'clear this' must not make silence mean the same thing."""
    account = await _seed(db_session)
    await client.patch(f"/api/v1/accounts/{account.id}", json={"savings_target_date": "2026-12-31"})

    resp = await client.patch(f"/api/v1/accounts/{account.id}", json={"name": "Vakantie 2027"})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["name"] == "Vakantie 2027"
    assert body["savings_target_date"] == "2026-12-31", (
        "renaming the account wiped its target date — 'not mentioned' was read as 'clear it'"
    )


@pytest.mark.asyncio
async def test_zero_still_clears_the_goal_and_leaves_the_date(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """`savings_goal` keeps its own rule, and the two fields do not reach into each other."""
    account = await _seed(db_session)
    await client.patch(f"/api/v1/accounts/{account.id}", json={"savings_target_date": "2026-12-31"})

    resp = await client.patch(f"/api/v1/accounts/{account.id}", json={"savings_goal": 0})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["savings_goal"] is None
    assert body["savings_target_date"] == "2026-12-31"
