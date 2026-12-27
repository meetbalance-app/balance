"""Every shipped category has a name in every language, and the API says it is shipped (#1359).

Settings kept its own list of the standard ids and it fell eight behind the tree: Huisdieren,
Kinderen, Wonen and five more were shown as the reader's own — their raw Dutch name in an editable
box, and a Delete button. The screen now reads `is_shipped` from the category API, so the one list
is `SHIPPED_IDS`; this file holds the two halves of that to it. A shipped id without a
`categoryNames` entry would still show its Dutch name, only now without a box around it.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import FIXED_COST_CATEGORY_IDS
from app.data.shipped_categories import REGIONAL_IDS, SHIPPED_IDS
from app.models.category import Category

MESSAGES = Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "i18n" / "messages"


def test_every_shipped_category_has_a_name_in_every_language() -> None:
    locales = sorted(MESSAGES.glob("*.json"))
    assert len(locales) >= 22
    for path in locales:
        names = json.loads(path.read_text(encoding="utf-8"))["categoryNames"]
        missing = sorted(cid for cid in SHIPPED_IDS if not names.get(cid))
        assert missing == [], f"{path.name} has no name for {missing}"


def test_every_fixed_cost_is_a_shipped_category() -> None:
    """The owner's list of 24 September 2026 (#1359) names shipped categories only: the tree's own,
    or an American installation's (#1879)."""
    assert set(FIXED_COST_CATEGORY_IDS) <= SHIPPED_IDS | REGIONAL_IDS["us"]
    assert {"cat_housing", "cat_energy", "cat_insurance", "cat_loans", "cat_subscriptions", "cat_tax",
            "cat_telecom", "cat_charity", "cat_childcare"} <= set(FIXED_COST_CATEGORY_IDS)


@pytest.mark.asyncio
async def test_the_api_marks_the_shipped_categories(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    for cid, name in (("cat_pets", "Huisdieren"), ("cat_mine_1359", "Model trains")):
        if await db_session.get(Category, cid) is None:
            db_session.add(Category(id=cid, name=name, color="#5f8068", icon="tag"))
    await db_session.commit()

    resp = await client.get("/api/v1/categories")
    assert resp.status_code == 200, resp.text
    by_id = {row["id"]: row for row in resp.json()}
    # One of the eight the old list missed, and the reader's own.
    assert by_id["cat_pets"]["is_shipped"] is True
    assert by_id["cat_mine_1359"]["is_shipped"] is False
    assert by_id["cat_mine_1359"]["is_fixed_cost"] is False
    assert all(row["is_fixed_cost"] == (cid in FIXED_COST_CATEGORY_IDS) for cid, row in by_id.items())
    # And no row the tree does not ship is marked as shipped.
    assert {cid for cid, row in by_id.items() if row["is_shipped"]} <= SHIPPED_IDS


@pytest.mark.asyncio
async def test_the_fixed_costs_filter_lists_the_owners_set(client: AsyncClient, db_session: AsyncSession) -> None:
    from datetime import date

    from app.models.account import Account
    from app.models.transaction import Transaction

    db_session.add(Account(id="acc_fc1359", iban="NL00FIXC0000013590", name="Current", balance=0.0,
                           currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db_session.flush()
    for tid, cid in (("fc_loan", "cat_loans"), ("fc_charity", "cat_charity"), ("fc_food", "cat_groceries")):
        if await db_session.get(Category, cid) is None:
            db_session.add(Category(id=cid, name=f"{cid} 1359", color="#5f8068", icon="tag"))
        db_session.add(Transaction(id=tid, account_id="acc_fc1359", booking_date=date(2026, 9, 1), amount=-10.0,
                                   currency="EUR", category_id=cid))
    await db_session.commit()
    resp = await client.get("/api/v1/transactions", params={"only_fixed_costs": True, "limit": 50})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    ids = {row["id"] for row in (body["items"] if isinstance(body, dict) else body)}
    assert {"fc_loan", "fc_charity"} <= ids
    assert "fc_food" not in ids
