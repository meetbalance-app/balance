"""A shop name two countries carry is the installation's own country's (#2152).

The loader keeps one set of the names already taken across every country, in the file's order, so
for a name two countries carry the first country in the file decided its category on every
installation: "Sports Direct" is clothing in Austria and sport in the Netherlands, and a Dutch
installation filed it as clothing. #2131 made the own country's row win for a cash machine alone.
Measured on the shipped fixture on 6 October 2026: 134 of a Dutch installation's own places names
that the curated list does not carry were another country's row under another category.

The own country's names are held for its own records on every pass, so a fresh load, a load resumed
halfway and the gate's entries agree, and a change of country loads the places again, so the
installation answers as one installed there from the start.
"""
from __future__ import annotations

import asyncio
import json
import pathlib

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app import main
from app.data.shipped_categories import SHIPPED_CATEGORIES
from app.models.category import Category
from app.services import merchant_fixture as mf
from app.services import merchant_seed, places_model
from app.services.merchant_lookup import lookup_merchant
from tests.schema_template import create_schema
from tests.test_american_categories import fresh_install
from tests.test_merchant_fixture import _lines
from tests.test_otto_is_the_german_shop import _place, installed_in

#: In the file's order: Austria before the Netherlands, and Germany carries no row of the name.
SPORTS_DIRECT = [
    _place("Sports Direct", "cat_clothing", "AT"),
    _place("Rewe", "cat_groceries", "DE"),
    _place("Sports Direct", "cat_sport", "NL"),
]
EXPECTED = {"NL": "cat_sport", "AT": "cat_clothing", "DE": "cat_clothing"}


async def _filed(install: AsyncSession, country: str, fixture: pathlib.Path, marker: pathlib.Path) -> str | None:
    with installed_in(country):
        await mf.adopt_places_seed(install, fixture=fixture, state=marker)
        return await lookup_merchant(install, None, "SPORTS DIRECT")


@pytest.mark.asyncio
async def test_a_name_two_countries_carry_is_the_own_countrys_row(tmp_path: pathlib.Path) -> None:
    fixture = _lines(tmp_path, SPORTS_DIRECT)
    filed = {}
    for country in EXPECTED:
        async with fresh_install() as install:
            filed[country] = await _filed(install, country, fixture, tmp_path / f"{country}.json")
    assert filed == EXPECTED


def test_the_gates_entries_give_the_name_to_the_same_row() -> None:
    filed = {country: {e["search_string"]: e["category_id"] for e in mf.fixture_entries(
        SPORTS_DIRECT, {"AT", "DE", "NL"}, cash_country=country)}["sports direct"] for country in EXPECTED}
    assert filed == EXPECTED


@pytest.mark.asyncio
async def test_a_load_stopped_after_the_first_country_gives_the_name_to_the_own_row(tmp_path: pathlib.Path) -> None:
    fixture, marker = _lines(tmp_path, SPORTS_DIRECT), tmp_path / "halfway.json"
    async with fresh_install() as install:
        await mf.seed_places_fixture(install, countries={"AT"}, records=SPORTS_DIRECT, cash_country="NL",
                                     own_names=mf.own_country_names(SPORTS_DIRECT, "NL"))
        marker.write_text(json.dumps({"fixture_version": mf.fixture_version(fixture), "region": None,
                                      "cash_country": "NL", "countries": ["AT"]}), encoding="utf-8")
        assert await _filed(install, "NL", fixture, marker) == "cat_sport"


@pytest.mark.asyncio
async def test_a_change_of_country_gives_the_name_to_the_new_countrys_row(tmp_path: pathlib.Path) -> None:
    fixture, marker = _lines(tmp_path, SPORTS_DIRECT), tmp_path / "marker.json"
    async with fresh_install() as install:
        assert [await _filed(install, country, fixture, marker) for country in ("NL", "AT", "NL")] == [
            "cat_sport", "cat_clothing", "cat_sport"]
        assert await lookup_merchant(install, None, "REWE") == "cat_groceries"
        assert (await mf.adopt_places_seed(install, fixture=fixture, state=marker))["skipped"] == 1


@pytest.mark.asyncio
async def test_a_change_of_country_keeps_the_curated_category_of_a_name_the_places_carry(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The start loads the places and then the curated list, which re-files a places name it carries
    under its own category ("Adidas": clothing, where the places say sport). A change of country
    loads every places row again, and the places job then gives the list's category back itself:
    on a change within Europe no seed is scheduled, and where one is, it may run first."""
    engine = create_async_engine("sqlite+aiosqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(create_schema)
    sessions = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    async with sessions() as db:
        db.add_all(Category(id=cid, name=name, parent_id=parent, icon=icon, is_system=is_system)
                   for cid, name, parent, icon, is_system in SHIPPED_CATEGORIES)
        await db.commit()
    monkeypatch.setattr(main, "AsyncSessionLocal", sessions)
    monkeypatch.setattr(main, "_merchant_list_writer", asyncio.Lock(), raising=False)
    monkeypatch.setattr(mf, "FIXTURE_JSONL", _lines(tmp_path, [_place("Adidas", "cat_sport", "NL"), *SPORTS_DIRECT]))

    async def _not_calibrated(_session: AsyncSession) -> dict[str, object]:
        return {"calibrated": False, "threshold": None, "rows": 0}

    monkeypatch.setattr(places_model, "calibrate", _not_calibrated)
    try:
        with installed_in("NL"):
            await main._scheduled_places_seed_adoption()
            await main._scheduled_first_run_seed()
        with installed_in("AT"):
            await main._scheduled_places_seed_adoption()
        async with sessions() as db:
            assert {name: await lookup_merchant(db, None, name) for name in ("ADIDAS", "SPORTS DIRECT")} == {
                "ADIDAS": "cat_clothing", "SPORTS DIRECT": "cat_clothing"}
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_a_reset_puts_the_places_back_without_loading_every_row_again(tmp_path: pathlib.Path) -> None:
    """A categorisation reset empties the marker's countries and runs the curated seed, then the
    places loader (`categorization_reset.restore_shipped_names`). The emptied marker keeps the own
    country, so the loader only puts back what is missing and the curated list's category stays."""
    fixture, marker = _lines(tmp_path, [_place("Adidas", "cat_sport", "NL"), *SPORTS_DIRECT]), tmp_path / "marker.json"
    with installed_in("NL"):
        async with fresh_install() as install:
            await mf.adopt_places_seed(install, fixture=fixture, state=marker)
            await merchant_seed.seed_curated_merchants(install)
            await install.commit()
            mf.refill_at_next_start(marker)
            result = await mf.adopt_places_seed(install, fixture=fixture, state=marker)
            assert (result["places_retired"], result["places_replaced"], result["countries_loaded"]) == (0, 0, 3)
            assert await lookup_merchant(install, None, "ADIDAS") == "cat_clothing"
