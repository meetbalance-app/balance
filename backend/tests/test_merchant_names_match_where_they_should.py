"""Merchant names, places data and text comparisons match where they should (#2173).

Eight places where a name was matched or loaded wrongly, each asked here on its own: a seed that left
curated merchants without a name, a longer name the reader taught losing to a two-letter brand, the
places list empty for the length of a reload, a places name a curated update freed that nothing
loaded back, an optician filed as clothing, a fold that missed a final sigma or a decomposed letter,
a dotless i that split a word, and the public demo's values left in the operator's files.
"""
from __future__ import annotations

import json
import pathlib
import sqlite3
import unicodedata
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import date
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core import sql_functions
from app.data.shipped_categories import SHIPPED_CATEGORIES
from app.models.account import Account
from app.models.category import Category
from app.models.merchant import Merchant, MerchantAlias
from app.models.transaction import Transaction
from app.services import assistant_store, merchant_seed
from app.services import merchant_fixture as mf
from app.services.merchant_lookup import MerchantMatch, learn_merchant_alias, lookup_merchant_match
from tests.schema_template import create_schema
from tests.test_american_categories import fresh_install
from tests.test_merchant_fixture import _lines
from tests.test_otto_is_the_german_shop import _place, installed_in


async def test_seeding_the_american_then_the_dutch_list_leaves_no_curated_merchant_without_a_name() -> None:
    """Item 1: the upsert made a merchant before it asked for the alias, and an alias already held
    stays on its own merchant, so each name both lists carry left an empty curated merchant behind."""
    async with fresh_install() as db:
        with installed_in("US"):
            await merchant_seed.seed_curated_merchants(db)
            await db.commit()
        with installed_in("NL"):
            await merchant_seed.seed_curated_merchants(db)
            await db.commit()
        orphans = await db.scalar(select(func.count()).select_from(Merchant).where(
            Merchant.source == "curated", ~exists(select(MerchantAlias.id).where(MerchantAlias.merchant_id == Merchant.id))))
        assert orphans == 0


async def test_the_seed_takes_away_the_empty_curated_merchants_an_earlier_seed_left() -> None:
    async with fresh_install() as db:
        db.add_all([Merchant(clean_name="Target", category_id="cat_shopping", source="curated"),
                    Merchant(clean_name="Kept By Hand", category_id="cat_shopping", source="user")])
        await db.commit()
        with installed_in("NL"):
            await merchant_seed.seed_curated_merchants(db)
            await db.commit()
        left = (await db.scalars(select(Merchant.clean_name).where(
            Merchant.clean_name.in_(["Target", "Kept By Hand"])))).all()
        assert left == ["Kept By Hand"]


async def test_a_longer_name_the_reader_taught_beats_the_two_letter_brand_on_a_longer_line() -> None:
    """Item 2: the reader's name answered first only when it was the whole line, so the same store
    with a suffix behind it fell to the brand rule, though the help says the longer name wins. A
    one-word name of the reader's is shorter than the brand and its store number, and still loses."""
    async with fresh_install() as db:
        await learn_merchant_alias(db, "AH 1234 DORP", None, "cat_dining")
        await learn_merchant_alias(db, "Dorpsplein", None, "cat_dining")
        assert {
            "with a suffix": await lookup_merchant_match(db, None, "AH 1234 DORP NLD"),
            "another store": await lookup_merchant_match(db, None, "AH 5678 DORP"),
            "a shorter name": await lookup_merchant_match(db, None, "AH 9012 DORPSPLEIN"),
        } == {
            "with a suffix": MerchantMatch("cat_dining", "user", "name", 3),
            "another store": MerchantMatch("cat_groceries", "curated", "name", 1),
            "a shorter name": MerchantMatch("cat_groceries", "curated", "name", 1),
        }


@asynccontextmanager
async def _ledger_on_disk(path: pathlib.Path) -> AsyncIterator[AsyncSession]:
    """A database in a file, so a second connection reads only what the loader has committed."""
    engine = create_async_engine(f"sqlite+aiosqlite:///{path}")
    async with engine.begin() as conn:
        await conn.run_sync(create_schema)
    try:
        async with async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)() as db:
            db.add_all(Category(id=cid, name=name, parent_id=parent, icon=icon, is_system=is_system)
                       for cid, name, parent, icon, is_system in SHIPPED_CATEGORIES)
            await db.commit()
            yield db
    finally:
        await engine.dispose()


async def _places(db: AsyncSession) -> set[tuple[str, str, str | None]]:
    rows = await db.execute(select(MerchantAlias.search_string, MerchantAlias.category_id, Merchant.country_code).join(
        Merchant, Merchant.id == MerchantAlias.merchant_id).where(MerchantAlias.source == mf.SOURCE))
    return {(ns, cat, cc) for ns, cat, cc in rows.all()}


#: In the file's order, the Netherlands first: a name both countries carry, a cash machine each, a shop each.
MOVE = [
    _place("Sports Direct", "cat_sport", "NL"), _place("Kruidvat", "cat_health", "NL"),
    _place("Geldmaat ATM", "cat_cash", "NL"),
    _place("Sports Direct", "cat_clothing", "DE"), _place("Rewe", "cat_groceries", "DE"),
    _place("Euronet", "cat_cash", "DE"),
]


async def test_a_change_of_country_keeps_the_places_names_of_a_country_not_yet_reloaded(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Item 3: a change of country deleted every places name and committed that before the reload,
    which took 37-56 s over the shipped file: a sync in that window found no places name at all.
    The reload now replaces the rows in place, and ends where a fresh installation in the new country
    starts; a reload stopped halfway leaves a marker that names no own country, so the next start
    replaces again whatever the country is by then."""
    fixture = _lines(tmp_path, MOVE)
    marker, database = tmp_path / "marker.json", tmp_path / "balance.db"
    seen_by_another_connection: list[dict[str, str | None]] = []
    markers_halfway: list[str | None] = []
    real_seed = mf.seed_places_fixture

    async def seed_and_look(db: AsyncSession, *, on_loaded: Callable[[set[str]], None], **kw: Any) -> int:
        def look(finished: set[str]) -> None:
            on_loaded(finished)
            with sqlite3.connect(database) as other:
                seen_by_another_connection.append({ns: other.execute(
                    "SELECT category_id FROM merchant_aliases WHERE search_string = ?", (ns,)).fetchone()
                    for ns in ("rewe", "kruidvat")})
            markers_halfway.append(json.loads(marker.read_text(encoding="utf-8")).get("cash_country"))

        return await real_seed(db, on_loaded=look, **kw)

    async with _ledger_on_disk(database) as db:
        with installed_in("NL"):
            await mf.adopt_places_seed(db, fixture=fixture, state=marker)
        with installed_in("DE"):
            monkeypatch.setattr(mf, "seed_places_fixture", seed_and_look)
            moved = await mf.adopt_places_seed(db, fixture=fixture, state=marker)
            monkeypatch.setattr(mf, "seed_places_fixture", real_seed)
            after_the_move = await _places(db)
            again = await mf.adopt_places_seed(db, fixture=fixture, state=marker)
    async with _ledger_on_disk(tmp_path / "fresh.db") as fresh:
        with installed_in("DE"):
            await mf.adopt_places_seed(fresh, fixture=fixture, state=tmp_path / "fresh.json")
        installed_in_germany = await _places(fresh)
    assert {
        "a shop of the country not yet reloaded": seen_by_another_connection[0]["rewe"],
        "the marker halfway": markers_halfway[0],
        "as a fresh German installation": after_the_move == installed_in_germany,
        "retired": moved["places_retired"] > 0, "then skipped": again["skipped"],
    } == {
        "a shop of the country not yet reloaded": ("cat_groceries",), "the marker halfway": None,
        "as a fresh German installation": True, "retired": True, "then skipped": 1,
    }


async def test_a_places_name_the_curated_list_gives_up_is_loaded_at_the_next_start(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Item 4: the places skip a name the curated list holds, and a later start that finds its marker
    complete returns before any pass, so a name an update took off the curated list matched nothing
    until the fixture or the country changed. The marker now says which curated list it ran against."""
    fixture = _lines(tmp_path, [_place("Xyzzy Winkel", "cat_home", "NL"), _place("Kruidvat", "cat_health", "NL")])
    marker = tmp_path / "marker.json"
    listed = [("Xyzzy Winkel", "cat_shopping", "xyzzy winkel", "name")]
    monkeypatch.setattr(merchant_seed, "_curated_entries", lambda country=None: list(listed))
    with installed_in("NL"):
        async with fresh_install() as db:
            await merchant_seed.seed_curated_merchants(db)
            await db.commit()
            await mf.adopt_places_seed(db, fixture=fixture, state=marker)
            while_listed = await lookup_merchant_match(db, None, "XYZZY WINKEL")
            listed.clear()
            await merchant_seed.seed_curated_merchants(db)
            await db.commit()
            next_start = await mf.adopt_places_seed(db, fixture=fixture, state=marker)
            assert {
                "while listed": while_listed, "next start loaded": next_start["countries_loaded"],
                "after": await lookup_merchant_match(db, None, "XYZZY WINKEL"),
                "the start after": (await mf.adopt_places_seed(db, fixture=fixture, state=marker))["skipped"],
            } == {
                "while listed": MerchantMatch("cat_shopping", "curated", "name", 2), "next start loaded": 1,
                # Two words read as a person's name: the places hit is asked, not filed (#2268).
                "after": MerchantMatch("cat_home", "places", "name", 2, person=True), "the start after": 1,
            }


#: Chains of the shipped places fixture with the category they must carry, by country and name as the
#: fixture writes them: the optician's rows the export filed as clothing (#2173), and beside them
#: well-known chains already right, so a new export that moves one of them is caught too.
KNOWN_CHAINS = {
    ("NL", "Hans Anders"): "cat_health", ("NL", "Hans Anders Opticien"): "cat_health",
    ("NL", "Hans Anders Opticiens"): "cat_health", ("BE", "Hans Anders"): "cat_health",
    ("BE", "Hans Anders België - Belgique"): "cat_health", ("BE", "Hans Anders Opticien"): "cat_health",
    ("FR", "Hans Anders France"): "cat_health", ("NL", "Specsavers"): "cat_health", ("NL", "Pearle"): "cat_health",
    ("NL", "Albert Heijn"): "cat_groceries", ("NL", "Jumbo"): "cat_groceries", ("NL", "Kruidvat"): "cat_health",
    ("NL", "Etos"): "cat_health", ("NL", "Gamma"): "cat_home", ("NL", "Leen Bakker"): "cat_home",
    ("NL", "Zeeman"): "cat_clothing", ("NL", "Shell"): "cat_transport", ("BE", "Kruidvat"): "cat_health",
}


def test_the_places_fixture_files_known_chains_under_their_own_category() -> None:
    """Item 5: the export filed Hans Anders, an optician chain, under clothing in the Netherlands (two
    rows) and in Belgium (one), and since #2152 the own country's row wins: a Dutch installation filed
    "HANS ANDERS OPTICIEN" as clothing. The three rows are corrected in the shipped file."""
    filed = {(r["country_code"], r["clean_name"]): r["category_id"] for r in mf.iter_fixture_records(mf.FIXTURE_JSONL)
             if (r["country_code"], r["clean_name"]) in KNOWN_CHAINS}
    assert filed == KNOWN_CHAINS


#: Item 6's names: a final sigma that `str.lower` writes as "ς" at a word's end and "σ" inside one,
#: a name stored decomposed (O and a combining diaeresis), and the German sharp s.
SHOP = "ΟΔΥΣΣΕΑΣ ΚΑΦΕ"
DECOMPOSED = unicodedata.normalize("NFD", "Ölwechsel Dienst")
STREET = "Hauptstraße Garage"


def test_the_fold_in_sql_is_the_fold_in_python() -> None:
    """Item 6: `unicode_lower` was `str.lower`, so 'ΟΔΥΣ' folded to 'οδυς' and was not inside
    'οδυσσεας', and a decomposed name was not the composed one. Both sides fold through one function."""
    fold = sql_functions.unicode_fold
    with sqlite3.connect(":memory:") as conn:
        sql_functions.register_unicode_lower(conn)
        in_sql = {text: conn.execute("SELECT unicode_lower(?)", (text,)).fetchone()[0]
                  for text in (SHOP, "ΟΔΥΣ", DECOMPOSED, "ölwechsel", STREET, "STRASSE", None)}
    assert {
        "sql is python": all(folded == (fold(text) if text is not None else None) for text, folded in in_sql.items()),
        "the sigma": fold("ΟΔΥΣ") in fold(SHOP), "decomposed": fold("ölwechsel") in fold(DECOMPOSED),
        "sharp s": fold("STRASSE") in fold(STREET),
    } == {"sql is python": True, "the sigma": True, "decomposed": True, "sharp s": True}


async def _shop_named(db: AsyncSession, clean_name: str) -> None:
    merchant = Merchant(clean_name=clean_name, category_id="cat_groceries", source="user")
    db.add(merchant)
    await db.flush()
    db.add(MerchantAlias(merchant_id=merchant.id, category_id="cat_groceries", search_string=f"shop {merchant.id}",
                         alias_type="name", source="user"))
    await db.commit()


async def test_the_shops_search_finds_a_final_sigma_and_a_decomposed_name(
    client: AsyncClient, db_session: AsyncSession,
) -> None:
    for name in (SHOP, DECOMPOSED, STREET):
        await _shop_named(db_session, name)

    async def found(q: str) -> list[str]:
        resp = await client.get("/api/v1/system/merchants/search", params={"q": q})
        assert resp.status_code == 200, resp.text
        return [row["clean_name"] for row in resp.json()]

    assert {q: await found(q) for q in ("ΟΔΥΣ", "ölwechsel", "straße")} == {
        "ΟΔΥΣ": [SHOP], "ölwechsel": [DECOMPOSED], "straße": [STREET]}


async def _rows_named(db: AsyncSession) -> None:
    db.add(Account(id="acc_fold_2173", iban="NL22ABNA0555000777", name="Fold", balance=0.0, currency="EUR",
                   is_active=True, is_manual=False))
    names = {"t_shop": SHOP, "t_nfd": DECOMPOSED, "t_nfc": unicodedata.normalize("NFC", DECOMPOSED), "t_street": STREET}
    db.add_all(Transaction(id=tid, account_id="acc_fold_2173", booking_date=date(2026, 6, 2), amount=-9.5,
                           currency="EUR", description="Paid", counterparty_name=name) for tid, name in names.items())
    await db.commit()


async def test_the_transaction_search_and_the_summary_fold_alike(client: AsyncClient, db_session: AsyncSession) -> None:
    """The search, and the selection's count of counterparties, which counted the composed and the
    decomposed name as two."""
    from app.services.transaction_search import search_condition, search_params

    await _rows_named(db_session)

    async def searched(q: str) -> set[str]:
        params = await search_params(db_session, q)
        return set((await db_session.execute(select(Transaction.id).where(search_condition(params)))).scalars())

    summary = await client.get("/api/v1/transactions/summary", params={"account_id": "acc_fold_2173"})
    assert {
        "search": {q: await searched(q) for q in ("ΟΔΥΣ", "ölwechsel", "STRASSE")},
        "counterparties": summary.json()["counterparties"],
    } == {
        "search": {"ΟΔΥΣ": {"t_shop"}, "ölwechsel": {"t_nfd", "t_nfc"}, "STRASSE": {"t_street"}},
        "counterparties": 3,
    }


async def test_the_search_suggestions_fold_as_the_search_does(client: AsyncClient, db_session: AsyncSession) -> None:
    """The suggestions fold the typed text in Python (the transactions endpoint's suggest route): with
    the SQL side on `casefold` and the typed side on `str.lower`, 'straße' stops finding 'Hauptstraße'."""
    await _rows_named(db_session)

    async def suggested(q: str) -> list[str]:
        resp = await client.get("/api/v1/transactions/suggest", params={"q": q})
        assert resp.status_code == 200, resp.text
        return sorted(resp.json()["suggestions"])

    assert {q: await suggested(q) for q in ("ΟΔΥΣ", "straße")} == {"ΟΔΥΣ": [SHOP], "straße": [STREET]}


async def test_a_memory_stored_decomposed_is_not_stored_again_composed(db_session: AsyncSession) -> None:
    first = await assistant_store.add_memory(db_session, f"{DECOMPOSED} is the garage")
    again = await assistant_store.add_memory(db_session, "ÖLWECHSEL DIENST is the garage")
    assert again.id == first.id


def test_a_letter_without_a_decomposition_is_no_word_break() -> None:
    """Item 7: NFKD leaves the dotless i, the d with a stroke, eth, thorn, the oe ligature and the h
    with a stroke whole, and the normaliser then made each a word break: 'Ö. Yılmaz' had the surname
    'lmaz', and a shop seeded as 'Yılmaz Market' never met the 'YILMAZ MARKET' a terminal prints."""
    from app.services.merchant_lookup import alias_search_strings, normalize_name, person_surname

    assert {
        "turkish": normalize_name("Yılmaz Market"), "surname": person_surname("Ö. Yılmaz"),
        "seeded as printed": normalize_name("YILMAZ MARKET") in alias_search_strings("Yılmaz Market"),
        "serbian": normalize_name("Đorđević Pekara"), "icelandic": normalize_name("Þórður Ðaníelsson"),
        "french": normalize_name("Bœuf & Cœur"), "maltese": normalize_name("Ħamrun Ħanut"),
    } == {
        "turkish": "yilmaz market", "surname": "yilmaz", "seeded as printed": True,
        "serbian": "dordevic pekara", "icelandic": "thordur danielsson",
        "french": "boeuf en coeur", "maltese": "hamrun hanut",
    }


async def test_a_threshold_another_backend_wrote_is_calibrated_again_at_the_start(
    db_session: AsyncSession, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Item 8, the threshold: a state that names another model version than this backend's (the
    public demo's calibration, `"model_version": "demo"`) is measured again at the next start, not
    kept. Already so: `calibrate` keeps a state only under its own version. And no model ships
    (`MODEL_SHA256` is None), so no calibration has written an operator's state yet."""
    from app.services import places_model

    state = tmp_path / "places_model.state.json"
    state.write_text(json.dumps({"model_version": "demo", "threshold": 0.5, "rows": 80}), encoding="utf-8")
    monkeypatch.setattr(places_model._model, "available", lambda: True)
    monkeypatch.setattr(places_model._model, "version", lambda: "operator")
    monkeypatch.setattr(places_model._model, "state_path", lambda: state)
    await places_model.calibrate(db_session)
    written = json.loads(state.read_text(encoding="utf-8"))
    assert (written["model_version"], written["threshold"]) == ("operator", places_model.NEVER_AUTO)


def test_the_answers_a_release_left_are_asked_again(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    """Item 8, the answers: a demo visitor's hard delete released the operator's answers that named
    the category (no category, "doubt") until #2143, and a released answer is never asked again. The
    repair lists the answers of that shape and, with --apply, takes them out of the file, so the next
    run asks those counterparties again; every other answer and the last run's failure stay."""
    from app.services import model_answers
    from scripts import fix_released_model_answers as repair

    answers = {
        "name:zonnebloem bakkerij": {"category_id": None, "certainty": "doubt", "alternatives": [], "reason": "a shop"},
        "name:certain": {"category_id": "cat_groceries", "certainty": "certain", "alternatives": []},
        "name:likely": {"category_id": "cat_dining", "certainty": "likely", "alternatives": ["cat_groceries"]},
    }
    path = tmp_path / "model_proposals.json"
    path.write_text(json.dumps({"answers": answers, "failure": "unreachable"}), encoding="utf-8")
    monkeypatch.setattr(model_answers, "cache_path", lambda: path)
    monkeypatch.setattr(model_answers, "_cache", None)
    dry = repair.main([])
    untouched = json.loads(path.read_text(encoding="utf-8"))
    applied = repair.main(["--apply"])
    after = json.loads(path.read_text(encoding="utf-8"))
    printed = capsys.readouterr().out
    assert {
        "dry": dry, "untouched": untouched["answers"] == answers, "applied": applied,
        "kept": sorted(after["answers"]), "failure": after.get("failure"), "no name printed": "zonnebloem" not in printed,
    } == {
        "dry": 1, "untouched": True, "applied": 1, "kept": ["name:certain", "name:likely"], "failure": "unreachable",
        "no name printed": True,
    }
