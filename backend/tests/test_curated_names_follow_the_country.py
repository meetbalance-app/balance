"""The curated names follow the installation's country (#2152).

An installation in the United States or Canada seeds the American list beside the Dutch one (#1798),
and the seed only ever added: after a change to a European country the American names stayed and
kept matching ("WALMART", "TARGET"), and `PUT /region` scheduled no seed for a country without data
of its own. The seed now retires every curated name the installation's lists no longer carry, the
start asks for it when there is one, and a change of side schedules it. A name the reader corrected
is theirs (source `user`) and stays.
"""
from __future__ import annotations

import asyncio
import pathlib

import pytest
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app import main
from app.core.config import apply_db_overrides
from app.data.shipped_categories import SHIPPED_CATEGORIES
from app.models.category import Category
from app.models.merchant import Merchant, MerchantAlias
from app.services import merchant_fixture as mf
from app.services import merchant_seed, places_model
from app.services.merchant_lookup import learn_merchant_alias, lookup_merchant
from scripts import init_db
from tests.schema_template import create_schema
from tests.test_american_categories import fresh_install
from tests.test_merchant_fixture import _lines
from tests.test_otto_is_the_german_shop import _place, installed_in

pytestmark = pytest.mark.asyncio


def _names(country: str) -> set[str]:
    return {ns for _name, _cat, ns, _type in merchant_seed._curated_entries(country)}


def _american_shops() -> set[str]:
    """The shops of the American list every name of which the Dutch list lacks."""
    dutch = _names("NL")
    entries = merchant_seed._curated_entries("US")
    return {name for name, _c, ns, _t in entries if ns not in dutch} - {name for name, _c, ns, _t in entries if ns in dutch}


async def test_the_american_names_go_when_the_installation_moves_to_europe() -> None:
    american_only = _names("US") - _names("NL")
    async with fresh_install() as db:
        with installed_in("US"):
            await merchant_seed.seed_curated_merchants(db)
            await learn_merchant_alias(db, "Walmart", None, "cat_shopping")
            await db.commit()
        with installed_in("NL"):
            asked = await merchant_seed.curated_seed_needed(db)
            await merchant_seed.seed_curated_merchants(db)
            await db.commit()
            curated = set((await db.scalars(
                select(MerchantAlias.search_string).where(MerchantAlias.source == "curated"))).all())
            american_shops = await db.scalar(select(func.count()).select_from(Merchant).where(
                Merchant.source == "curated", Merchant.clean_name.in_(_american_shops())))
            assert {
                "asked": asked, "american names left": sorted(american_only & curated)[:5],
                "dutch names in": _names("NL") <= curated | {"walmart"}, "american shops left": american_shops,
                "the reader's walmart": await lookup_merchant(db, None, "WALMART"),
                "target": await lookup_merchant(db, None, "TARGET"),
                "asked again": await merchant_seed.curated_seed_needed(db),
            } == {
                "asked": True, "american names left": [], "dutch names in": True, "american shops left": 0,
                "the reader's walmart": "cat_shopping", "target": None, "asked again": False,
            }


async def test_a_change_of_side_schedules_the_curated_seed(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    scheduler = AsyncIOScheduler()
    scheduler.start(paused=True)
    monkeypatch.setattr(main, "_active_scheduler", scheduler)
    try:
        scheduled = {}
        for country in ("US", "NL", "DE"):
            assert (await client.put("/api/v1/region", json={"country": country})).status_code == 200
            scheduled[country] = scheduler.get_job("regional_merchant_seed") is not None
            if scheduled[country]:
                scheduler.remove_job("regional_merchant_seed")
        assert scheduled == {"US": True, "NL": True, "DE": False}
    finally:
        scheduler.shutdown(wait=False)
        apply_db_overrides({})


@pytest.mark.parametrize("loader", ["the places job", "init_db"])
async def test_a_name_the_american_list_held_is_the_places_after_the_move(
    loader: str, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The places loader skips a name the database holds, so a European place the American list held
    ("Home Depot") was skipped by the reload of the move, and then retired with the list: filed by
    nothing. The names the lists no longer carry go before the places load, in both loaders."""
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'balance.db'}")
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    async with engine.begin() as conn:
        await conn.run_sync(create_schema)
    async with sessions() as db:
        db.add_all(Category(id=cid, name=name, parent_id=parent, icon=icon, is_system=is_system)
                   for cid, name, parent, icon, is_system in SHIPPED_CATEGORIES)
        await db.commit()
    monkeypatch.setattr(mf, "FIXTURE_JSONL", _lines(tmp_path, [_place("Home Depot", "cat_shopping", "NL")]))
    monkeypatch.setattr(main, "AsyncSessionLocal", sessions)
    monkeypatch.setattr(main, "_merchant_list_writer", asyncio.Lock(), raising=False)
    monkeypatch.setattr(init_db, "engine", engine)

    async def _not_calibrated(_session: AsyncSession) -> dict[str, object]:
        return {"calibrated": False, "threshold": None, "rows": 0}

    monkeypatch.setattr(places_model, "calibrate", _not_calibrated)
    try:
        with installed_in("US"):
            async with sessions() as db:
                await mf.adopt_places_seed(db)
                await merchant_seed.seed_curated_merchants(db)
                await db.commit()
                assert await lookup_merchant(db, None, "HOME DEPOT") == "cat_home"
        with installed_in("NL"):
            if loader == "init_db":
                await init_db.seed_merchants_from_fixture()
            else:
                await main._scheduled_places_seed_adoption()
            async with sessions() as db:
                assert await lookup_merchant(db, None, "HOME DEPOT") == "cat_shopping"
    finally:
        await engine.dispose()
