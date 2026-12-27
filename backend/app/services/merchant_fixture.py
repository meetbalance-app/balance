"""The places fixture — chain merchants from Overture Maps and Foursquare, shipped with Balance.

``backend/data/merchant_fixture.jsonl.gz`` carries the alias-eligible chains of the places
pipeline for all 31 countries the bank connection knows (Overture Maps Places and
Foursquare OS Places), one file, ``source='places'``, ``country_code`` per record;
``backend/data/NOTICE-places.md`` says what it ships and under which terms.

The long tail of single-location places is deliberately NOT here: a one-word local name matches
every statement line that carries the word, so it agrees with the ledger far less often.

Five rules the loader keeps:

* **One record per line, read one at a time**: one gzip'd JSON array parsed whole costs hundreds of
  MB of resident memory. The loader holds one batch of 10,000 entries at a time, and the parse runs
  in a worker thread (#1378). An install that still has the old array is read the old way.
* **Every start after the first costs a fingerprint, one marker read and two counts** (#1383): the
  fixture's sha256, a read of the file and not a parse, and the curated list's names (#2173) are
  compared with the marker beside the database (``places_fixture.state.json``); when they match, the
  marker says every country is in and two counts agree with it, the job returns without parsing the
  file or writing anything. A new fixture version replaces the ``places`` rows; a country the marker
  lacks is loaded, and goes into the marker once its last row is in (#1585).
* **Every country, from the first start** — **of the installation's own side of the ocean** (#1871):
  a ledger carries the shops of every place the reader has been, not only its own country's. An
  installation in the United States or Canada (`region.categorisation_region` answers "us") loads
  the places of those two countries and no other, and every other installation every country but
  those two: European place names misread American lines ("CHARLOTTE NC", "Maple Court";
  `scripts/measure_us_ledger.py`). A change of the country (`PUT /region`) schedules the loader at
  once, which retires the places the installation no longer loads and loads the ones it now does.
  Until the reader chooses, the country is the Netherlands, so an American installation loads Europe
  once and has it retired after the setup. A name two countries carry is the own country's row
  (#2152); of the cash places only the machines (#2152), and only the own country's (#2131).
* **Curated and user aliases are never touched.** A search string that already exists is
  skipped, whatever the fixture says — the curated list is the accurate brain, the fixture the
  breadth behind it. Every retirement, of a version or of a side, deletes by source.
* **Bulk, batched per country** (#426): the existing search strings are read once, the new rows
  go in with multi-row inserts, and SQLite's single writer is released between countries.
* **The OSM rows go when the places rows arrive** — once, on an existing install — and a
  ``user`` alias that was learned on top of an OSM merchant stays, because the delete is by
  source.
"""
from __future__ import annotations

import asyncio
import gzip
import hashlib
import json
import logging
import re
import time
import zlib
from collections.abc import Callable, Collection, Iterable, Iterator
from pathlib import Path
from typing import Any, cast

from sqlalchemy import ColumnElement, Table, and_, delete, exists, func, insert, or_, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import region
from app.core.write_turn import give_way
from app.models.category import Category
from app.models.merchant import Merchant, MerchantAlias
from app.services.merchant_lookup import (
    CAT_CASH,
    NORMALISER_VERSION,
    alias_is_hygienic,
    alias_search_strings,
    normalize_name,
)

logger = logging.getLogger(__name__)

SOURCE = "places"
DEFAULT_COUNTRY = "NL"
_DATA = Path(__file__).resolve().parents[2] / "data"
FIXTURE_JSONL = _DATA / "merchant_fixture.jsonl.gz"
FIXTURE_PATH = _DATA / "merchant_fixture.json.gz"
_MIN_LEN = 3
_CHUNK = 2000
#: Entries held before they are written; a country larger than this is flushed in parts.
_BATCH = 10_000
#: A cash place the loader keeps (#2152): a cash machine, by its word or its network. The fixture files
#: banks, exchange offices and money-transfer services under cash too, and a fee to one is no withdrawal.
_CASH_MACHINE = re.compile(
    r"\b(?:atm|cash ?point|cash machine|otto|ottoplus|talletusotto|euronet|planet cash|bancontact cash)\b"
    r"|automa|bankomat|bancomat"
)

# THE WRITERS OF THE MERCHANT LIST TAKE TURNS (#1801, #1889): the start's curated seed and places
# loader, and a categorisation reset that puts the shipped names back. All run on the server's one
# loop, and two of them at once would race on the UNIQUE constraint of `merchant_aliases`.
LIST_WRITER = asyncio.Lock()

#: What the last adoption found the fixture to be (#1383): "ok", "missing" or "unreadable", and
#: "pending" before the first one since start (#1887). `/health` reports it.
fixture_state: str = "pending"


def fixture_file(path: Path | None = None) -> Path:
    """The fixture this install reads: the line file when it is there, else the old array."""
    if path is not None:
        return path
    return FIXTURE_JSONL if FIXTURE_JSONL.is_file() else FIXTURE_PATH


def iter_fixture_records(path: Path | None = None) -> Iterator[dict]:
    """The fixture record by record: ``{clean_name, category_id, source, aliases, country_code,
    website, wikidata_id}`` — the shape ``init_db`` has read since the OSM days.

    ONE RECORD AT A TIME, BECAUSE THE PEAK IS THE PARSE (owner, 22 September 2026): the array file is
    one `json.loads` (~265 MB resident). A JSON LINES file holds one record at a time, grouped by country,
    so the loader inserts a country and drops it; the old array is read where it is all an install has.
    """
    src = fixture_file(path)
    if not src.is_file():
        return
    if src.suffix == ".gz" and src.name.endswith(".jsonl.gz"):
        with gzip.open(src, "rt", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    yield json.loads(line)
        return
    logger.info("Places fixture: reading the single-array file %s (the line file is not installed).", src.name)
    yield from json.loads(gzip.decompress(src.read_bytes()))


def load_fixture_records(path: Path | None = None) -> list[dict]:
    """Every record at once — for the callers that genuinely need the whole list (the tests and
    the categorisation gate). The loader itself streams."""
    return list(iter_fixture_records(path))


def fixture_countries(records: Iterable[dict] | None = None) -> set[str]:
    """Every country code the fixture names — streamed, so asking this question costs one pass and
    no memory."""
    source = records if records is not None else iter_fixture_records()
    return {str(r.get("country_code") or "").upper() for r in source} - {""}


def iter_fixture_entries(records: Iterable[dict], countries: set[str] | None = None,
                         seen: set[str] | None = None, cash_country: str | None = None,
                         own_names: Collection[str] = frozenset()) -> Iterator[dict]:
    """One row per surviving normalised name: ``{clean_name, category_id, search_string,
    country_code, website, wikidata_id}``. The search string is the app's own normalisation of
    the display name, so the n-gram matcher finds it inside a statement line.

    A generator, and ``seen`` may be passed in: the loader streams the file once and keeps one
    set of search strings across every country, which is what makes the dedupe hold without the
    whole fixture in memory. ``cash_country``, the installation's own, keeps another country's cash
    records out (#2131) and holds their names for its own records alone, and so does ``own_names``
    with the names its own records give (`own_country_names`, #2152), whatever ``countries`` is, so a
    fresh, a resumed and an upgraded load give a name to the same row. A cash record that is no cash
    machine is left out everywhere and holds no name (#2152)."""
    if seen is None:
        seen = set()
    reserved: set[str] = set()
    for rec in records:
        cc = str(rec.get("country_code") or "").upper()
        clean = (rec.get("clean_name") or "").strip()
        category = rec.get("category_id") or ""
        foreign = bool(cash_country) and cc != cash_country
        if category == CAT_CASH and not _CASH_MACHINE.search(normalize_name(clean)):
            continue
        if foreign and category == CAT_CASH:
            if clean and places_countries({cc}, cash_country):
                reserved.update(ns for raw in (clean, *(rec.get("aliases") or [])) for ns in alias_search_strings(raw))
            continue
        if (countries is not None and cc not in countries) or not clean or not category.startswith("cat_"):
            continue
        for raw in (clean, *(rec.get("aliases") or [])):
            for ns in alias_search_strings(raw):
                if (len(ns) < _MIN_LEN or ns in seen or (foreign and (ns in reserved or ns in own_names))
                        or not alias_is_hygienic(ns, SOURCE)):
                    continue
                seen.add(ns)
                yield {"clean_name": clean, "category_id": category, "search_string": ns, "country_code": cc or None,
                       "website": rec.get("website") or None, "wikidata_id": rec.get("wikidata_id") or None}


def own_country_names(records: Iterable[dict], country: str) -> set[str]:
    """The names the records of ``country`` give, held for them against every other country's (#2152)."""
    return {e["search_string"] for e in iter_fixture_entries(records, {country}, cash_country=country)}


def fixture_entries(records: Iterable[dict], countries: set[str] | None = None,
                    cash_country: str | None = None) -> list[dict]:
    """``iter_fixture_entries`` as a list — the shape the tests and the gate read."""
    records = list(records)
    own = own_country_names(records, cash_country) if cash_country else frozenset()
    return list(iter_fixture_entries(records, countries, cash_country=cash_country, own_names=own))


def places_countries(carried: set[str], country: str | None = None) -> set[str]:
    """The countries of ``carried`` an installation in ``country`` (the installation's own when not
    given) loads (#1871): the United States and Canada where `region.categorisation_region` answers
    "us", every other one everywhere else."""
    american = region.AMERICAN_CATEGORISATION_COUNTRIES
    if region.categorisation_region(country) == "us":
        return carried & american
    return carried - american


async def countries_for_install(db: AsyncSession, records: Iterable[dict] | None = None,
                                country: str | None = None) -> set[str]:
    """Every country the fixture carries on the installation's side — all 31 for a European one
    (owner, 22 September 2026), the United States and Canada for an American one (#1871).

    A ledger carries the shops of every place the reader has been, not only of its IBANs' countries
    (all an install loaded before). The 2.9 MB file is one load at the first start and the fast path
    after it. `DEFAULT_COUNTRY` stays the answer for a fixture that names no country at all.

    IN A WORKER THREAD (#1378): with no records passed this is a whole pass over the file, and
    parsed on the event loop it was seconds in which the server answered nothing.
    """
    return places_countries(await asyncio.to_thread(fixture_countries, records) or {DEFAULT_COUNTRY}, country)


async def count_by_source(db: AsyncSession, source: str) -> int:
    return int((await db.execute(
        select(func.count()).select_from(Merchant).where(Merchant.source == source)
    )).scalar_one())


async def seed_places_fixture(
    db: AsyncSession, *, countries: set[str], records: Iterable[dict] | None = None,
    on_loaded: Callable[[set[str]], None] | None = None, cash_country: str | None = None,
    own_names: Collection[str] = frozenset(), rewritten: set[str] | None = None,
) -> int:
    """Insert the fixture rows of ``countries`` as ``source='places'``, skipping every search
    string an alias already owns (curated, user, an earlier places load) or the reader deleted
    (#1967), and every category this database lacks (a leaf whose migration has not landed yet is
    skipped with a count in the log, never an integrity error). Commits per country. Returns inserted aliases.

    ONE PASS OVER THE FILE, ONE COUNTRY IN MEMORY (owner, 22 September 2026). The records are
    grouped by country in the fixture, so a country's entries are collected while its block runs
    and written when the next one starts; what is held is that country's rows (NL, the largest,
    is ~9k) and the set of search strings already taken. A fixture whose rows are NOT grouped
    still loads correctly — a country that comes back simply gets a second flush, and the
    search-string set keeps it from inserting anything twice.

    ``on_loaded`` is told, each time a country's last row is in, every country loaded so far (#1585).
    With ``rewritten`` a places name is kept where its row holds and replaced where not, and lands in it (#2173).
    """
    from app.services.merchant_seed import deleted_names

    source = records if records is not None else iter_fixture_records()
    known_cats = set((await db.execute(select(Category.id))).scalars().all())
    existing = set((await db.execute(select(MerchantAlias.search_string).where(
        MerchantAlias.alias_type == "name", *([] if rewritten is None else [MerchantAlias.source != SOURCE]))
    )).scalars().all()) | await deleted_names(db)
    inserted = 0

    async def merchant_ids(cc: str) -> dict[tuple[str, str], int]:
        # Three columns, not whole rows: a country can carry 50,000 merchants, too many to hydrate.
        return {(name, cat): mid for mid, name, cat in (await db.execute(
            select(Merchant.id, Merchant.clean_name, Merchant.category_id).where(
                Merchant.source == SOURCE, Merchant.country_code == cc)
        )).all()}

    async def keep_what_holds(cc: str, entries: list[dict], rewritten: set[str]) -> list[dict]:
        strings = [e["search_string"] for e in entries]
        held: dict[str, tuple[int, tuple[str, str, str | None]]] = {}
        for i in range(0, len(strings), _CHUNK):
            held.update((ns, (alias_id, (name, cat, code))) for alias_id, ns, name, cat, code in (await db.execute(
                select(MerchantAlias.id, MerchantAlias.search_string, Merchant.clean_name, Merchant.category_id,
                       Merchant.country_code).join(Merchant, Merchant.id == MerchantAlias.merchant_id).where(
                    MerchantAlias.source == SOURCE, MerchantAlias.alias_type == "name",
                    MerchantAlias.search_string.in_(strings[i:i + _CHUNK])))).all())
        same = {e["search_string"] for e in entries
                if held.get(e["search_string"], (0, None))[1] == (e["clean_name"], e["category_id"], cc)}
        stale = [held[ns][0] for ns in strings if ns in held and ns not in same]
        for i in range(0, len(stale), _CHUNK):
            await db.execute(delete(MerchantAlias).where(MerchantAlias.id.in_(stale[i:i + _CHUNK])))
        rewritten.update(same)
        return [e for e in entries if e["search_string"] not in same]

    async def flush(cc: str, entries: list[dict]) -> int:
        skipped_cat = sum(1 for e in entries if e["category_id"] not in known_cats)
        entries = [e for e in entries if e["category_id"] in known_cats]
        if skipped_cat:
            logger.warning("Places fixture %s: %d names skipped — their category is not in this database yet.", cc, skipped_cat)
        if rewritten is not None:
            entries = await keep_what_holds(cc, entries, rewritten)
        if not entries:
            return 0
        # merchants first (one per name/category/country, the ones the country holds kept), then the aliases
        ids = await merchant_ids(cc)
        merchant_rows: dict[tuple[str, str], dict] = {}
        for e in entries:
            key = (e["clean_name"], e["category_id"])
            if key not in ids:
                merchant_rows.setdefault(key, {"clean_name": e["clean_name"], "category_id": e["category_id"],
                                               "source": SOURCE, "country_code": cc, "website": e["website"],
                                               "wikidata_id": e["wikidata_id"]})
        rows = list(merchant_rows.values())
        for i in range(0, len(rows), _CHUNK):
            await db.execute(insert(Merchant), rows[i:i + _CHUNK])
        await db.flush()
        ids = await merchant_ids(cc)
        alias_rows = [{"merchant_id": ids[(e["clean_name"], e["category_id"])], "category_id": e["category_id"],
                       "search_string": e["search_string"], "alias_type": "name", "source": SOURCE}
                      for e in entries if (e["clean_name"], e["category_id"]) in ids]
        added = 0
        for i in range(0, len(alias_rows), _CHUNK):
            # A name a correction took while this gave way is skipped, not an integrity error (#2225).
            done = await db.execute(sqlite_insert(cast(Table, MerchantAlias.__table__)).on_conflict_do_nothing(
                index_elements=["search_string", "alias_type"]), alias_rows[i:i + _CHUNK])
            added += cast(CursorResult[Any], done).rowcount
        if added < len(alias_rows):
            new = [ids[key] for key in merchant_rows]
            for i in range(0, len(new), _CHUNK):
                await db.execute(delete(Merchant).where(Merchant.id.in_(new[i:i + _CHUNK]), ~exists(
                    select(MerchantAlias.id).where(MerchantAlias.merchant_id == Merchant.id))))
            logger.info("Places fixture %s: %d names skipped, taken meanwhile.", cc, len(alias_rows) - added)
        await db.commit()   # release the single writer between countries
        existing.update(e["search_string"] for e in entries)
        if rewritten is not None:
            rewritten.update(e["search_string"] for e in entries)
        logger.info("Places fixture %s: %d merchant names loaded.", cc, added)
        return added

    stream = iter_fixture_entries(source, countries, cash_country=cash_country, own_names=own_names)
    held: list[dict] = []   # the entry that opened the next run, read by the run before it

    def take() -> tuple[str | None, list[dict]]:
        """The next run of entries: one country, at most `_BATCH` names this database lacks.

        IN A WORKER THREAD (#1378). Reading the lines, `json.loads` and normalising every name is
        where this load spends its time, and it ran on the event loop between the inserts: the
        server answered nothing while a batch was read. Only the parse runs here; every database
        call stays on the loop, and the two never run at once, so `existing` is read here and
        written in `flush` without a lock."""
        current: str | None = None
        batch: list[dict] = []
        while True:
            entry = held.pop() if held else next(stream, None)
            if entry is None:
                return current, batch
            cc = str(entry["country_code"] or "").upper()
            # A country boundary ends a run, and so does a full batch (a whole country was 100 MB of
            # dictionaries). Several runs inside one country are the same inserts in the same order:
            # the search strings already taken keep the second from repeating the first.
            if current is not None and (cc != current or len(batch) >= _BATCH):
                held.append(entry)
                return current, batch
            current = cc
            if entry["search_string"] not in existing:
                batch.append(entry)

    finished: set[str] = set()
    turn = time.monotonic()
    while True:
        cc, batch = await asyncio.to_thread(take)
        if batch and cc:
            inserted += await flush(cc, batch)
            turn = await give_way(db, turn)
        # A COUNTRY IS LOADED WHEN ITS LAST ROW IS IN (#1585): the run after it is another country's,
        # or there is none. A file not grouped by country comes back to one, which is then not loaded
        # until the stream leaves it again.
        following = str(held[0]["country_code"] or "").upper() if held else ""
        if on_loaded is not None and cc and following != cc:
            finished.add(cc)
            finished.discard(following)
            on_loaded(set(finished))
        if not held:
            return inserted


async def retire_osm_rows(db: AsyncSession) -> tuple[int, int]:
    """Delete the merchants and aliases the OSM seed left behind. By source, never by name:
    a ``user`` alias learned on top of an OSM merchant keeps its row (its ``merchant_id``
    points at a merchant that goes, which the lookup never dereferences — it reads the alias
    row alone). Returns ``(aliases, merchants)`` removed. Gives way per chunk (#2225); caller commits the rest."""
    stale = list((await db.execute(select(MerchantAlias.id).where(MerchantAlias.source == "osm"))).scalars())
    aliases, turn = 0, time.monotonic()
    for i in range(0, len(stale), _CHUNK):
        # The source again: a correction made while this gave way marked its alias `user`.
        gone = await db.execute(delete(MerchantAlias).where(
            MerchantAlias.id.in_(stale[i:i + _CHUNK]), MerchantAlias.source == "osm"))
        aliases += cast(CursorResult[Any], gone).rowcount
        turn = await give_way(db, turn)
    merchants = await _delete_merchants_nothing_points_at(db, "osm")
    return aliases, merchants


async def _delete_merchants_nothing_points_at(db: AsyncSession, source: str,
                                              keep: Collection[str] | None = None) -> int:
    """Delete the merchants of one seed source that no alias points at any more (#1355), outside
    the countries in ``keep`` when it is given.

    `merchant_aliases.merchant_id` is `ON DELETE CASCADE`. A correction made in the Shops screen
    re-points an alias and marks the ALIAS `user`, and leaves the merchant's own source as it was —
    so deleting merchants by source took the reader's corrections with them: measured, a re-point
    under an `osm` and under a `places` merchant, both gone after the retirement. The merchant
    that still carries a reader's alias stays; every other one of the source goes.
    """
    orphan = and_(
        Merchant.source == source,
        ~exists(select(MerchantAlias.id).where(MerchantAlias.merchant_id == Merchant.id)),
        *([] if keep is None else [_outside(keep)]),
    )
    await db.commit()   # what went before is in, and the orphans are read without the writer held
    ids = list((await db.execute(select(Merchant.id).where(orphan))).scalars())
    n, turn = 0, time.monotonic()
    for i in range(0, len(ids), _CHUNK):
        # The condition again: an alias re-pointed at one of them while this gave way keeps it.
        gone = await db.execute(delete(Merchant).where(Merchant.id.in_(ids[i:i + _CHUNK]), orphan))
        n += cast(CursorResult[Any], gone).rowcount
        turn = await give_way(db, turn)
    return n


def fixture_version(path: Path | None = None) -> str:
    """The shipped file's fingerprint, folded with the normaliser's version — a new release of the
    fixture is a new sha256, a new `normalize_name` is a new version too, and nothing else is: the
    loader keys its "already done" on this, not on a date or a size. The normaliser is in it
    because a seeded alias IS a normalised name: when the rule changed (R2, "&" read as "en"), the
    rows an install already held stopped matching and nothing re-seeded them."""
    src = fixture_file(path)
    if not src.is_file():
        return ""
    digest = hashlib.sha256(src.read_bytes())
    digest.update(f"|normaliser {NORMALISER_VERSION}".encode())
    return digest.hexdigest()[:16]


def state_path(fixture: Path | None = None, database_url: str | None = None) -> Path:
    """The marker BESIDE THE DATABASE: which fixture version was loaded, for which countries. It is
    about this ledger, not the fixture, so it lies beside the ledger, named after it for any but
    ``balance.db`` as the model pickle is (``config.beside_database``); runtime, gitignored. A
    database without a directory (``:memory:`` under tests) falls back to the fixture's directory —
    tests pass ``state=`` explicitly. ``database_url`` asks about another database than the
    settings' one."""
    from app.core.config import beside_database, get_settings

    url = database_url or get_settings().DATABASE_URL
    if "sqlite" in url and ":memory:" not in url:
        db = Path(url.split("///", 1)[-1].split("?", 1)[0])
        if db.parent.is_dir():
            return beside_database(db, "places_fixture.state.json")
    return fixture_file(fixture).parent / "places_fixture.state.json"


def read_state(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def refill_at_next_start(marker: Path) -> None:
    """Empty the marker's list of countries and keep the rest (#1585), the own country too (#2152): a
    marker without one has every row replaced. The next start then loads every country again,
    skipping each name the database holds, and so puts back the shipped names a correction had taken
    over and Forget removed. No marker, nothing to do: the next start loads every country anyway. A
    marker that cannot be written is logged and left: the reset that calls this has committed."""
    loaded = read_state(marker)
    if not loaded:
        return
    try:
        kept = {key: value for key, value in loaded.items() if key != "all_countries"}
        marker.write_text(json.dumps({**kept, "countries": []}, indent=2), encoding="utf-8")
    except OSError as exc:
        logger.warning("Places fixture: %s could not be written (%s); a shipped name a correction took "
                       "over comes back with the next version.", marker.name, type(exc).__name__)


def _outside(keep: Collection[str]) -> ColumnElement[bool]:
    """A merchant of a country not in ``keep``; one without a country is outside every set."""
    return or_(Merchant.country_code.is_(None), Merchant.country_code.not_in(sorted(keep)))


async def retire_places_rows(db: AsyncSession, keep: Collection[str] | None = None,
                             unless: Collection[str] | None = None) -> int:
    """A new fixture version replaces the old rows — by source, so a places name the reader
    corrected since (source ``user``) keeps its row (#1290). With ``keep``, only the rows of the
    countries outside it go: the side an installation left when its country changed (#1871). With ``unless``,
    only the names a load in place did not give (#2173). Returns the merchants removed. Gives way (#2189); caller commits the rest."""
    aliases = select(MerchantAlias.id, MerchantAlias.search_string).where(MerchantAlias.source == SOURCE)
    if keep is not None:
        # Whatever the merchant's own source: a correction on one of a chain's names marks its
        # merchant `user` (`learn_merchant_alias`), and the chain's other shipped names still point at it.
        aliases = aliases.where(MerchantAlias.merchant_id.in_(select(Merchant.id).where(_outside(keep))))
    stale = [alias_id async for alias_id, ns in await db.stream(aliases) if unless is None or ns not in unless]
    turn = time.monotonic()
    for i in range(0, len(stale), _CHUNK):
        # The source again: a correction made while this gave way marked its alias `user`.
        await db.execute(delete(MerchantAlias).where(
            MerchantAlias.id.in_(stale[i:i + _CHUNK]), MerchantAlias.source == SOURCE))
        turn = await give_way(db, turn)
    return await _delete_merchants_nothing_points_at(db, SOURCE, keep)


async def adopt_places_seed(
    db: AsyncSession, *, records: list[dict] | None = None, fixture: Path | None = None,
    state: Path | None = None, country: str | None = None,
) -> dict[str, int]:
    """Run at every start, and cheap when nothing changed (owner, 21 September 2026): one file
    fingerprint, one marker read and two counts, then straight through. Work happens only
    when the fixture version differs from the marker (the ``places`` rows are replaced) or a
    country the fixture carries is not in the marker (that country is loaded). The OSM rows an
    older install carries are retired on the way. Commits.

    THE MARKER, NOT THE MERCHANTS TABLE, SAYS WHICH COUNTRIES ARE LOADED (#1585). A country goes into
    it once its last row is in, and "every country" only at the end, so a load stopped halfway goes
    on at the next start from the country it stopped in.

    THE MARKER NAMES THE SIDE IT WAS WRITTEN FOR (#1871): ``region`` is the installation's
    `region.categorisation_region` ("us", or none). A marker of the other side says nothing about
    this one: the places of the countries this installation does not load are retired (by source,
    so a reader's correction and a curated name stay) and the ones it does are loaded. A marker from
    before the side was written was written by an installation that loaded every European country,
    which is what the missing key reads as. ``country`` is the installation's own when not given.
    Another ``cash_country`` (#2131), or none, replaces every places row (#2152), in place (#2173)."""
    global fixture_state
    out = {"osm_aliases_removed": 0, "osm_merchants_removed": 0, "places_inserted": 0, "countries_loaded": 0,
           "places_replaced": 0, "places_retired": 0, "skipped": 0}
    fixture = fixture_file(fixture)
    version = fixture_version(fixture)
    if not version and records is None:
        # NO FILE IS NOT A NEW VERSION (#1383). A missing fixture fingerprints as "", which differs
        # from the marker's version, so the old rows were retired and nothing was loaded in their
        # place — the whole places list gone, logged at INFO. Nothing is touched now, and it is said.
        logger.warning("Places fixture: %s is not installed; the places already loaded are kept.", fixture.name)
        fixture_state = "missing"
        return out
    from app.services.merchant_seed import curated_fingerprint

    marker = state or state_path(fixture)
    loaded = read_state(marker)
    side = region.categorisation_region(country)
    own = (country or region.installation_country()).upper()
    own_moved = loaded.get("cash_country") != own
    curated = curated_fingerprint(country)
    same = loaded.get("fixture_version") == version and loaded.get("region") == side
    done = set(loaded.get("countries") or []) if same and loaded.get("curated") == curated else set()
    complete = same and bool(loaded.get("all_countries")) and not own_moved and loaded.get("curated") == curated
    # THE MARKER LIVES BESIDE THE DATABASE, NOT IN IT (#1383): two counts check it against this ledger
    # (a copy restored from before the places list, the demo's own database), and a ledger that
    # disagrees is loaded as if the marker were not there. OSM is counted in ALIASES (#1585): the
    # retirement keeps an OSM merchant a correction points at. A complete marker that names no
    # country (#1871) is checked the other way round: this ledger holds no places name.
    trusted = same
    if (done or complete) and (
        await db.scalar(select(func.count()).select_from(MerchantAlias).where(MerchantAlias.source == "osm"))
        or (not await count_by_source(db, SOURCE) if done
            else await db.scalar(select(exists().where(MerchantAlias.source == SOURCE))))
    ):
        done, complete, trusted = set(), False, False
    # The countries are read from the marker first: on every start but the first the marker names
    # them all and the file is never opened. Only a start that has work to do reads the fixture.
    if version and complete and (records is None):
        out["skipped"] = 1
        fixture_state = "ok"
        return out
    # THE COUNTRIES, THEN THE ROWS — two passes over a line file instead of one list in memory.
    # A file that cannot be read stops here, BEFORE anything is retired (#1383).
    try:
        # AN EMPTY FILE IS NOT AN EMPTY LIST (#1383): a 0-byte or zero-line fixture fingerprints as
        # a new version and would retire the old rows with none loaded in their place. Unreadable.
        if records is None and next(iter_fixture_records(fixture), None) is None:
            raise ValueError("the fixture holds no records")
        wanted = await countries_for_install(
            db, records if records is not None else iter_fixture_records(fixture), country)
    except (OSError, EOFError, ValueError, zlib.error) as exc:
        # `zlib.error` is a broken deflate block (#1585), none of the other three.
        logger.warning("Places fixture: %s could not be read (%s); the places already loaded are kept.",
                       fixture.name, type(exc).__name__)
        fixture_state = "unreadable"
        return out
    fixture_state = "ok"
    if version and trusted and wanted <= done and not own_moved:
        out["skipped"] = 1
        return out
    if await count_by_source(db, "osm"):
        out["osm_aliases_removed"], out["osm_merchants_removed"] = await retire_osm_rows(db)
        await db.commit()
    if loaded.get("fixture_version") not in (None, "", version):
        out["places_replaced"] = await retire_places_rows(db)
        await db.commit()
    elif not trusted:
        # Another side, no marker, or a ledger that disagreed with it: whatever this installation
        # does not load goes, and nothing else (#1871).
        out["places_retired"] = await retire_places_rows(db, keep=wanted)
        await db.commit()
    # ANOTHER OWN COUNTRY REPLACES THE ROWS IN PLACE (#2173): retired and committed first, the places
    # list was empty for the 37-56 s of the reload. Until it ends, the marker names no own country.
    rewritten: set[str] | None = (
        set() if own_moved and await db.scalar(select(exists().where(MerchantAlias.source == SOURCE))) else None)
    if own_moved:
        done.clear()
    missing = wanted - done

    def loaded_so_far(finished: set[str]) -> None:
        if version:
            marker.write_text(json.dumps({"fixture_version": version, "region": side,
                                          "cash_country": own if rewritten is None else None, "curated": curated,
                                          "countries": sorted(done | finished)}, indent=2), encoding="utf-8")

    if missing:
        own_names = await asyncio.to_thread(
            own_country_names, records if records is not None else iter_fixture_records(fixture), own)
        out["places_inserted"] = await seed_places_fixture(
            db, countries=missing, records=records if records is not None else iter_fixture_records(fixture),
            on_loaded=loaded_so_far, cash_country=own, own_names=own_names, rewritten=rewritten)
        out["countries_loaded"] = len(missing)
    if rewritten is not None:
        out["places_retired"] += await retire_places_rows(db, unless=rewritten)
        await db.commit()
    if version:
        marker.write_text(json.dumps({"fixture_version": version, "region": side, "cash_country": own,
                                      "curated": curated, "countries": sorted(wanted | done), "all_countries": True},
                                     indent=2), encoding="utf-8")
    return out
