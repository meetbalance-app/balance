"""The places follow the installation's country: an American installation loads no European places
(#1871).

Measured on the synthetic American ledger (`scripts/measure_us_ledger.py`, 1,895 rows): with the
European places loaded, as every installation loaded them, 91.0 % right; without them 95.5 %.
"CHARLOTTE NC", "Maple Court" and "Charlotte Water" read as European place names. An installation
in the United States or Canada loads the places of those two countries; every other installation
keeps every other country, as before. The country is read when the loader runs, a change of it
schedules the loader at once, and the change retires the rows of the side the installation left.
Its own file rather than the end of ``test_merchant_fixture.py``, whose helpers it borrows.
"""
from __future__ import annotations

import asyncio
import pathlib
from collections.abc import Iterator

import pytest
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.config import apply_db_overrides
from app.models.app_setting import AppSetting
from app.models.merchant import Merchant, MerchantAlias
from app.services import merchant_fixture as mf
from app.services.merchant_lookup import bulk_upsert_aliases, learn_merchant_alias
from scripts import init_db
from tests.schema_template import create_schema
from tests.test_merchant_fixture import RECORDS, _lines, _seed_categories
from tests.test_places_loaded_per_country import _correct_in_the_shops_screen

KROGER = {"clean_name": "Kroger", "category_id": "cat_groceries", "source": "places", "aliases": [],
          "country_code": "US", "website": None, "wikidata_id": None}
TIM_HORTONS = {"clean_name": "Tim Hortons", "category_id": "cat_dining", "source": "places", "aliases": [],
               "country_code": "CA", "website": None, "wikidata_id": None}
#: The fixture of today (Europe) with the two American countries after it, grouped by country.
BOTH_SIDES = [*RECORDS, KROGER, TIM_HORTONS]
EUROPE = {"NL", "DE", "BE"}


@pytest.fixture
def american() -> Iterator[None]:
    """An installation in the United States, the way the settings layer loads one."""
    apply_db_overrides({"INSTALLATION_COUNTRY": "US"})
    try:
        yield
    finally:
        apply_db_overrides({})


async def _places_countries(db: AsyncSession) -> set[str]:
    """The countries this ledger holds a places ALIAS of — a merchant kept for a reader's correction
    is no places name any more."""
    rows = await db.execute(
        select(Merchant.country_code).join(MerchantAlias, MerchantAlias.merchant_id == Merchant.id)
        .where(MerchantAlias.source == mf.SOURCE).distinct())
    return {str(c) for c in rows.scalars()}


async def _names(db: AsyncSession) -> dict[str, str]:
    rows = await db.execute(select(MerchantAlias.search_string, MerchantAlias.source))
    return dict(rows.all())


@pytest.mark.asyncio
async def test_an_american_installation_loads_the_american_places_and_no_european_one(
    db_session: AsyncSession, tmp_path: pathlib.Path, american: None
) -> None:
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets", "cat_dining")
    fixture, marker = _lines(tmp_path, BOTH_SIDES), tmp_path / "marker.json"

    result = await mf.adopt_places_seed(db_session, fixture=fixture, state=marker)

    assert await _places_countries(db_session) == {"US", "CA"}
    assert result["countries_loaded"] == 2
    assert set(await _names(db_session)) == {"kroger", "tim hortons"}
    state = mf.read_state(marker)
    assert state["countries"] == ["CA", "US"] and state["all_countries"] and state["region"] == "us"


@pytest.mark.asyncio
async def test_a_fixture_without_american_places_loads_none_and_the_next_start_is_the_fast_one(
    db_session: AsyncSession, tmp_path: pathlib.Path, american: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Today's case: the fixture carries 31 European countries and no American one. The American
    installation loads nothing, and every start after it is a fingerprint, a marker read and two
    counts — the file is not opened, though the marker names no country."""
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets")
    fixture, marker = _lines(tmp_path, RECORDS), tmp_path / "marker.json"

    first = await mf.adopt_places_seed(db_session, fixture=fixture, state=marker)
    assert first["places_inserted"] == 0 and await _places_countries(db_session) == set()
    assert mf.read_state(marker)["countries"] == []

    def opened(*_a: object, **_k: object) -> Iterator[dict]:
        raise AssertionError("the fast path opened the fixture")

    monkeypatch.setattr(mf, "iter_fixture_records", opened)
    again = await mf.adopt_places_seed(db_session, fixture=fixture, state=marker)
    assert again["skipped"] == 1


@pytest.mark.asyncio
async def test_a_restored_european_ledger_under_an_american_marker_is_not_trusted(
    db_session: AsyncSession, tmp_path: pathlib.Path, american: None
) -> None:
    """The marker lives beside the database (#1383): a copy restored from the time the installation
    was Dutch holds European places under a marker that says "nothing to load". The ledger wins."""
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets")
    fixture, marker = _lines(tmp_path, RECORDS), tmp_path / "marker.json"
    await mf.adopt_places_seed(db_session, fixture=fixture, state=marker)
    apply_db_overrides({})
    await mf.adopt_places_seed(db_session, fixture=fixture, state=tmp_path / "dutch.json")
    assert await _places_countries(db_session) == EUROPE

    apply_db_overrides({"INSTALLATION_COUNTRY": "US"})
    again = await mf.adopt_places_seed(db_session, fixture=fixture, state=marker)
    assert again["skipped"] == 0 and await _places_countries(db_session) == set()


@pytest.mark.asyncio
async def test_a_change_from_nl_to_us_retires_the_european_places_and_back_loads_them(
    client: AsyncClient, db_session: AsyncSession, tmp_path: pathlib.Path
) -> None:
    """The reader's own names stay through both changes: a curated name, a chain's name they
    corrected on a transaction (alias and merchant become `user`; the chain's other shipped name
    goes) and one they corrected in the Shops screen (the alias becomes `user`, its places merchant
    stays for it, #1355)."""
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets", "cat_dining", "cat_shopping")
    fixture, marker = _lines(tmp_path, BOTH_SIDES), tmp_path / "marker.json"
    await bulk_upsert_aliases(db_session, [("Jumbo", "cat_groceries", "jumbo", "name")], source="curated")

    await mf.adopt_places_seed(db_session, fixture=fixture, state=marker)
    assert await _places_countries(db_session) == EUROPE
    await learn_merchant_alias(db_session, "Kruidvat", None, "cat_shopping")
    await db_session.commit()
    await _correct_in_the_shops_screen(client, db_session, "albert heijn", "cat_shopping")

    try:
        apply_db_overrides({"INSTALLATION_COUNTRY": "US"})
        to_us = await mf.adopt_places_seed(db_session, fixture=fixture, state=marker)
        assert await _places_countries(db_session) == {"US", "CA"}
        assert to_us["places_retired"] > 0 and to_us["places_replaced"] == 0
        names = await _names(db_session)
        assert names["jumbo"] == "curated" and names["kruidvat"] == "user" and names["albert heijn"] == "user"
        assert "rewe" not in names and "delhaize" not in names and "kruidvat drogist" not in names
        # The merchant the Shops-screen correction points at stays; every other European places
        # merchant goes.
        kept = (await db_session.execute(
            select(Merchant.clean_name).where(Merchant.source == mf.SOURCE, Merchant.country_code.in_(EUROPE))
        )).scalars().all()
        assert kept == ["Albert Heijn"]
        assert mf.read_state(marker)["region"] == "us"

        apply_db_overrides({"INSTALLATION_COUNTRY": "NL"})
        back = await mf.adopt_places_seed(db_session, fixture=fixture, state=marker)
        assert await _places_countries(db_session) == EUROPE
        assert back["countries_loaded"] == 3
        names = await _names(db_session)
        assert names["rewe"] == "places" and names["kruidvat drogist"] == "places"
        assert names["kruidvat"] == "user" and names["albert heijn"] == "user" and names["jumbo"] == "curated"
        assert "kroger" not in names and "tim hortons" not in names
        assert (await mf.adopt_places_seed(db_session, fixture=fixture, state=marker))["skipped"] == 1
    finally:
        apply_db_overrides({})


@pytest.mark.asyncio
async def test_another_european_country_keeps_the_places_it_has(
    db_session: AsyncSession, tmp_path: pathlib.Path
) -> None:
    """NL to DE is the same side, and an installation from before the marker named a side reads as
    the European one it was: the European places stay. They are read again, since a name two
    countries carry is now Germany's row and its cash machines are Germany's (#2131, #2152), in place:
    a row that holds is kept, so here, where no name moves, none goes (#2173). The start after that
    is the fast one."""
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets")
    fixture, marker = _lines(tmp_path, BOTH_SIDES), tmp_path / "marker.json"
    await mf.adopt_places_seed(db_session, fixture=fixture, state=marker)
    state = mf.read_state(marker)
    del state["region"]
    marker.write_text(__import__("json").dumps(state), encoding="utf-8")
    try:
        apply_db_overrides({"INSTALLATION_COUNTRY": "DE"})
        again = await mf.adopt_places_seed(db_session, fixture=fixture, state=marker)
        assert again["places_retired"] == 0 and again["countries_loaded"] == 3
        assert await _places_countries(db_session) == EUROPE
        assert (await mf.adopt_places_seed(db_session, fixture=fixture, state=marker))["skipped"] == 1
    finally:
        apply_db_overrides({})


@pytest.mark.asyncio
async def test_choosing_a_country_schedules_the_places_at_once(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first start's setup and Settings both choose the country through `PUT /region`; the
    places follow seconds later on the running scheduler, without a restart — both ways."""
    import app.main as main

    scheduler = AsyncIOScheduler()
    scheduler.start(paused=True)
    monkeypatch.setattr(main, "_active_scheduler", scheduler)
    try:
        assert (await client.put("/api/v1/region", json={"country": "US"})).status_code == 200
        assert scheduler.get_job("places_follow_country") is not None
        scheduler.remove_job("places_follow_country")
        assert (await client.put("/api/v1/region", json={"country": "NL"})).status_code == 200
        assert scheduler.get_job("places_follow_country") is not None
        scheduler.remove_job("places_follow_country")
        assert (await client.put("/api/v1/region", json={"timezone": "Europe/Berlin"})).status_code == 200
        assert scheduler.get_job("places_follow_country") is None
    finally:
        scheduler.shutdown(wait=False)
        apply_db_overrides({})


def test_init_db_reads_the_country_the_reader_chose(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`init_db` runs before the backend at every start, and the country chosen in Settings lives in
    the database (`app_settings`), not in `.env`. Read from the defaults it was the Netherlands, so
    every restart of an American installation loaded the European places the backend then retired."""
    database = tmp_path / "balance.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{database}")

    async def prepare() -> None:
        async with engine.begin() as conn:
            await conn.run_sync(create_schema)
        async with AsyncSession(engine) as db:
            await _seed_categories(db, "cat_groceries", "cat_health", "cat_pets")
            db.add(AppSetting(key="INSTALLATION_COUNTRY", value="US"))
            await db.commit()
        await engine.dispose()

    asyncio.run(prepare())
    monkeypatch.setattr(mf, "FIXTURE_JSONL", _lines(tmp_path, RECORDS))
    monkeypatch.setattr(init_db, "engine", engine)
    monkeypatch.setattr(init_db, "run_migrations", lambda: None)
    monkeypatch.setattr(init_db, "verify_database", lambda: asyncio.sleep(0))
    monkeypatch.setattr(init_db, "seed_curated_dictionary", lambda: asyncio.sleep(0))
    try:
        init_db.main()

        async def held() -> int:
            async with AsyncSession(engine) as db:
                n = await mf.count_by_source(db, mf.SOURCE)
            await engine.dispose()
            return n

        assert asyncio.run(held()) == 0
    finally:
        apply_db_overrides({})
