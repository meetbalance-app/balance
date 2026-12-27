"""Every place that holds a category id is on one list, and the hard delete reads it (#1357).

The #1301 migration repointed eleven columns but not split parts or saved report filters; the hard
delete checked three places. `app.services.category_holders` is the one list now. The first four
tests walk the models, so a column added tomorrow that holds a category id — or any new JSON or
Text column, or reader-preference key, which might (#1587) — fails here until someone decides which side of the list it belongs on.
"""
from __future__ import annotations

import pytest
import sqlalchemy as sa
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

import app.models  # noqa: F401 — registers every table on the metadata
from app.models.auth import AuthUser
from app.models.base import Base
from app.models.category import Category
from app.models.merchant import Merchant, MerchantAlias
from app.models.reader_preference import READER_PREFERENCE_KEYS
from app.models.report_template import ReportTemplate
from app.services.category_holders import (
    COLUMN_HOLDERS,
    JSON_HOLDERS,
    JSON_NOT_HOLDERS,
    PREFERENCE_NOT_HOLDERS,
    TEXT_HOLDERS,
    TEXT_NOT_HOLDERS,
    ids_in_json,
)
from app.services.settings_store import DB_MANAGED_KEYS


def _columns() -> list[tuple[str, sa.Column]]:
    return [(t.name, c) for t in Base.metadata.tables.values() for c in t.columns]


def test_every_category_column_is_on_the_list() -> None:
    listed = {(h.table, h.column) for h in COLUMN_HOLDERS}
    found = {
        (table, col.name)
        for table, col in _columns()
        if col.name.endswith("category_id")
        or any(fk.target_fullname == "categories.id" for fk in col.foreign_keys)
    }
    assert found - listed == set(), "a column holds a category id and is not in COLUMN_HOLDERS"
    assert listed - found == set(), "COLUMN_HOLDERS names a column the schema does not have"


def test_every_json_column_is_placed() -> None:
    placed = {(h.table, h.column) for h in JSON_HOLDERS} | set(JSON_NOT_HOLDERS)
    found = {(table, col.name) for table, col in _columns() if isinstance(col.type, sa.JSON)}
    assert found - placed == set(), "a JSON column is on neither side of the category-holder list"
    assert placed - found == set(), "the list places a JSON column the schema does not have"


def test_every_text_column_is_placed() -> None:
    """A Text column can hold ids its type does not show (#1587): a comma list, a JSON array."""
    placed = set(TEXT_HOLDERS) | set(TEXT_NOT_HOLDERS)
    found = {(table, col.name) for table, col in _columns() if isinstance(col.type, sa.Text)}
    assert found - placed == set(), "a Text column is on neither side of the category-holder list"
    assert placed - found == set(), "the list places a Text column the schema does not have"


def test_every_key_in_a_text_holder_is_placed() -> None:
    """Inside a Text holder it is the row's key that holds ids or not (#1587)."""
    holding = set(TEXT_HOLDERS[("reader_preferences", "value")])
    assert holding & set(PREFERENCE_NOT_HOLDERS) == set()
    assert holding | set(PREFERENCE_NOT_HOLDERS) == set(READER_PREFERENCE_KEYS), (
        "a reader-preference key is on neither side of the category-holder list"
    )
    listing_ids = {key for key in DB_MANAGED_KEYS if key.endswith("CATEGORY_IDS")}
    assert listing_ids == set(TEXT_HOLDERS[("app_settings", "value")]), (
        "a setting that lists category ids is not in TEXT_HOLDERS"
    )


def test_the_json_reader_finds_both_report_shapes_and_split_parts() -> None:
    config = {
        "filters": {"exclude_category_ids": ["cat_a", "cat_b"]},
        "widgets": [{"datasource": {"filters": {"category_id": "cat_c"}}}],
    }
    assert ids_in_json(config) == {"cat_a", "cat_b", "cat_c"}
    assert ids_in_json([{"category_id": "cat_d", "amount": -5.0}]) == {"cat_d"}


async def _category(db: AsyncSession, cid: str) -> None:
    db.add(Category(id=cid, name=f"Name {cid}", color="#5f8068", icon="tag"))
    await db.commit()


@pytest.mark.asyncio
async def test_a_merchant_name_blocks_the_hard_delete(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _category(db_session, "cat_held_by_alias")
    merchant = Merchant(clean_name="Held Shop 1357", category_id="cat_held_by_alias", source="user")
    db_session.add(merchant)
    await db_session.flush()
    db_session.add(MerchantAlias(
        merchant_id=merchant.id, category_id="cat_held_by_alias",
        search_string="held shop 1357", alias_type="exact", source="user",
    ))
    await db_session.commit()

    resp = await client.delete("/api/v1/categories/cat_held_by_alias?hard=true")
    assert resp.status_code == 409, resp.text
    assert "merchant" in resp.json()["detail"]
    assert await db_session.get(Category, "cat_held_by_alias") is not None


@pytest.mark.asyncio
async def test_a_saved_report_filter_blocks_the_hard_delete_and_its_absence_does_not(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _category(db_session, "cat_held_by_report")
    user = AuthUser(username="holders_1357_owner", password_hash="dummy_hash")
    db_session.add(user)
    await db_session.flush()
    template = ReportTemplate(
        id="tpl_1357", user_id=user.id, name="Held report 1357",
        config_json={"filters": {"exclude_category_ids": ["cat_held_by_report"]}, "widgets": []},
    )
    db_session.add(template)
    await db_session.commit()

    resp = await client.delete("/api/v1/categories/cat_held_by_report?hard=true")
    assert resp.status_code == 409, resp.text
    assert "saved report" in resp.json()["detail"]

    await db_session.delete(template)
    await db_session.commit()
    resp = await client.delete("/api/v1/categories/cat_held_by_report?hard=true")
    assert resp.status_code == 204, resp.text
