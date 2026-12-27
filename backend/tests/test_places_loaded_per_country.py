"""The places loader says a country is loaded once its last row is in, and a correction no longer
costs a shipped name for good (#1585).

A country counted as loaded as soon as one merchant of it carried ``source='places'``. A merchant
whose name the reader corrected in the Shops screen stays through a retirement (#1355), with that
source and its country, so at the next version its country was not loaded again; a first load
stopped between two batches of one country counted as complete; and the OSM merchant a correction
keeps turned the fast path off for good. Its own file rather than the end of
``test_merchant_fixture.py``, whose helpers it borrows.
"""
from __future__ import annotations

import asyncio
import pathlib
import sqlite3
from collections.abc import Callable
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.models.merchant import MerchantAlias
from app.services import categorization_reset as reset
from app.services import merchant_fixture as mf
from app.services.merchant_lookup import bulk_upsert_aliases, learn_merchant_alias
from app.services.merchant_seed import curated_fingerprint
from scripts import init_db
from tests.schema_template import create_schema
from tests.test_merchant_fixture import RECORDS, _lines, _seed_categories

JUMBO = {"clean_name": "Jumbo", "category_id": "cat_groceries", "source": "places", "aliases": [],
         "country_code": "NL", "website": None, "wikidata_id": None}


async def _names(db: AsyncSession) -> dict[str, tuple[str, str]]:
    """Every alias as ``search string -> (source, category)``, read as columns: a row the loader
    deleted and inserted again is never answered from the session's identity map."""
    rows = await db.execute(
        select(MerchantAlias.search_string, MerchantAlias.source, MerchantAlias.category_id))
    return {search: (source, category) for search, source, category in rows.all()}


async def _correct_in_the_shops_screen(client: AsyncClient, db: AsyncSession, search: str,
                                       category_id: str) -> None:
    alias_id = (await db.execute(
        select(MerchantAlias.id).where(MerchantAlias.search_string == search))).scalar_one()
    resp = await client.patch(f"/api/v1/system/merchants/aliases/{alias_id}", params={"category_id": category_id})
    assert resp.status_code == 200, resp.text


def _stop_at(monkeypatch: pytest.MonkeyPatch, name: str, read: int = 1) -> Callable[[str], list[str]]:
    """The process stops while the loader reads ``name`` for the ``read``-th time; what it committed
    before stays. Returns the real normaliser, for the start after it."""
    real = mf.alias_search_strings
    reads = 0

    def stopping(raw: str) -> list[str]:
        nonlocal reads
        reads += raw == name
        if reads == read and raw == name:
            raise RuntimeError("the process stopped here")
        return real(raw)

    monkeypatch.setattr(mf, "alias_search_strings", stopping)
    return real


def _broken_deflate(tmp_path: pathlib.Path) -> pathlib.Path:
    """A line file with a second gzip member that opens a deflate block of a type that does not
    exist: every record of the first member reads, and then `zlib.error` is raised, which is no
    OSError, EOFError or ValueError."""
    path = _lines(tmp_path, RECORDS)
    path.write_bytes(path.read_bytes() + b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x00\xff\x07" + bytes(32))
    return path


@pytest.mark.asyncio
async def test_a_shops_screen_correction_does_not_keep_its_country_from_the_next_version(
    client: AsyncClient, db_session: AsyncSession, tmp_path: pathlib.Path
) -> None:
    """The issue's own case: a name corrected in the Shops screen, then a version that gives that
    chain another name and brings a new NL chain. Every NL name is there after it, and the start
    after that is the fast one."""
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets", "cat_shopping")
    marker = tmp_path / "marker.json"
    await mf.adopt_places_seed(db_session, fixture=_lines(tmp_path, RECORDS), state=marker)
    await _correct_in_the_shops_screen(client, db_session, "albert heijn", "cat_shopping")

    v2 = [dict(r, aliases=["albert heijn to go"]) if r["clean_name"] == "Albert Heijn" else r for r in RECORDS]
    v2.insert(3, JUMBO)   # behind the other NL rows: the file is grouped by country
    fixture = _lines(tmp_path, v2)
    result = await mf.adopt_places_seed(db_session, fixture=fixture, state=marker)

    assert result["places_replaced"] > 0 and result["countries_loaded"] == 3
    names = await _names(db_session)
    assert names["albert heijn"] == ("user", "cat_shopping")        # the correction stays
    for name in ("kruidvat", "kruidvat drogist", "dierenwinkel max", "albert heijn to go", "jumbo",
                 "rewe", "delhaize"):
        assert names.get(name, ("missing", ""))[0] == mf.SOURCE, name
    assert (await mf.adopt_places_seed(db_session, fixture=fixture, state=marker))["skipped"] == 1


@pytest.mark.asyncio
async def test_a_first_load_stopped_inside_a_country_finishes_it_at_the_next_start(
    db_session: AsyncSession, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The rows go in per batch, so a stop between two batches of one country left part of it in,
    and the next start counted that country as loaded and never looked at it again. The loader reads
    the own country's names once before it loads (#2152), so the stop is at the second read."""
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets")
    marker = tmp_path / "marker.json"
    fixture = _lines(tmp_path, RECORDS)
    monkeypatch.setattr(mf, "_BATCH", 2)
    real = _stop_at(monkeypatch, "Dierenwinkel Max", read=2)
    with pytest.raises(RuntimeError):
        await mf.adopt_places_seed(db_session, fixture=fixture, state=marker)
    names = await _names(db_session)
    assert {"albert heijn", "kruidvat"} <= set(names) and "dierenwinkel max" not in names   # one NL batch

    monkeypatch.setattr(mf, "alias_search_strings", real)
    result = await mf.adopt_places_seed(db_session, fixture=fixture, state=marker)
    assert result["countries_loaded"] == 3
    assert {"kruidvat drogist", "dierenwinkel max", "rewe", "delhaize"} <= set(await _names(db_session))


@pytest.mark.asyncio
async def test_a_country_goes_into_the_marker_once_its_last_row_is_in(
    db_session: AsyncSession, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stop in the third country keeps what the first ones finished: the marker names them, and
    the next start loads only what is left."""
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets")
    marker = tmp_path / "marker.json"
    fixture = _lines(tmp_path, RECORDS)
    real = _stop_at(monkeypatch, "Delhaize")
    with pytest.raises(RuntimeError):
        await mf.adopt_places_seed(db_session, fixture=fixture, state=marker)
    # NL is in; DE's one row was read but not written, because the stop came while reading BE's
    assert mf.read_state(marker) == {"fixture_version": mf.fixture_version(fixture), "region": None, "cash_country": "NL",
                                     "curated": curated_fingerprint(), "countries": ["NL"]}

    monkeypatch.setattr(mf, "alias_search_strings", real)
    result = await mf.adopt_places_seed(db_session, fixture=fixture, state=marker)
    assert result["countries_loaded"] == 2 and result["places_inserted"] == 2
    assert mf.read_state(marker)["all_countries"] is True


@pytest.mark.asyncio
async def test_a_file_not_grouped_by_country_names_a_country_only_when_the_stream_leaves_it(
    db_session: AsyncSession,
) -> None:
    """A country the stream comes back to is not loaded until it leaves that country again."""
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets")
    await db_session.commit()
    shuffled = [RECORDS[0], RECORDS[3], RECORDS[1], RECORDS[4], RECORDS[2]]   # NL DE NL BE NL
    told: list[set[str]] = []
    await mf.seed_places_fixture(db_session, countries={"NL", "DE", "BE"}, records=shuffled,
                                 on_loaded=told.append)
    assert told == [{"NL"}, {"DE"}, {"DE", "NL"}, {"BE", "DE"}, {"BE", "DE", "NL"}]


@pytest.mark.asyncio
async def test_an_osm_merchant_kept_for_a_correction_leaves_the_fast_path_on(
    client: AsyncClient, db_session: AsyncSession, tmp_path: pathlib.Path
) -> None:
    """The retirement keeps an OSM merchant a correction points at (#1355), and the marker check
    counted OSM merchants: every start after it read the whole file again."""
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets", "cat_transport")
    await bulk_upsert_aliases(db_session, [("Shell", "cat_transport", "shell", "name")], source="osm")
    await db_session.commit()
    await _correct_in_the_shops_screen(client, db_session, "shell", "cat_groceries")
    marker = tmp_path / "marker.json"
    fixture = _lines(tmp_path, RECORDS)

    first = await mf.adopt_places_seed(db_session, fixture=fixture, state=marker)
    assert first["osm_merchants_removed"] == 0 and await mf.count_by_source(db_session, "osm") == 1
    assert (await mf.adopt_places_seed(db_session, fixture=fixture, state=marker))["skipped"] == 1


@pytest.mark.asyncio
async def test_forgetting_keeps_a_chains_other_names_and_puts_the_rest_back_at_once(
    client: AsyncClient, db_session: AsyncSession, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A correction takes a shipped name over in place, so forgetting it took the name along. One
    learned from a transaction marks the merchant `user` as well, and forgetting deleted that
    merchant with the chain's other shipped names on it. The names come back before the reset ends,
    not at the next start (#1889): a tester's Re-sort right after it filed them nowhere."""
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets", "cat_shopping")
    ledger = tmp_path / "ledger.db"
    sqlite3.connect(ledger).close()
    marker = mf.state_path(database_url=f"sqlite:///{ledger}")   # beside the ledger, where the reset looks
    fixture = _lines(tmp_path, RECORDS)
    monkeypatch.setattr(mf, "FIXTURE_JSONL", fixture)  # the fixture this installation ships
    await mf.adopt_places_seed(db_session, fixture=fixture, state=marker)
    await _correct_in_the_shops_screen(client, db_session, "albert heijn", "cat_shopping")
    await learn_merchant_alias(db_session, "Kruidvat", None, "cat_shopping")
    await db_session.commit()

    await reset.reset_categorisation(db_session, level="learning", database_url=f"sqlite:///{ledger}")
    names = await _names(db_session)
    assert names["kruidvat drogist"] == (mf.SOURCE, "cat_health")     # the chain's other name stays
    # Back at once, from the curated list (a places-only name comes back from the fixture:
    # `test_shipped_rules.py`). What the Shops screen re-pointed is no correction and stays (#1967).
    assert names["albert heijn"] == ("user", "cat_shopping")
    assert names["kruidvat"] == ("curated", "cat_personal_care")
    assert (await mf.adopt_places_seed(db_session, fixture=fixture, state=marker))["skipped"] == 1


@pytest.mark.asyncio
async def test_a_marker_the_backend_cannot_write_does_not_stop_starting_over(
    db_session: AsyncSession, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Forget empties the marker after the reset's first commit, and `all` files the ledger again
    after that. A marker the backend cannot write (a file root left beside the database) stopped the
    task there: the rules gone, every row Uncategorised, and nothing filed again."""
    ledger = tmp_path / "ledger.db"
    sqlite3.connect(ledger).close()
    marker = mf.state_path(database_url=f"sqlite:///{ledger}")
    marker.write_text('{"fixture_version": "v1", "countries": ["NL"], "all_countries": true}', encoding="utf-8")
    await learn_merchant_alias(db_session, "Firma Q", None, "cat_groceries")
    await db_session.commit()
    real_write = pathlib.Path.write_text

    def refuse_the_marker(self: pathlib.Path, *args: Any, **kwargs: Any) -> int:
        if self == marker:
            raise PermissionError("owned by root")
        return real_write(self, *args, **kwargs)

    monkeypatch.setattr(pathlib.Path, "write_text", refuse_the_marker)
    phases: list[str] = []
    out = await reset.reset_categorisation(
        db_session, level="all", database_url=f"sqlite:///{ledger}", on_phase=phases.append)

    assert phases == ["backup", "clear", "transfers", "categories"]
    assert out["aliases_removed"] == 1
    assert mf.read_state(marker)["countries"] == ["NL"]


@pytest.mark.asyncio
async def test_a_broken_deflate_block_keeps_the_places_already_loaded(
    db_session: AsyncSession, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(mf, "fixture_state", "pending")
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets")
    marker = tmp_path / "marker.json"
    await mf.adopt_places_seed(db_session, fixture=_lines(tmp_path, RECORDS, "good.jsonl.gz"), state=marker)
    before = await mf.count_by_source(db_session, mf.SOURCE)

    result = await mf.adopt_places_seed(db_session, fixture=_broken_deflate(tmp_path), state=marker)
    assert result["places_replaced"] == 0 and mf.fixture_state == "unreadable"
    assert await mf.count_by_source(db_session, mf.SOURCE) == before


def test_init_db_goes_on_over_a_broken_fixture(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`init_db` runs before the backend at every start, and a broken deflate block went up through
    it: the unit failed, and systemd started it again, and again. The migrations have run by then,
    and the curated names the lists no longer carry are read before the places (#2152)."""
    monkeypatch.setattr(mf, "FIXTURE_JSONL", _broken_deflate(tmp_path))
    monkeypatch.setattr(mf, "fixture_state", "pending")
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'balance.db'}")

    async def migrated() -> None:
        async with engine.begin() as conn:
            await conn.run_sync(create_schema)
        await engine.dispose()

    asyncio.run(migrated())
    monkeypatch.setattr(init_db, "engine", engine)

    asyncio.run(init_db.seed_merchants_from_fixture())

    assert "could not be read" in capsys.readouterr().out
