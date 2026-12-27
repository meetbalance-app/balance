"""A proposal never contradicts the direction of the money it is about.

The designer's rule, and the one kind of wrong proposal that is mechanical: a payment OUT is not
income, whatever the model or the memory believes. Two live examples off her screen —
"GREEN SOLUTIONS UNLIMITED -EUR 3.146" and "DWR Notarissen -EUR 1.188,70", both proposed as
Overige inkomsten.

The memory is where it comes from and that is what these tests pin. `lookup_category` returns at
confidence 1.0 and has no sign test, so once ONE positive payment from a counterparty was filed as
income, every later negative one from the same party got income back as a certainty. The live
database holds 102 negative transactions under Overige inkomsten and 80 under Salaris.

What is deliberately NOT tested: whether the model's other guesses are any good. Only the
contradiction is caught; the rest is model quality and stays the model's business.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.category import Category
from app.models.category_memory import CategoryMemory
from app.services.category_memory import normalize_name


async def _income_memory(db: AsyncSession, name: str, category_id: str) -> None:
    """A counterparty the reader once filed as income — the state the defect grows in.

    The curated taxonomy is already seeded, so the category is looked UP rather than created: an
    income category invented here would hang where the test put it, not where the app puts it, and
    the rule reads the tree.
    """
    parent = (await db.execute(select(Category.parent_id).where(Category.id == category_id))).scalar_one()
    assert parent == "cat_income", f"{category_id} is not in the income subtree"
    # Through the same normaliser the lookup uses — a memory row keyed any other way is a row
    # `lookup_category` would never find, and the test would pass on a defect it never reached.
    db.add(
        CategoryMemory(
            key_kind="name", key_value=normalize_name(name) or "", category_id=category_id
        )
    )
    await db.commit()


@pytest.mark.asyncio
async def test_a_payment_out_is_never_proposed_an_income_category(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    name = "Green Solutions Unlimited"
    await _income_memory(db_session, name, "cat_income_other")

    # Without an amount the caller gets what it always got — the memory, at 1.0.
    blind = await client.get("/api/v1/categories/suggest", params={"counterparty_name": name})
    assert blind.status_code == 200
    assert blind.json()["category_id"] == "cat_income_other"

    # With the amount, the contradiction is caught and nothing is proposed rather than
    # something wrong: "no idea" is a state the reader can act on.
    out = await client.get(
        "/api/v1/categories/suggest",
        params={"counterparty_name": name, "amount": -3146.0},
    )
    assert out.status_code == 200
    assert out.json()["category_id"] is None

    # And the direction it agrees with still comes through.
    incoming = await client.get(
        "/api/v1/categories/suggest",
        params={"counterparty_name": name, "amount": 3146.0},
    )
    assert incoming.json()["category_id"] == "cat_income_other"


@pytest.mark.asyncio
async def test_a_refund_is_proposed_the_shop_s_own_category(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    """Money IN under a spending category is not a contradiction (#1018).

    The endpoint carried its own copy of the guard, and that copy was symmetric: a +12,50 from a
    counterparty the reader had filed as Boodschappen got NO proposal, because a positive amount
    outside the income subtree was "the wrong direction". It now shares the engine's guard, which
    refuses one direction only — so the refund is proposed the shop's category, in the single
    call.
    """
    name = "Albert Heijn 1234"
    db_session.add(
        CategoryMemory(
            key_kind="name", key_value=normalize_name(name) or "", category_id="cat_groceries"
        )
    )
    await db_session.commit()

    refund = await client.get(
        "/api/v1/categories/suggest",
        params={"counterparty_name": name, "amount": 12.5},
    )
    assert refund.status_code == 200
    assert refund.json()["category_id"] == "cat_groceries"


@pytest.mark.parametrize(
    ("amount", "refused"),
    [("-0.000000000000000001", True), ("-0", False), ("0", False), ("0.000000000000000001", False),
     ("-1188.70", True)],
)
async def test_the_direction_is_the_sign_of_the_exact_amount(
    client: AsyncClient, db_session: AsyncSession, amount: str, refused: bool
) -> None:
    """The rule reads the sign of the exact amount (#1852): the smallest amount out is out, and a
    zero, signed or not, is no direction — as the float it read before held them."""
    name = "DWR Notarissen"
    await _income_memory(db_session, name, "cat_income_other")
    resp = await client.get("/api/v1/categories/suggest", params={"counterparty_name": name, "amount": amount})
    assert resp.status_code == 200, resp.text
    assert (resp.json()["category_id"] is None) is refused
