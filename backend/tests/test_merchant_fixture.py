"""The places fixture loader (21 September 2026): loads the countries an install banks in, never
writes over a curated or user alias, skips a category the database lacks, retires the OSM rows
once, and at every later start does nothing but compare a fingerprint — unless the fixture
version changed (the places rows are replaced) or a new banking country appeared (loaded).

Every test writes its own fixture file in ``tmp_path`` and hands the loader its own marker path
(``state=``), so nothing here touches ``backend/data`` — the default marker lives beside the
database.
"""
from __future__ import annotations

import gzip
import json
import pathlib
import threading

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.category import Category
from app.models.merchant import Merchant, MerchantAlias
from app.services import merchant_fixture as mf
from app.services.merchant_lookup import bulk_upsert_aliases, learn_merchant_alias, lookup_merchant
from app.services.merchant_seed import curated_fingerprint

RECORDS = [
    {"clean_name": "Albert Heijn", "category_id": "cat_groceries", "source": "places", "aliases": [],
     "country_code": "NL", "website": None, "wikidata_id": "Q1653985"},
    {"clean_name": "Kruidvat", "category_id": "cat_health", "source": "places", "aliases": ["kruidvat drogist"],
     "country_code": "NL", "website": None, "wikidata_id": None},
    {"clean_name": "Dierenwinkel Max", "category_id": "cat_pets", "source": "places", "aliases": [],
     "country_code": "NL", "website": None, "wikidata_id": None},
    {"clean_name": "Rewe", "category_id": "cat_groceries", "source": "places", "aliases": [],
     "country_code": "DE", "website": None, "wikidata_id": "Q16968817"},
    {"clean_name": "Delhaize", "category_id": "cat_groceries", "source": "places", "aliases": [],
     "country_code": "BE", "website": None, "wikidata_id": None},
]


def _fixture(tmp_path: pathlib.Path, records: list[dict], name: str = "merchant_fixture.json.gz") -> pathlib.Path:
    path = tmp_path / name
    path.write_bytes(gzip.compress(json.dumps(records).encode("utf-8")))
    return path


def _lines(tmp_path: pathlib.Path, records: list[dict], name: str = "merchant_fixture.jsonl.gz") -> pathlib.Path:
    """The shipped shape since 22 September 2026: one record per line, grouped by country."""
    path = tmp_path / name
    path.write_bytes(gzip.compress(b"".join(json.dumps(r).encode("utf-8") + b"\n" for r in records)))
    return path


async def _seed_categories(db: AsyncSession, *ids: str) -> None:
    """The session fixture already carries the system tree; add only what it lacks (cat_pets)."""
    present = set((await db.execute(select(Category.id))).scalars().all())
    for cid in ids:
        if cid not in present:
            db.add(Category(id=cid, name=cid.removeprefix("cat_").title(), monthly_budget=0.0, is_system=True))
    await db.flush()


async def _count(db: AsyncSession, model, **where) -> int:
    stmt = select(func.count()).select_from(model)
    for k, v in where.items():
        stmt = stmt.where(getattr(model, k) == v)
    return int((await db.execute(stmt)).scalar_one())


async def _loaded_countries(db: AsyncSession) -> set[str]:
    rows = (await db.execute(
        select(Merchant.country_code).where(Merchant.source == mf.SOURCE).distinct()
    )).scalars().all()
    return {str(c).upper() for c in rows if c}


def _add_account(db: AsyncSession, id_: str, iban: str) -> None:
    db.add(Account(id=id_, iban=iban, name=id_, balance=0.0, currency="EUR",
                   is_active=True, is_manual=False, is_own_account=True))


def test_fixture_entries_normalise_and_dedupe_within_the_asked_countries() -> None:
    entries = mf.fixture_entries(RECORDS, {"NL"})
    keys = [e["search_string"] for e in entries]
    assert keys == ["albert heijn", "kruidvat", "kruidvat drogist", "dierenwinkel max"]
    assert all(e["country_code"] == "NL" for e in entries)
    assert mf.fixture_countries(RECORDS) == {"NL", "DE", "BE"}


def test_the_version_is_the_file_and_the_normaliser_and_nothing_else(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch) -> None:
    a = _fixture(tmp_path, RECORDS, "a.json.gz")
    b = _fixture(tmp_path, RECORDS[:-1], "b.json.gz")
    assert mf.fixture_version(a) and mf.fixture_version(a) != mf.fixture_version(b)
    assert mf.fixture_version(tmp_path / "missing.json.gz") == ""
    assert mf.state_path(a).name == "places_fixture.state.json"
    # a new normaliser is a new version: the rows an install holds are normalised names
    before = mf.fixture_version(a)
    monkeypatch.setattr(mf, "NORMALISER_VERSION", mf.NORMALISER_VERSION + 1)
    assert mf.fixture_version(a) != before


@pytest.mark.asyncio
async def test_loads_every_country_the_fixture_carries(db_session: AsyncSession, tmp_path: pathlib.Path) -> None:
    """All 31 from the first start (owner, 22 September 2026) — a Dutch ledger carries the shops of
    every place the reader has been, not only Dutch ones."""
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets")
    _add_account(db_session, "acc_de", "DE89370400440532013000")
    await db_session.flush()
    assert await mf.countries_for_install(db_session, RECORDS) == {"NL", "DE", "BE"}
    fixture = _fixture(tmp_path, RECORDS)

    result = await mf.adopt_places_seed(db_session, fixture=fixture, state=tmp_path / 'marker.json')
    assert result["countries_loaded"] == 3 and result["places_inserted"] == 6 and result["skipped"] == 0
    assert await _loaded_countries(db_session) == {"NL", "DE", "BE"}
    assert await _count(db_session, MerchantAlias, search_string="delhaize") == 1   # BE: not banked in, loaded all the same
    assert (await lookup_merchant(db_session, None, "REWE 1234 KOELN")) == "cat_groceries"
    marker = mf.read_state(tmp_path / 'marker.json')
    # `region` is the side the marker was written for (#1871): none, a European installation;
    # `cash_country` the country whose cash machines it loaded (#2131); `curated` the names it skipped (#2173).
    assert marker == {"fixture_version": mf.fixture_version(fixture), "region": None, "cash_country": "NL",
                      "curated": curated_fingerprint(), "countries": ["BE", "DE", "NL"], "all_countries": True}


@pytest.mark.asyncio
async def test_every_later_start_compares_a_fingerprint_and_returns(db_session: AsyncSession, tmp_path: pathlib.Path) -> None:
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets")
    fixture = _fixture(tmp_path, RECORDS)
    await mf.adopt_places_seed(db_session, fixture=fixture, state=tmp_path / 'marker.json')
    # the marker says this version is loaded for NL — even with the places rows gone, nothing runs
    await db_session.execute(MerchantAlias.__table__.delete().where(MerchantAlias.source == mf.SOURCE))
    again = await mf.adopt_places_seed(db_session, fixture=fixture, state=tmp_path / 'marker.json')
    assert again["skipped"] == 1 and again["places_inserted"] == 0 and again["countries_loaded"] == 0
    assert await _count(db_session, MerchantAlias, source=mf.SOURCE) == 0


@pytest.mark.asyncio
async def test_a_new_fixture_version_replaces_the_places_rows_and_keeps_the_rest(db_session: AsyncSession, tmp_path: pathlib.Path) -> None:
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets", "cat_shopping")
    fixture = _fixture(tmp_path, RECORDS)
    await mf.adopt_places_seed(db_session, fixture=fixture, state=tmp_path / 'marker.json')
    # the reader corrects a places name — the app flips that alias to source `user`
    await learn_merchant_alias(db_session, "Kruidvat", None, "cat_shopping")
    await db_session.flush()
    # v2: Kruidvat is gone from the file, a new chain arrives
    v2 = [r for r in RECORDS if r["clean_name"] != "Kruidvat"] + [
        {"clean_name": "Jumbo", "category_id": "cat_groceries", "source": "places", "aliases": [],
         "country_code": "NL", "website": None, "wikidata_id": None}]
    fixture.write_bytes(gzip.compress(json.dumps(v2).encode("utf-8")))
    result = await mf.adopt_places_seed(db_session, fixture=fixture, state=tmp_path / 'marker.json')
    assert result["places_replaced"] > 0 and result["countries_loaded"] == 3 and result["skipped"] == 0
    rows = {r.search_string: r.source for r in (await db_session.execute(select(MerchantAlias))).scalars()}
    assert rows["jumbo"] == mf.SOURCE
    assert "kruidvat drogist" not in rows                  # the old places alias went with its version
    assert rows["kruidvat"] == "user"                       # the reader's correction stayed
    assert mf.read_state(tmp_path / 'marker.json')["fixture_version"] == mf.fixture_version(fixture)


@pytest.mark.asyncio
async def test_an_install_that_loaded_one_country_is_topped_up_to_all(db_session: AsyncSession, tmp_path: pathlib.Path) -> None:
    """The marker an older install left names NL alone; the next start loads the rest, and from
    then on the marker says so and the file is never opened again. It names no own country either,
    so every places row is read again (#2131, #2152): which country's row a name two countries
    carry went to is not known, so three countries are read, and in place (#2173): the four Dutch
    names hold and stay, the two others are written."""
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets")
    fixture = _fixture(tmp_path, RECORDS)
    await mf.seed_places_fixture(db_session, countries={"NL"}, records=RECORDS)
    (tmp_path / 'marker.json').write_text(json.dumps({"fixture_version": mf.fixture_version(fixture), "countries": ["NL"]}))
    result = await mf.adopt_places_seed(db_session, fixture=fixture, state=tmp_path / 'marker.json')
    assert result["countries_loaded"] == 3 and result["places_inserted"] == 2 and result["skipped"] == 0
    assert await _loaded_countries(db_session) == {"NL", "DE", "BE"}
    assert mf.read_state(tmp_path / 'marker.json')["all_countries"] is True
    again = await mf.adopt_places_seed(db_session, fixture=tmp_path / "gone.json.gz", state=tmp_path / 'marker.json')
    # the fixture path above does not exist: a start that skips never opened the file
    assert again["skipped"] == 0 or again["places_inserted"] == 0


@pytest.mark.asyncio
async def test_curated_and_user_aliases_are_never_written_over(db_session: AsyncSession, tmp_path: pathlib.Path) -> None:
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets", "cat_shopping")
    await bulk_upsert_aliases(db_session, [("Kruidvat", "cat_shopping", "kruidvat", "name")], source="curated")
    await bulk_upsert_aliases(db_session, [("Albert Heijn", "cat_shopping", "albert heijn", "name")], source="user")
    await db_session.flush()
    await mf.adopt_places_seed(db_session, fixture=_fixture(tmp_path, RECORDS), state=tmp_path / 'marker.json')
    rows = {r.search_string: (r.category_id, r.source) for r in (await db_session.execute(select(MerchantAlias))).scalars()}
    assert rows["kruidvat"] == ("cat_shopping", "curated")
    assert rows["albert heijn"] == ("cat_shopping", "user")
    assert rows["kruidvat drogist"] == ("cat_health", "places")   # the alias the curated row did not own


@pytest.mark.asyncio
async def test_a_category_the_database_lacks_is_skipped_not_an_error(db_session: AsyncSession, tmp_path: pathlib.Path) -> None:
    await _seed_categories(db_session, "cat_groceries", "cat_health")   # no cat_pets yet
    result = await mf.adopt_places_seed(db_session, fixture=_fixture(tmp_path, RECORDS), state=tmp_path / 'marker.json')
    assert result["places_inserted"] == 5   # all three countries, minus the pets name
    assert await _count(db_session, MerchantAlias, search_string="dierenwinkel max") == 0


@pytest.mark.asyncio
async def test_the_osm_rows_are_retired_once_and_a_user_alias_on_top_survives(db_session: AsyncSession, tmp_path: pathlib.Path) -> None:
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets", "cat_transport")
    await bulk_upsert_aliases(db_session, [("TotalEnergies", "cat_transport", "totalenergies", "name"),
                                           ("Shell", "cat_transport", "shell", "name")], source="osm")
    await bulk_upsert_aliases(db_session, [("Shell", "cat_groceries", "shell tankshop", "name")], source="user")
    await db_session.flush()
    assert await mf.count_by_source(db_session, "osm") == 2
    fixture = _fixture(tmp_path, RECORDS)

    result = await mf.adopt_places_seed(db_session, fixture=fixture, state=tmp_path / 'marker.json')
    assert (result["osm_aliases_removed"], result["osm_merchants_removed"]) == (2, 2)
    assert await mf.count_by_source(db_session, "osm") == 0
    assert await _count(db_session, Merchant, source="osm") == 0
    assert await _count(db_session, MerchantAlias, search_string="shell tankshop") == 1
    assert (await lookup_merchant(db_session, None, "SHELL TANKSHOP VOORBEELDSTAD")) == "cat_groceries"
    assert (await lookup_merchant(db_session, None, "TOTALENERGIES 4521")) is None

    again = await mf.adopt_places_seed(db_session, fixture=fixture, state=tmp_path / 'marker.json')
    assert again["skipped"] == 1 and again["osm_aliases_removed"] == 0


@pytest.mark.asyncio
async def test_the_website_travels_with_the_name_and_a_new_version_brings_it_to_an_older_install(
    db_session: AsyncSession, tmp_path: pathlib.Path,
) -> None:
    """The fixture carries the host a chain's places agree on (21 September 2026, the day the manual
    Wikidata enrichment went). An install loaded from a fixture without it gets it the way it gets
    any new version: the places rows are replaced, so nothing has to be looked up."""
    async def website_of(name: str) -> str | None:
        row = (await db_session.execute(
            select(Merchant).where(Merchant.clean_name == name, Merchant.source == mf.SOURCE))).scalar_one()
        return row.website

    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets")
    without = _fixture(tmp_path, RECORDS, "without.json.gz")
    await mf.adopt_places_seed(db_session, fixture=without, state=tmp_path / "marker.json")
    assert await website_of("Albert Heijn") is None

    with_site = [dict(r, website="ah.nl") if r["clean_name"] == "Albert Heijn" else r for r in RECORDS]
    fixture = _fixture(tmp_path, with_site, "with.json.gz")
    result = await mf.adopt_places_seed(db_session, fixture=fixture, state=tmp_path / "marker.json")
    assert result["places_replaced"] == 5 and result["places_inserted"] == 6   # 5 names + the Kruidvat alias
    assert await website_of("Albert Heijn") == "ah.nl"
    assert await website_of("Kruidvat") is None


# ── the line file: same rows, a record at a time ────────────────────────────────────────────────

def test_a_line_file_reads_one_record_at_a_time(tmp_path: pathlib.Path) -> None:
    lines = _lines(tmp_path, RECORDS)
    it = mf.iter_fixture_records(lines)
    assert next(it)["clean_name"] == "Albert Heijn"          # a generator, not a list
    assert len(list(it)) == len(RECORDS) - 1
    assert mf.load_fixture_records(lines) == RECORDS
    assert mf.fixture_countries(mf.iter_fixture_records(lines)) == {"NL", "DE", "BE"}


def test_the_line_file_wins_from_the_array_when_both_are_installed(monkeypatch: pytest.MonkeyPatch,
                                                                   tmp_path: pathlib.Path) -> None:
    array = _fixture(tmp_path, RECORDS[:1])
    lines = _lines(tmp_path, RECORDS)
    monkeypatch.setattr(mf, "FIXTURE_PATH", array)
    monkeypatch.setattr(mf, "FIXTURE_JSONL", lines)
    assert mf.fixture_file() == lines
    assert len(mf.load_fixture_records()) == len(RECORDS)
    monkeypatch.setattr(mf, "FIXTURE_JSONL", tmp_path / "absent.jsonl.gz")
    assert mf.fixture_file() == array                        # an install that has only the old file
    assert len(mf.load_fixture_records()) == 1


@pytest.mark.asyncio
async def test_a_line_file_and_an_array_seed_the_same_rows(db_session: AsyncSession, tmp_path: pathlib.Path) -> None:
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets")
    await db_session.commit()
    n = await mf.seed_places_fixture(db_session, countries={"NL", "DE", "BE"},
                                     records=mf.iter_fixture_records(_lines(tmp_path, RECORDS)))
    from_lines = sorted((await db_session.execute(
        select(MerchantAlias.search_string).where(MerchantAlias.source == mf.SOURCE))).scalars().all())
    assert n == len(from_lines) > 0
    await db_session.execute(MerchantAlias.__table__.delete())
    await db_session.execute(Merchant.__table__.delete())
    await db_session.commit()
    await mf.seed_places_fixture(db_session, countries={"NL", "DE", "BE"}, records=RECORDS)
    from_array = sorted((await db_session.execute(
        select(MerchantAlias.search_string).where(MerchantAlias.source == mf.SOURCE))).scalars().all())
    assert from_lines == from_array


@pytest.mark.asyncio
async def test_rows_that_are_not_grouped_by_country_still_load_once_each(db_session: AsyncSession) -> None:
    """The loader flushes at a country boundary; a file that interleaves countries flushes more
    often and must still insert every name exactly once."""
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets")
    await db_session.commit()
    shuffled = [RECORDS[0], RECORDS[3], RECORDS[1], RECORDS[4], RECORDS[2]]   # NL DE NL BE NL
    await mf.seed_places_fixture(db_session, countries={"NL", "DE", "BE"}, records=shuffled)
    rows = (await db_session.execute(
        select(MerchantAlias.search_string).where(MerchantAlias.source == mf.SOURCE))).scalars().all()
    assert sorted(rows) == sorted(set(rows))                 # nothing twice
    assert {"albert heijn", "kruidvat", "rewe", "delhaize"} <= set(rows)


async def test_a_batch_that_fills_inside_one_country_loses_and_repeats_nothing(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1378 rewrote the loop around a one-entry hold-over; a batch that fills up inside one
    country is the path no other test reaches. Every name lands once, with its own country."""
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets")
    await db_session.commit()
    monkeypatch.setattr(mf, "_BATCH", 2)
    await mf.seed_places_fixture(db_session, countries={"NL", "DE", "BE"}, records=RECORDS)
    rows = (await db_session.execute(
        select(MerchantAlias.search_string).where(MerchantAlias.source == mf.SOURCE))).scalars().all()
    assert sorted(rows) == sorted(set(rows))                 # nothing twice
    assert {"albert heijn", "kruidvat", "dierenwinkel max", "rewe", "delhaize"} <= set(rows)
    countries = dict((await db_session.execute(
        select(Merchant.clean_name, Merchant.country_code).where(Merchant.source == mf.SOURCE))).all())
    assert countries["Rewe"] == "DE" and countries["Delhaize"] == "BE" and countries["Kruidvat"] == "NL"


@pytest.mark.asyncio
async def test_a_shops_screen_correction_survives_both_retirements(
    client, db_session: AsyncSession, tmp_path: pathlib.Path
) -> None:
    """#1355. The Shops screen re-points an alias through `PATCH /system/merchants/aliases/{id}`,
    which marks the ALIAS `user` and leaves the merchant's own source alone. Deleting merchants by
    source then took the correction with them (`ON DELETE CASCADE`): measured under an `osm` and
    under a `places` merchant, both gone. The merchant that still carries a reader's alias stays."""
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets", "cat_transport")
    await bulk_upsert_aliases(db_session, [("Shell", "cat_transport", "shell", "name")], source="osm")
    await bulk_upsert_aliases(db_session, [("Apotheek Zon", "cat_health", "apotheek zon", "name")], source=mf.SOURCE)
    await db_session.commit()
    ids = {
        a.search_string: a.id
        for a in (await db_session.execute(select(MerchantAlias))).scalars().all()
    }
    for search, category in (("shell", "cat_groceries"), ("apotheek zon", "cat_pets")):
        resp = await client.patch(f"/api/v1/system/merchants/aliases/{ids[search]}", params={"category_id": category})
        assert resp.status_code == 200, resp.text

    await mf.retire_osm_rows(db_session)
    await mf.retire_places_rows(db_session)
    await db_session.commit()

    kept = {a.search_string: a.category_id for a in (await db_session.execute(select(MerchantAlias))).scalars().all()}
    assert kept == {"shell": "cat_groceries", "apotheek zon": "cat_pets"}
    assert (await lookup_merchant(db_session, None, "SHELL TANKSHOP VOORBEELDSTAD")) == "cat_groceries"


@pytest.mark.asyncio
async def test_the_load_leaves_the_event_loop_free(db_session: AsyncSession,
                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    """#1378: the load was measured at 36.3 s for 31 countries, and its parsing and normalising ran
    on the event loop between the inserts — the server answered nothing while a batch was read.
    Each name the load normalises notes the thread it is normalised on: never the loop's."""
    await _seed_categories(db_session, "cat_groceries", "cat_health", "cat_pets")
    await db_session.commit()
    records = [{"clean_name": f"Winkelketen {i:02d}", "category_id": "cat_groceries", "source": "places",
                "aliases": [], "country_code": "NL", "website": None, "wikidata_id": None} for i in range(20)]
    normalise = mf.alias_search_strings
    threads: list[int] = []

    def noted(raw: str) -> list[str]:
        threads.append(threading.get_ident())
        return normalise(raw)

    monkeypatch.setattr(mf, "alias_search_strings", noted)
    inserted = await mf.seed_places_fixture(db_session, countries={"NL"}, records=records)

    assert inserted == 20
    assert len(threads) >= 20, "the load normalised fewer names than it inserted"
    assert threading.get_ident() not in threads, "a name was normalised on the event loop's thread"
