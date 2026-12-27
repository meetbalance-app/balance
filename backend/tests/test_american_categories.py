"""The American categories (#1798): which installation loads them, what they are, and when they
arrive.

The owner's issue (29 September 2026): credit cards central — the monthly payment from checking is a
transfer to the card, not an expense, and the card's interest and annual fee are an item of their
own; 401(k), IRA and HSA are saving, not spending; property tax, sales tax, tips, a car payment and a
student loan have a place. Which of it is loaded follows the installation's country, and a Dutch
installation keeps exactly the tree it has. The merchant list, the words and the payment rails that
come with it have their own files: `test_american_merchant_list.py`, `test_american_words.py`,
`test_american_payment_channels.py`; the measured ledger is `test_the_american_ledger.py`.
"""
from __future__ import annotations

from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.config import apply_db_overrides
from app.data.shipped_categories import EXCLUDED_FROM_CASHFLOW, SHIPPED_CATEGORIES
from app.models.category import Category
from tests.schema_template import create_schema

#: The American set, by id and parent, as the issue lists it.
_AMERICAN = {
    "cat_transfers": None,
    "cat_card_payment": "cat_transfers",
    "cat_card_fees": "cat_fixed_costs",
    "cat_car_payment": "cat_fixed_costs",
    "cat_student_loan": "cat_fixed_costs",
    "cat_sales_tax": "cat_fixed_costs",
    "cat_property_tax": "cat_wonen",
    "cat_tips": "cat_dining",
    "cat_retirement": "cat_savings",
    "cat_hsa": "cat_savings",
}


@contextmanager
def american_country() -> Iterator[None]:
    """An installation in the United States, the way the settings layer loads one."""
    apply_db_overrides({"INSTALLATION_COUNTRY": "US", "INSTALLATION_TIMEZONE": "America/New_York"})
    try:
        yield
    finally:
        apply_db_overrides({})


@asynccontextmanager
async def fresh_install() -> AsyncIterator[AsyncSession]:
    """A fresh installation: the shipped tree the migrations build, nothing else."""
    engine = create_async_engine(
        "sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    try:
        async with engine.begin() as conn:
            await conn.run_sync(create_schema)
        maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
        async with maker() as session:
            for cid, name, parent, icon, is_system in SHIPPED_CATEGORIES:
                session.add(Category(
                    id=cid, name=name, parent_id=parent, icon=icon, is_system=is_system,
                    is_excluded_from_cashflow=cid in EXCLUDED_FROM_CASHFLOW,
                ))
            await session.commit()
            yield session
    finally:
        await engine.dispose()


@pytest.fixture
def american() -> Iterator[None]:
    with american_country():
        yield


@pytest.fixture
async def install() -> AsyncIterator[AsyncSession]:
    async with fresh_install() as session:
        yield session


async def _tree(session: AsyncSession) -> dict[str, tuple[str | None, bool]]:
    return {
        c.id: (c.parent_id, c.is_excluded_from_cashflow)
        for c in (await session.execute(select(Category))).scalars()
    }


# ── the country decides ────────────────────────────────────────────────────────────────────────


def test_the_american_variant_is_loaded_in_the_united_states_and_canada() -> None:
    from app.core import region

    assert region.categorisation_region("US") == "us"
    assert region.categorisation_region("CA") == "us"
    for country in ("NL", "GB", "DE", "MX"):
        assert region.categorisation_region(country) is None, country
    assert region.categorisation_region() is None, "an installation that never chose is Dutch"


# ── the category set ───────────────────────────────────────────────────────────────────────────


async def test_an_american_installation_gets_the_american_categories(install: AsyncSession, american: None) -> None:
    from app.services.regional_categories import ensure_regional_categories

    added = await ensure_regional_categories(install)
    await install.commit()
    tree = await _tree(install)
    assert set(added) == set(_AMERICAN)
    for cid, parent in _AMERICAN.items():
        assert tree[cid][0] == parent, cid
    # The payment to the card is a transfer to it, not an expense: out of every cash-flow figure.
    assert tree["cat_transfers"][1] and tree["cat_card_payment"][1]
    # Interest and the annual fee, the loans, the taxes and the tips are spending; saving is saving.
    for cid in set(_AMERICAN) - {"cat_transfers", "cat_card_payment"}:
        assert not tree[cid][1], cid
    # Asked again, nothing more: it only adds what is missing.
    assert await ensure_regional_categories(install) == []


async def test_a_reader_category_of_the_same_name_is_kept(install: AsyncSession, american: None) -> None:
    """The name is unique: a category of the reader's own called "Tips" stays, and the shipped
    one that would collide with it is left out rather than renamed or merged."""
    from app.services.regional_categories import ensure_regional_categories

    install.add(Category(id="cat_0a1b2c3d", name="Tips", icon="tag"))
    await install.commit()
    added = await ensure_regional_categories(install)
    await install.commit()
    assert "cat_tips" not in added
    assert (await install.get(Category, "cat_0a1b2c3d")) is not None


async def test_a_dutch_installation_keeps_the_tree_it_has(install: AsyncSession) -> None:
    from app.services.regional_categories import ensure_regional_categories

    before = await _tree(install)
    assert await ensure_regional_categories(install) == []
    assert await _tree(install) == before


def test_a_shipped_american_category_is_shipped_only_where_it_is_loaded(american: None) -> None:
    from datetime import UTC, datetime

    from app.schemas.category import CategoryRead
    from app.schemas.money import base_context

    now = datetime.now(UTC)
    row = CategoryRead.model_validate(
        {"id": "cat_card_payment", "name": "Credit card payment", "is_system": False, "monthly_budget": 0.0,
         "base_currency": "USD", "created_at": now, "updated_at": now},
        context=base_context("USD"),
    )
    assert row.is_shipped
    apply_db_overrides({})
    assert not row.is_shipped, "on a Dutch installation it is the reader's to delete"


# ── choosing the country ─────────────────────────────────────────────────────────────────────



async def test_choosing_the_united_states_adds_the_categories_at_once(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The first start's setup and Settings both choose the country through `PUT /region`: the
    American categories are there when it answers, not at the next start."""
    try:
        assert (await client.put("/api/v1/region", json={"country": "US"})).status_code == 200
        ids = set((await db_session.execute(select(Category.id))).scalars())
        assert {"cat_transfers", "cat_card_payment", "cat_car_payment", "cat_student_loan"} <= ids
    finally:
        apply_db_overrides({})


async def test_a_regional_category_deleted_for_good_stays_deleted(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#2002: the start adds the rows a database lacks, so a hard delete of a regional category was
    undone at the next start (or the next `PUT /region`). A child, then its parent, and a leaf."""
    from app.services.regional_categories import (
        ensure_regional_categories,
        missing_regional_categories,
    )

    try:
        assert (await client.put("/api/v1/region", json={"country": "US"})).status_code == 200
        for cid in ("cat_tips", "cat_card_payment", "cat_transfers"):
            assert (await client.delete(f"/api/v1/categories/{cid}?hard=true")).status_code == 204, cid
        db_session.expire_all()
        assert await missing_regional_categories(db_session) == []
        assert await ensure_regional_categories(db_session) == []
        assert (await client.put("/api/v1/region", json={"country": "US"})).status_code == 200
        ids = set((await db_session.execute(select(Category.id))).scalars())
        assert not ids & {"cat_tips", "cat_card_payment", "cat_transfers"}
        # The rest of the set is untouched, and an archived one is still the reader's to bring back.
        assert {"cat_card_fees", "cat_car_payment", "cat_hsa"} <= ids
        assert (await client.delete("/api/v1/categories/cat_hsa")).status_code == 204
        db_session.expire_all()
        assert await ensure_regional_categories(db_session) == []
        hsa = await db_session.get(Category, "cat_hsa")
        assert hsa is not None and hsa.is_archived
    finally:
        apply_db_overrides({})


async def test_a_deleted_regional_category_is_recorded_once_and_only_when_regional(
    install: AsyncSession, american: None
) -> None:
    from app.models.app_setting import AppSetting
    from app.services.regional_categories import (
        DELETED_KEY,
        deleted_regional_ids,
        ensure_regional_categories,
        record_deleted_regional,
    )

    await ensure_regional_categories(install)
    await record_deleted_regional(install, "cat_tips")
    await record_deleted_regional(install, "cat_tips")
    await record_deleted_regional(install, "cat_0a1b2c3d")  # the reader's own: nothing to keep out
    await record_deleted_regional(install, "cat_groceries")  # the shipped tree: no start adds it
    assert await deleted_regional_ids(install) == frozenset({"cat_tips"})
    # A record that cannot be read keeps nothing out; it never stops the start.
    row = await install.get(AppSetting, DELETED_KEY)
    assert row is not None
    row.value = "not json"
    assert await deleted_regional_ids(install) == frozenset()


async def test_choosing_another_european_country_adds_none(client: AsyncClient, db_session: AsyncSession) -> None:
    try:
        before = set((await db_session.execute(select(Category.id))).scalars())
        assert (await client.put("/api/v1/region", json={"country": "DE"})).status_code == 200
        assert set((await db_session.execute(select(Category.id))).scalars()) == before
    finally:
        apply_db_overrides({})
