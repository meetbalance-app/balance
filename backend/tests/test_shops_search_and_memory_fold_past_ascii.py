"""The Shops screen's search and the copilot's memory fold case past ASCII (#2149, item 2).

Both compared through SQLite's own ILIKE or `lower()`, which fold A to Z only: a search for
'ölwechsel' missed a shop named 'Ölwechsel', and 'Ö fact' was stored again beside 'ö fact'. They
fold through `unicode_lower` now, as the transaction search does.
"""
from __future__ import annotations

from datetime import datetime

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.assistant import AssistantMemory
from app.models.merchant import Merchant, MerchantAlias
from app.services import assistant_store

pytestmark = pytest.mark.asyncio


async def _shop(db: AsyncSession, clean_name: str, search_string: str) -> None:
    merchant = Merchant(clean_name=clean_name, category_id="cat_groceries", source="user")
    db.add(merchant)
    await db.flush()
    db.add(
        MerchantAlias(
            merchant_id=merchant.id,
            category_id="cat_groceries",
            search_string=search_string,
            alias_type="name",
            source="user",
        )
    )
    await db.commit()


async def _found(client: AsyncClient, q: str) -> list[str]:
    resp = await client.get("/api/v1/system/merchants/search", params={"q": q})
    assert resp.status_code == 200, resp.text
    return sorted(row["clean_name"] for row in resp.json())


async def test_the_shops_search_finds_a_shop_name_in_another_case(client: AsyncClient, db_session: AsyncSession) -> None:
    """The issue's case on the shop's name, and its mirror on the alias: an upper-case term
    against a lower-case search string."""
    await _shop(db_session, "Ölwechsel Express", "express wartung")
    await _shop(db_session, "Markt am Platz", "öko markt")

    assert await _found(client, "ölwechsel") == ["Ölwechsel Express"]
    assert await _found(client, "ÖKO") == ["Markt am Platz"]
    # The ASCII fold it always had stays.
    assert await _found(client, "EXPRESS") == ["Ölwechsel Express"]


@pytest.mark.parametrize(("stored", "proposed"), [("Ö fact", "ö fact"), ("ö fact", "Ö fact")])
async def test_a_memory_in_another_case_is_not_stored_twice(db_session: AsyncSession, stored: str, proposed: str) -> None:
    """Both orders: the stored side was the one SQLite folded, so only an upper-case 'Ö' stored
    first slipped through."""
    first = await assistant_store.add_memory(db_session, stored)
    again = await assistant_store.add_memory(db_session, proposed)

    assert again.id == first.id
    count = (await db_session.execute(select(func.count()).select_from(AssistantMemory))).scalar_one()
    assert count == 1


async def test_two_memories_the_old_fold_let_in_do_not_break_the_next_one(db_session: AsyncSession) -> None:
    """Before the fix 'Ö fact' and 'ö fact' were two memories; both match the wider fold now, and
    a third spelling returns the oldest rather than failing on two matches."""
    db_session.add_all(
        [
            AssistantMemory(id="mem_upper", content="Ö fact", created_at=datetime(2026, 9, 1, 8, 0)),
            AssistantMemory(id="mem_lower", content="ö fact", created_at=datetime(2026, 9, 2, 8, 0)),
        ]
    )
    await db_session.commit()

    again = await assistant_store.add_memory(db_session, "Ö FACT")

    assert again.id == "mem_upper"
    count = (await db_session.execute(select(func.count()).select_from(AssistantMemory))).scalar_one()
    assert count == 2
