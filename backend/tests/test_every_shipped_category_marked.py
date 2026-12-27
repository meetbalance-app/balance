"""Every shipped category, not a sample of them (#1359).

The acceptance of #1359 asks it of EVERY shipped category: a translated name, and no Delete in
Settings. `test_shipped_categories_named_and_marked.py` checks the names for every id but the API's
flag for one, and the test database seeds a flat part of the tree, so most shipped ids are not rows
there at all. Here the tree goes in whole first. Settings' own test
(`categories-shipped-from-the-api.test.tsx`) cannot import `SHIPPED_IDS` and loops over en.json's
names minus the demo's two (and the two system rows Settings never draws); the second test holds
that list to this one.
"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import FIXED_COST_CATEGORY_IDS
from app.data.shipped_categories import REGIONAL_IDS, SHIPPED_CATEGORIES, SHIPPED_IDS
from app.models.category import Category

MESSAGES = Path(__file__).resolve().parents[2] / "frontend" / "src" / "lib" / "i18n" / "messages"

#: The two categories only the demo seeds (`app/services/demo_data.py`): they have a name in every
#: language, and no install's tree has them.
DEMO_ONLY = frozenset({"cat_moving", "cat_wedding"})
#: The rows a country adds to the shipped tree (#1798): named like the shipped ones, shipped where
#: the installation's country loads them.
REGIONAL = frozenset().union(*REGIONAL_IDS.values())


@pytest.mark.asyncio
async def test_the_api_marks_every_shipped_category(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    for cid, name, parent_id, icon, is_system in SHIPPED_CATEGORIES:
        if await db_session.get(Category, cid) is None:
            db_session.add(
                Category(id=cid, name=name, parent_id=parent_id, icon=icon, is_system=is_system)
            )
    db_session.add(Category(id="cat_mine_1359", name="Model trains", icon="tag"))
    await db_session.commit()

    resp = await client.get("/api/v1/categories")
    assert resp.status_code == 200, resp.text
    by_id = {row["id"]: row for row in resp.json()}
    assert by_id.keys() >= SHIPPED_IDS
    # Every shipped row is marked, and nothing else is: the reader's own stays theirs.
    assert {cid for cid, row in by_id.items() if row["is_shipped"]} == SHIPPED_IDS
    # And a fixed cost is exactly the owner's list (#1444), over the whole shipped tree; the three
    # American ids on it (#1879) are not in a Dutch tree.
    assert {cid for cid, row in by_id.items() if row["is_fixed_cost"]} == set(FIXED_COST_CATEGORY_IDS) & SHIPPED_IDS


def test_the_settings_test_loops_over_exactly_the_shipped_ids() -> None:
    names = json.loads((MESSAGES / "en.json").read_text(encoding="utf-8"))["categoryNames"]
    assert set(names) - DEMO_ONLY == SHIPPED_IDS | REGIONAL


def test_no_two_shipped_categories_share_a_name_in_one_language() -> None:
    # "Shopping" read "Online shopping" in twenty languages, which kept it apart from groceries by
    # saying something untrue. Put right, the two share a root word in several of them; this keeps
    # them from sharing the whole name.
    for path in sorted(MESSAGES.glob("*.json")):
        names = json.loads(path.read_text(encoding="utf-8"))["categoryNames"]
        seen: dict[str, str] = {}
        for cid in sorted(SHIPPED_IDS | REGIONAL):
            name = names.get(cid, "").casefold()
            if not name:
                continue  # a missing name is the other file's finding
            assert name not in seen, f"{path.name}: {cid} and {seen[name]} are both {names[cid]!r}"
            seen[name] = cid
