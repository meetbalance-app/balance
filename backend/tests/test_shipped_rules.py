"""What Balance ships survives a reset, and comes back after an earlier one (#1889).

A tester (Netherlands, ING) pressed *Forget what it learned* and *Start over* on a fresh
installation. The ten rules a fresh installation carries went with the second button and never came
back; the shipped names a correction had taken over went with the first and came back only at the
next start. *Re-sort* then said "0 transactions re-sorted", and Belastingdienst, Zilveren Kruis and
Simpel were questions again.

Every test here but the unit ones runs on a database Alembic built, the way an installation starts:
its categories and its ten rules are the migrations', its names the start's own two loaders'. The
places fixture is a small file of this test's own, so a first load takes a moment, not a minute.
"""
from __future__ import annotations

import asyncio
import gzip
import json
import os
import pathlib
import re
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import AsyncGenerator, Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, event, func, select, update
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

from app import main
from app.api.deps import get_db, get_overlay_db
from app.core.config import apply_db_overrides
from app.core.constants import CAT_UNCATEGORIZED
from app.main import app
from app.models.account import Account
from app.models.activity_event import ActivityEvent
from app.models.app_setting import AppSetting
from app.models.categorization_governance import CategorizationDecision
from app.models.merchant import Merchant, MerchantAlias
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.services import categorization_reset as reset
from app.services import merchant_fixture as mf

# `start_jobs` is imported here, before any test patches `SHIPPED_RULES_AT_THE_LINE`: it reads the set
# once, at its import, for its revisions, and imported first under a test's patch it kept that set.
from app.services import places_model, shipped_rules, start_jobs
from app.services.categorization import recategorize_all
from app.services.merchant_lookup import learn_merchant_alias
from tests.alembic_template import database_at

BACKEND = pathlib.Path(__file__).resolve().parents[1]

# Four parties of the kinds the tester had, as ING writes them, with invented details, and one
# that no layer knows.
KNOWN = {
    "Belastingdienst": ("Naam: Belastingdienst | Omschrijving: AB-123-C 27-08-2026 Motorrijtuigenbelasting", -150.0, "cat_tax"),
    "Zilveren Kruis Zorgverzekeringen NV": ("Naam: Zilveren Kruis Zorgverzekeringen NV | Omschrijving: Premie 10-2026", -140.0, "cat_insurance"),
    "Simpel": ("Naam: Simpel | Omschrijving: Factuur 2026-09 | Machtiging ID: SIM123", -17.5, "cat_telecom"),
    "Albert Heijn 1234": ("Albert Heijn 1234 AMSTERDAM NLD | Pasvolgnr: 001 27-09-2026 18:22", -25.0, "cat_groceries"),
}
UNKNOWN = ("VoorbeeldAdvies Financieel Advies", "Naam: VoorbeeldAdvies Financieel Advies | Omschrijving: nota 2026-091", -120.0)
# A name only the places fixture carries, which the tester's corrections also took over.
PLACES_ONLY = "Kaasboerderij De Hoeve"
# The shipped rule the tester removed on the Rules page before the reset.
CLOTHING = next(s for s in shipped_rules.SHIPPED_RULES if s.category_id == "cat_clothing")


def test_the_shipped_rules_are_what_a_fresh_database_holds(tmp_path: pathlib.Path) -> None:
    """One source for the ten: `SHIPPED_RULES`, each in its oldest version, is the rules table after
    `alembic upgrade head`; the start gives each its current pattern (#1925)."""
    db = tmp_path / "fresh.db"
    _alembic(db)
    with sqlite3.connect(db) as conn:
        rows = conn.execute(
            "SELECT pattern, match_field, category_id, priority, is_active, amount_min, amount_max FROM rules"
        ).fetchall()
    assert sorted(rows) == sorted(
        (s.patterns[-1], s.match_field, s.category_id, s.priority, 1, None, None) for s in shipped_rules.SHIPPED_RULES
    )


def _alembic(db: pathlib.Path) -> None:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND, env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr or result.stdout


@dataclass
class Install:
    sessions: async_sessionmaker[AsyncSession]
    client: AsyncClient
    url: str
    marker: pathlib.Path

    async def start(self) -> None:
        """What a start after the update does for the categorisation: the restore, then the two
        loaders — the curated seed only when the list has names the database lacks, as at a start."""
        from app.services.merchant_seed import curated_seed_needed

        await main._restore_shipped_categorisation()
        async with self.sessions() as s:
            needed = await curated_seed_needed(s)
        if needed:
            await main._scheduled_first_run_seed()
        await main._scheduled_places_seed_adoption()

    async def resort(self) -> dict[str, int]:
        """The *Re-sort* button: the task body the screen starts."""
        from app.api.v1.endpoints import tasks
        from app.services.task_queue import Task

        return await tasks._recategorize(Task(kind="recategorize"))

    async def filed(self) -> dict[str, str]:
        async with self.sessions() as db:
            rows = (await db.execute(
                select(Transaction.counterparty_name, Transaction.category_id).where(Transaction.id.like("t%_0"))
            )).all()
        return dict(rows)

    async def rules(self) -> list[Rule]:
        async with self.sessions() as db:
            return list((await db.execute(select(Rule).order_by(Rule.id))).scalars().all())

    async def restored_rows(self) -> list[dict[str, Any]]:
        async with self.sessions() as db:
            return list((await db.execute(
                select(ActivityEvent.detail_json).where(ActivityEvent.event == "rule.restored").order_by(ActivityEvent.id)
            )).scalars().all())


def _engine(db: pathlib.Path) -> AsyncEngine:
    """The database file, opened the way the backend opens its own."""
    engine = create_async_engine(f"sqlite+aiosqlite:///{db}", connect_args={"check_same_thread": False, "timeout": 30},
                                 poolclass=NullPool)

    @event.listens_for(engine.sync_engine, "connect")
    def _pragmas(dbapi_conn: Any, _record: Any) -> None:
        cursor = dbapi_conn.cursor()
        for pragma in ("PRAGMA journal_mode = WAL", "PRAGMA foreign_keys = ON", "PRAGMA busy_timeout = 15000"):
            cursor.execute(pragma)
        cursor.close()

    return engine


@pytest.fixture(scope="module")
def first_start(tmp_path_factory: pytest.TempPathFactory) -> pathlib.Path:
    """Once per module: Alembic's database with the names a first start loads, and its places
    fixture and marker beside it. Each test works on a copy; building it is most of a test's time."""
    from app.services.merchant_seed import seed_curated_merchants

    root = tmp_path_factory.mktemp("first-start")
    records = [{"clean_name": PLACES_ONLY, "category_id": "cat_groceries", "source": "places", "aliases": [],
                "country_code": "NL", "website": None, "wikidata_id": None}]
    (root / "merchant_fixture.jsonl.gz").write_bytes(
        gzip.compress(b"".join(json.dumps(r).encode() + b"\n" for r in records)))
    database_at(root / "balance.db", "head")  # `_alembic`'s upgrade: the run's template of it

    async def names() -> None:
        engine = _engine(root / "balance.db")
        async with async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)() as s:
            await seed_curated_merchants(s)
            await s.commit()
            await mf.adopt_places_seed(s, fixture=root / "merchant_fixture.jsonl.gz",
                                       state=root / "places_fixture.state.json")
            await s.commit()
        await engine.dispose()

    asyncio.run(names())
    with sqlite3.connect(root / "balance.db") as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return root


@pytest_asyncio.fixture
async def install(
    first_start: pathlib.Path, tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch,
) -> AsyncGenerator[Install, None]:
    """A fresh installation: Alembic's database, the start's names, five parties synced and filed."""
    import app.core.database as database_module

    db = tmp_path / "balance.db"
    shutil.copyfile(first_start / "balance.db", db)
    marker = tmp_path / "places_fixture.state.json"
    shutil.copyfile(first_start / "places_fixture.state.json", marker)
    url = f"sqlite+aiosqlite:///{db}"
    engine = _engine(db)
    sessions = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False)
    real = database_module.AsyncSessionLocal
    for module in list(sys.modules.values()):
        if module is not None and getattr(module, "AsyncSessionLocal", None) is real:
            monkeypatch.setattr(module, "AsyncSessionLocal", sessions)
    # This installation's places fixture and its marker, beside its database.
    monkeypatch.setattr(mf, "FIXTURE_JSONL", first_start / "merchant_fixture.jsonl.gz")
    monkeypatch.setattr(mf, "state_path", lambda *_a, **_k: marker)
    # Locks of this test's own: an asyncio lock is bound to the first loop it waits on.
    lock = asyncio.Lock()
    monkeypatch.setattr(mf, "LIST_WRITER", lock)
    monkeypatch.setattr(main, "_merchant_list_writer", lock)

    async def _not_calibrated(_session: Any) -> dict[str, Any]:
        return {"calibrated": False, "threshold": None, "rows": 0}

    monkeypatch.setattr(places_model, "calibrate", _not_calibrated)
    # The backup a reset makes goes beside this database.
    monkeypatch.setattr(reset, "backup_before", lambda level, database_url=None: tmp_path / f"{level}.bak")

    async def _get_db() -> AsyncGenerator[AsyncSession, None]:
        async with sessions() as session:
            yield session

    app.dependency_overrides[get_db] = _get_db
    app.dependency_overrides[get_overlay_db] = _get_db
    async with sessions() as s:
        s.add(Account(id="ing", iban="NL91INGB0417164300", name="ING", balance=0.0, currency="EUR",
                      is_active=True, is_manual=False, is_own_account=True))
        await s.flush()
        parties = [(name, desc, amount) for name, (desc, amount, _cat) in KNOWN.items()]
        parties += [UNKNOWN, (PLACES_ONLY, f"Naam: {PLACES_ONLY} | Omschrijving: kaas", -30.0)]
        for i, (name, desc, amount) in enumerate(parties):
            for c in range(3):
                s.add(Transaction(
                    id=f"t{i}_{c}", account_id="ing", booking_date=date(2026, 9, 1) - timedelta(days=30 * c),
                    amount=amount, currency="EUR", counterparty_name=name, description=desc,
                    category_id=CAT_UNCATEGORIZED, is_internal_transfer=False, is_manual_override=False,
                ))
        await s.commit()
        await recategorize_all(s)
        await s.commit()
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            yield Install(sessions=sessions, client=client, url=url, marker=marker)
    finally:
        app.dependency_overrides.clear()
        # A module first imported during this test took this test's factory at its import (the Re-sort's
        # `tasks`, imported inside `resort`): monkeypatch never set it there, so it would not put it back,
        # and the next test's re-sort would walk this test's database (6 cases red in one process, green
        # only where xdist kept them apart). Every module that holds it gets the real one back.
        for module in list(sys.modules.values()):
            if module is not None and getattr(module, "AsyncSessionLocal", None) is sessions:
                module.AsyncSessionLocal = real
        await engine.dispose()


async def _old_reset(inst: Install, *, level: str, empty_the_marker: bool) -> None:
    """A reset by the code before #1889, step by step: Forget took the reader's aliases, Start over
    every rule; nothing was put back. Before #1585 the places marker was not emptied either."""
    from app.services.transfer_matcher import match_internal_transfers

    async with inst.sessions() as s:
        removed = await s.scalar(select(func.count()).select_from(MerchantAlias).where(MerchantAlias.source == "user"))
        await reset.forget_learning(s)
        if level == "all":
            await s.execute(delete(Rule))
            await s.execute(update(Transaction).values(
                category_id=CAT_UNCATEGORIZED, default_category_id=None, categorization_source=None,
                categorization_confidence=None, is_manual_override=False, is_locked_by_user=False,
            ).execution_options(synchronize_session=False))
        await s.commit()
        if removed and empty_the_marker:
            mf.refill_at_next_start(inst.marker)
        if level == "all":
            await match_internal_transfers(s, adjust_manual_balances=False)
            await s.commit()
            await recategorize_all(s)
            await s.commit()


async def _the_testers_sequence(inst: Install, *, empty_the_marker: bool, prune_the_log: bool) -> dict[str, int]:
    """Steps 1 to 5 of the tester's sequence, on the code before #1889."""
    assert (await inst.filed())["Belastingdienst"] == "cat_tax", "a fresh install files it itself"
    # 2. A large group filed by hand into one category, through the question card's own call, the
    #    known parties against the list: their shipped names are taken over.
    ids = [f"t{i}_{c}" for i in range(6) for c in range(3)]
    response = await inst.client.post("/api/v1/transactions/bulk-categorize",
                                      json={"transaction_ids": ids, "category_id": "cat_shopping", "remember": True})
    assert response.status_code == 200, response.text
    async with inst.sessions() as s:
        taken = set((await s.execute(select(MerchantAlias.search_string).where(MerchantAlias.source == "user"))).scalars())
    assert {"belastingdienst", "simpel", "albert heijn", PLACES_ONLY.lower()} <= taken
    # 3. One shipped rule removed on the Rules page. The code before #1889 wrote no decision; the
    #    log kept a `rule.deleted`.
    clothing = next(r for r in await inst.rules() if r.category_id == "cat_clothing")
    assert (await inst.client.delete(f"/api/v1/rules/{clothing.id}")).status_code == 200
    async with inst.sessions() as s:
        await s.execute(delete(AppSetting).where(AppSetting.key == shipped_rules.DECISIONS_KEY))
        if prune_the_log:
            await s.execute(delete(ActivityEvent).where(ActivityEvent.event == "rule.deleted"))
        await s.commit()
    # 4. Forget and Start over, with the code before #1889.
    await _old_reset(inst, level="learning", empty_the_marker=empty_the_marker)
    await _old_reset(inst, level="all", empty_the_marker=empty_the_marker)
    assert await inst.rules() == []
    assert (await inst.resort())["recategorized"] == 0, "the tester's 0"
    # 5. After the reset: one rule of their own, one they turned off, one name of theirs, one row
    #    filed by hand.
    own = await inst.client.post("/api/v1/rules", json={
        "pattern": "voorbeeldadvies", "match_field": "counterparty_name", "category_id": "cat_fixed_costs", "priority": 50})
    off = await inst.client.post("/api/v1/rules", json={
        "pattern": "vomar", "match_field": "counterparty_name", "category_id": "cat_groceries", "priority": 40})
    assert own.status_code == 201 and off.status_code == 201
    off_id = off.json()["rule"]["id"]
    assert (await inst.client.patch(f"/api/v1/rules/{off_id}", json={"is_active": False})).status_code == 200
    async with inst.sessions() as s:
        await learn_merchant_alias(s, "Kapsalon Anna", None, "cat_personal_care")
        await s.commit()
    response = await inst.client.post("/api/v1/transactions/bulk-categorize",
                                      json={"transaction_ids": ["t1_2"], "category_id": "cat_health", "remember": False})
    assert response.status_code == 200, response.text
    return {"own": own.json()["rule"]["id"], "off": off_id}


async def _theirs(inst: Install) -> dict[str, Any]:
    """Everything the reader made or changed after the reset, to hold against the same after the start."""
    async with inst.sessions() as s:
        rules = [(r.id, r.pattern, r.match_field, r.category_id, r.priority, r.is_active, r.created_at, r.updated_at)
                 for r in (await s.execute(select(Rule).order_by(Rule.id))).scalars()]
        aliases = sorted((await s.execute(select(MerchantAlias.search_string, Merchant.category_id)
                                          .join(Merchant, Merchant.id == MerchantAlias.merchant_id)
                                          .where(MerchantAlias.source == "user"))).all())
        hand = await s.get(Transaction, "t1_2")
        assert hand is not None
        return {"rules": rules, "aliases": aliases,
                "hand": (hand.category_id, hand.is_manual_override, hand.is_locked_by_user)}


@pytest.mark.parametrize("empty_the_marker", [True, False], ids=["marker-emptied", "marker-kept"])
async def test_the_first_start_puts_back_what_the_testers_reset_took(install: Install, empty_the_marker: bool) -> None:
    """Acceptance 2, 3 and 5 on the tester's own sequence; the places names also when the reset was
    from before #1585 and left the marker as it was."""
    mine = await _the_testers_sequence(install, empty_the_marker=empty_the_marker, prune_the_log=False)
    before = await _theirs(install)

    await install.start()

    after = await _theirs(install)
    assert after["aliases"] == before["aliases"] and after["hand"] == before["hand"] == ("cat_health", True, True)
    assert after["rules"][: len(before["rules"])] == before["rules"], "nothing of theirs was touched"
    rules = await install.rules()
    shipped_back = {(r.pattern, r.match_field) for r in rules if r.id not in mine.values()}
    assert shipped_back == {s.key for s in shipped_rules.SHIPPED_RULES} - {CLOTHING.key}, \
        "the nine come back; the one they removed, with its deletion still in the log, does not"
    restored = await install.restored_rows()
    assert sorted((d["pattern"], d["field"]) for d in restored) == sorted(shipped_back)
    assert {d["rule_id"] for d in restored} == {r.id for r in rules if (r.pattern, r.match_field) in shipped_back}
    async with install.sessions() as s:
        names = set((await s.execute(select(MerchantAlias.search_string).where(MerchantAlias.source != "user"))).scalars())
    assert {"belastingdienst", "zilveren kruis", "simpel", "albert heijn", PLACES_ONLY.lower()} <= names

    out = await install.resort()

    assert out["recategorized"] > 0, "not the tester's 0"
    filed = await install.filed()
    for name, (_desc, _amount, category) in KNOWN.items():
        assert filed[name] == category, name

    # A second start does nothing.
    rules_then, log_then = await install.rules(), await install.restored_rows()
    await install.start()
    assert [r.id for r in await install.rules()] == [r.id for r in rules_then]
    assert await install.restored_rows() == log_then


async def test_in_doubt_a_shipped_rule_comes_back_and_its_removal_then_holds(install: Install) -> None:
    """Acceptance 4: the log was pruned, so nothing says the reader removed the rule — it comes back,
    logged; removed again on the Rules page, no later start and no reset brings it back."""
    await _the_testers_sequence(install, empty_the_marker=True, prune_the_log=True)

    await install.start()

    clothing = [r for r in await install.rules() if r.category_id == "cat_clothing"]
    assert [(r.pattern, r.match_field) for r in clothing] == [CLOTHING.key]
    assert {"pattern": CLOTHING.pattern, "field": CLOTHING.match_field, "rule_id": clothing[0].id} in await install.restored_rows()

    assert (await install.client.delete(f"/api/v1/rules/{clothing[0].id}")).status_code == 200
    await install.start()
    async with install.sessions() as s:
        await s.execute(delete(AppSetting).where(AppSetting.key.like("start_job.%")))  # a later revision
        await s.commit()
    await install.start()
    async with install.sessions() as s:
        await reset.reset_categorisation(s, level="all", database_url=install.url)
    assert not [r for r in await install.rules() if r.category_id == "cat_clothing"]


async def test_start_over_keeps_what_balance_ships_and_refiles_it_without_a_restart(install: Install) -> None:
    """Acceptance 1: a correction against the list, Forget, Start over — and Re-sort files the four
    parties again, before any restart."""
    ids = [f"t{i}_{c}" for i in (0, 1, 2, 3, 5) for c in range(3)]
    response = await install.client.post("/api/v1/transactions/bulk-categorize",
                                          json={"transaction_ids": ids, "category_id": "cat_shopping", "remember": True})
    assert response.status_code == 200, response.text
    own = await install.client.post("/api/v1/rules", json={
        "pattern": "voorbeeldadvies", "match_field": "counterparty_name", "category_id": "cat_fixed_costs", "priority": 50})
    assert own.status_code == 201

    for level in ("learning", "all"):
        async with install.sessions() as s:
            await reset.reset_categorisation(s, level=level, database_url=install.url)

    rules = await install.rules()
    assert {(r.pattern, r.match_field) for r in rules} == {s.key for s in shipped_rules.SHIPPED_RULES}, \
        "the reader's rule went, the ten stayed"
    assert await install.restored_rows() == [], "none had to come back: none went"
    async with install.sessions() as s:
        names = set((await s.execute(select(MerchantAlias.search_string).where(MerchantAlias.source != "user"))).scalars())
    assert {"belastingdienst", "zilveren kruis", "simpel", "albert heijn", PLACES_ONLY.lower()} <= names
    filed = await install.filed()
    for name, (_desc, _amount, category) in KNOWN.items():
        assert filed[name] == category, name
    out = await install.resort()
    assert (await install.filed()) == filed and out is not None


async def test_a_shipped_rule_the_reader_changed_stays_theirs(install: Install) -> None:
    """Acceptance 5: a change is written down for good. Start over takes their version, as the button
    says, and the original does not come back — not at the reset, not at a start."""
    groceries = next(r for r in await install.rules() if r.category_id == "cat_groceries")
    edited = groceries.pattern + "|vomar"
    response = await install.client.patch(f"/api/v1/rules/{groceries.id}", json={"pattern": edited})
    assert response.status_code == 200, response.text
    async with install.sessions() as s:
        assert await shipped_rules.decisions(s) == {GROCERIES.key: "changed"}

    async with install.sessions() as s:
        await reset.reset_categorisation(s, level="all", database_url=install.url)
    await install.start()

    patterns = {r.pattern for r in await install.rules()}
    assert not {*GROCERIES.patterns, edited} & patterns
    assert len(patterns) == len(shipped_rules.SHIPPED_RULES) - 1


async def test_saving_a_shipped_rule_unchanged_decides_nothing(install: Install) -> None:
    """The edit form sends all six fields on every save; only a value that differs is a change."""
    transport = next(r for r in await install.rules() if r.category_id == "cat_transport")
    body = {"pattern": transport.pattern, "match_field": transport.match_field, "category_id": transport.category_id,
            "priority": transport.priority, "amount_min": None, "amount_max": None}
    assert (await install.client.patch(f"/api/v1/rules/{transport.id}", json=body)).status_code == 200
    async with install.sessions() as s:
        assert await shipped_rules.decisions(s) == {}


async def test_a_shipped_rule_edited_before_the_repair_is_not_doubled(install: Install) -> None:
    """A rule the reader edited before #1889 holds another pattern; it is recognised by what an edit
    keeps, recorded as changed, and the original does not come back beside it."""
    async with install.sessions() as s:
        groceries = (await s.execute(select(Rule).where(Rule.category_id == "cat_groceries"))).scalar_one()
        groceries.pattern = r"albert\s*heijn|jumbo|vomar"           # most alternatives gone
        dining = (await s.execute(select(Rule).where(Rule.category_id == "cat_dining"))).scalar_one()
        dining.pattern = "dominos"                                   # nothing left of it, same second
        await s.commit()

    await install.start()

    rules = await install.rules()
    assert len(rules) == len(shipped_rules.SHIPPED_RULES)
    assert await install.restored_rows() == []
    async with install.sessions() as s:
        decided = await shipped_rules.decisions(s)
    assert set(decided.values()) == {"changed"} and len(decided) == 2


def _rule(pattern: str, field: str, category: str | None, created: datetime | None = None) -> Rule:
    return Rule(pattern=pattern, match_field=field, category_id=category, priority=0, is_active=True,
                created_at=created)


@pytest.mark.parametrize(("rule", "expected"), [
    (lambda: _rule(CLOTHING.pattern, CLOTHING.match_field, "cat_shopping"), CLOTHING),
    (lambda: _rule(CLOTHING.pattern + "|c&a", CLOTHING.match_field, CLOTHING.category_id), CLOTHING),
    (lambda: _rule("c&a", CLOTHING.match_field, CLOTHING.category_id), None),
    (lambda: _rule(CLOTHING.pattern, "description", CLOTHING.category_id), None),
])
def test_origin_reads_a_shipped_rule_in_any_state_and_an_edit_by_what_it_keeps(
    rule: Callable[[], Rule], expected: shipped_rules.ShippedRule | None,
) -> None:
    assert shipped_rules.origin(rule()) == expected


def test_an_id_is_no_sign_but_the_second_a_migration_seeded_in_is() -> None:
    seeded = datetime(2026, 6, 1, 12, 0, 0)
    siblings = [_rule(s.pattern, s.match_field, s.category_id, seeded) for s in shipped_rules.SHIPPED_RULES[:3]]
    seconds = shipped_rules.seeded_seconds(siblings)
    rewritten = _rule("c&a", CLOTHING.match_field, CLOTHING.category_id, seeded.replace(microsecond=400))
    later = _rule("c&a", CLOTHING.match_field, CLOTHING.category_id, seeded + timedelta(days=30))
    assert shipped_rules.origin(rewritten, seconds) == CLOTHING
    assert shipped_rules.origin(later, seconds) is None


# ── #1925: Balance's rules go through the cut, match only what they were written for, stay after a
# switch off and on, and stay out of an installation in the United States or Canada ──
GROCERIES = next(s for s in shipped_rules.SHIPPED_RULES if s.category_id == "cat_groceries")
TAX = next(s for s in shipped_rules.SHIPPED_RULES if s.category_id == "cat_tax")
# The four names the groceries rule filed that it was never written for (#1925), and the shop lines
# it was written for.
NOT_GROCERIES = ("Disney Plus", "NPO Plus", "Dirkzwager Advocaten", "Zelle payment to Dirk Smith")
GROCERY_LINES = ("PLUS SUPERMARKT", "Plus Utrecht", "PLUS Smit UTRECHT NLD", "CCV*PLUS DE JONG", "Dirk van den Broek",
                 "DIRK", "DIRK 1234 AMSTERDAM", "DIRK VDBROEK FIL1234", "Albert Heijn 1234", "ALDI 0815",
                 "Jumbo Utrecht", "Lidl", "Ekoplaza", "Picnic B.V.")


async def _add(inst: Install, rows: dict[str, tuple[str, str, float]]) -> None:
    async with inst.sessions() as s:
        for tx_id, (name, desc, amount) in rows.items():
            s.add(Transaction(id=tx_id, account_id="ing", booking_date=date(2026, 9, 2), amount=amount, currency="EUR",
                              counterparty_name=name, description=desc, category_id=CAT_UNCATEGORIZED,
                              is_internal_transfer=False, is_manual_override=False))
        await s.commit()


async def _rows(inst: Install, ids: list[str]) -> dict[str, tuple[str | None, str | None]]:
    async with inst.sessions() as s:
        return {i: (c, src) for i, c, src in (await s.execute(
            select(Transaction.id, Transaction.category_id, Transaction.categorization_source)
            .where(Transaction.id.in_(ids)))).all()}


def _matches(shipped: shipped_rules.ShippedRule, value: str) -> bool:
    from app.services.categorization import _rule_field_matches

    return _rule_field_matches(re.compile(shipped.pattern, re.IGNORECASE), shipped.match_field, value)


@pytest.mark.parametrize("name", NOT_GROCERIES)
def test_the_groceries_rule_leaves_the_names_it_was_not_written_for(name: str) -> None:
    assert not _matches(GROCERIES, name)


@pytest.mark.parametrize("name", GROCERY_LINES)
def test_the_groceries_rule_still_matches_the_shop_lines(name: str) -> None:
    assert _matches(GROCERIES, name)


async def test_the_four_names_are_not_filed_as_groceries_without_a_question(install: Install) -> None:
    """Acceptance (a): after the start and a Re-sort none of the four is filed as Groceries, by any step."""
    ids = {f"x{i}": (name, f"Naam: {name} | Omschrijving: 2026-09", -12.0) for i, name in enumerate(NOT_GROCERIES)}
    await _add(install, ids)

    await install.start()
    await install.resort()

    filed = await _rows(install, list(ids))
    assert len(filed) == 4
    assert [(ids[i][0], src) for i, (category, src) in sorted(filed.items()) if category == "cat_groceries"] == []
    async with install.sessions() as s:
        steps = [step for d in (await s.execute(select(CategorizationDecision).where(
            CategorizationDecision.transaction_id.in_(list(ids))))).scalars()
            for step in d.explanation_json["stage_trace"] if step["stage"] == "rule"]
    assert len(steps) == 4 and not [step for step in steps if step["matched"]], "no rule matches any of the four"


async def test_a_shipped_rule_switched_off_and_on_again_survives_start_over(install: Install) -> None:
    """Acceptance (b): off, on, Start over and a start leave ten of ten."""
    groceries = next(r for r in await install.rules() if r.category_id == "cat_groceries")
    for active in (False, True):
        response = await install.client.patch(f"/api/v1/rules/{groceries.id}", json={"is_active": active})
        assert response.status_code == 200, response.text

    async with install.sessions() as s:
        await reset.reset_categorisation(s, level="all", database_url=install.url)
    await install.start()

    rules = await install.rules()
    assert len(rules) == len(shipped_rules.SHIPPED_RULES) == 10
    assert {(r.pattern, r.match_field) for r in rules} == {s.key for s in shipped_rules.SHIPPED_RULES}
    assert await install.restored_rows() == [], "it stayed: nothing had to come back"


@contextmanager
def _in_the_united_states() -> Iterator[None]:
    apply_db_overrides({"INSTALLATION_COUNTRY": "US", "INSTALLATION_TIMEZONE": "America/New_York"})
    try:
        yield
    finally:
        apply_db_overrides({})


async def _withdrawn_rows(inst: Install) -> list[dict[str, Any]]:
    async with inst.sessions() as db:
        return list((await db.execute(
            select(ActivityEvent.detail_json).where(ActivityEvent.event == "rule.withdrawn").order_by(ActivityEvent.id)
        )).scalars().all())


async def test_an_installation_in_the_united_states_gets_no_dutch_rules(install: Install) -> None:
    """Acceptance (c), from the state a fresh database is in: the migrations seed the ten before the
    country is chosen. Choosing the United States takes them out, and neither a start nor Start over
    puts them back."""
    assert len(await install.rules()) == 10
    try:
        response = await install.client.put("/api/v1/region", json={"country": "US", "timezone": "America/New_York"})
        assert response.status_code == 200, response.text

        assert await install.rules() == []
        assert len(await _withdrawn_rows(install)) == 10, "each one taken out says so in the activity log"
        await install.start()
        assert await install.rules() == []
        async with install.sessions() as s:
            await reset.reset_categorisation(s, level="all", database_url=install.url)
        await install.start()

        assert await install.rules() == []
        assert await install.restored_rows() == []
    finally:
        apply_db_overrides({})


async def test_choosing_the_country_takes_out_only_balances_rules_and_back_they_come(install: Install) -> None:
    """A rule the reader switched off is theirs and stays; back in the Netherlands the ones taken out return."""
    off = next(r for r in await install.rules() if r.category_id == "cat_insurance")
    assert (await install.client.patch(f"/api/v1/rules/{off.id}", json={"is_active": False})).status_code == 200
    try:
        assert (await install.client.put("/api/v1/region", json={"country": "CA"})).status_code == 200
        assert [r.id for r in await install.rules()] == [off.id]

        assert (await install.client.put("/api/v1/region", json={"country": "NL"})).status_code == 200
    finally:
        apply_db_overrides({})

    rules = await install.rules()
    assert len(rules) == 10 and len(await install.restored_rows()) == 9
    assert next(r for r in rules if r.id == off.id).is_active is False


async def test_a_shipped_rule_switched_off_and_on_comes_back_from_another_country(install: Install) -> None:
    """Off and on again is as shipped, so the rule leaves with the country like the other nine, and the
    change that switch recorded does not keep it out when the country comes back: ten of ten."""
    telecom = next(r for r in await install.rules() if r.category_id == "cat_telecom")
    for active in (False, True):
        response = await install.client.patch(f"/api/v1/rules/{telecom.id}", json={"is_active": active})
        assert response.status_code == 200, response.text
    try:
        assert (await install.client.put("/api/v1/region", json={"country": "CA"})).status_code == 200
        assert await install.rules() == []
        assert (await install.client.put("/api/v1/region", json={"country": "NL"})).status_code == 200
    finally:
        apply_db_overrides({})
    await install.start()

    rules = await install.rules()
    assert {(r.pattern, r.match_field) for r in rules} == {s.key for s in shipped_rules.SHIPPED_RULES}
    assert len(rules) == 10
    async with install.sessions() as s:
        assert await shipped_rules.decisions(s) == {}


async def test_a_us_installation_that_holds_the_dutch_rules_files_none_and_start_over_leaves_none(
    install: Install, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A country set before #1925, or in `.env`: the ten stay until Start over, but the measurement on
    Dutch ledgers says nothing of an American one, so not even a rule at the line files there."""
    from app.services import automatic_filing

    monkeypatch.setattr(automatic_filing, "SHIPPED_RULES_AT_THE_LINE", frozenset({TAX.key}))
    await _add(install, {"u0": ("Dienst Toeslagen", "Naam: Dienst Toeslagen | Omschrijving: terugvordering", -80.0)})
    with _in_the_united_states():
        await install.resort()
        assert len(await install.rules()) == 10
        assert (await _rows(install, ["u0"]))["u0"] == (CAT_UNCATEGORIZED, None), "a proposal, not a filing"
        async with install.sessions() as s:
            await reset.reset_categorisation(s, level="all", database_url=install.url)

        assert await install.rules() == []


async def test_a_shipped_rule_under_the_line_asks_and_at_the_line_files(
    install: Install, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Acceptance (d), on a row only the shipped tax rule knows."""
    from app.services import automatic_filing

    await _add(install, {"y0": ("Dienst Toeslagen", "Naam: Dienst Toeslagen | Omschrijving: terugvordering", -80.0)})
    monkeypatch.setattr(automatic_filing, "SHIPPED_RULES_AT_THE_LINE", frozenset(), raising=False)
    await install.start()
    await install.resort()

    assert (await _rows(install, ["y0"]))["y0"] == (CAT_UNCATEGORIZED, None), "under the line: a question"
    async with install.sessions() as s:
        decision = (await s.execute(select(CategorizationDecision).where(CategorizationDecision.transaction_id == "y0"))).scalar_one()
    assert (decision.stage_name, decision.chosen_category_id, decision.explanation_json["held"]) == \
        ("rule", "cat_tax", "outside_cut"), "the rule's answer is the proposal"

    monkeypatch.setattr(automatic_filing, "SHIPPED_RULES_AT_THE_LINE", frozenset({TAX.key}), raising=False)
    await install.resort()

    assert (await _rows(install, ["y0"]))["y0"] == ("cat_tax", "rule"), "at the line: filed"


@pytest.mark.parametrize(("shipped", "value", "matches"), [
    (GROCERIES, "Ristorante Rinaldi", False),
    (GROCERIES, "ALDI SUED 0815", True),
    (next(s for s in shipped_rules.SHIPPED_RULES if s.category_id == "cat_insurance"), "M. Mickiewicz", False),
    (next(s for s in shipped_rules.SHIPPED_RULES if s.category_id == "cat_insurance"), "CZ Groep", True),
    (next(s for s in shipped_rules.SHIPPED_RULES if s.category_id == "cat_loans"), "Kosten dienstverlening 2026", False),
    (next(s for s in shipped_rules.SHIPPED_RULES if s.category_id == "cat_loans"), "Aflossing lening 12345", True),
    (next(s for s in shipped_rules.SHIPPED_RULES if s.category_id == "cat_loans"), "Persoonlijke lening", True),
])
def test_a_tightened_pattern_matches_what_it_was_written_for_and_not_the_rest(
    shipped: shipped_rules.ShippedRule, value: str, matches: bool,
) -> None:
    assert _matches(shipped, value) is matches
    assert shipped.earlier, "a tightened rule keeps the pattern installations still hold"


async def test_the_start_gives_an_earlier_pattern_this_releases_and_leaves_the_readers_alone(install: Install) -> None:
    """The database Alembic built holds the oldest patterns: the start brings Balance's rules up to
    date, as rules, without a restore row and without a decision; one the reader switched off is
    theirs and keeps its pattern; a decision recorded under an earlier pattern still holds."""
    loans = next(s for s in shipped_rules.SHIPPED_RULES if s.category_id == "cat_loans")
    insurance = next(r for r in await install.rules() if r.category_id == "cat_insurance")
    assert (await install.client.patch(f"/api/v1/rules/{insurance.id}", json={"is_active": False})).status_code == 200
    async with install.sessions() as s:  # deleted before #1925, so written down under the pattern it had
        await s.execute(delete(Rule).where(Rule.category_id == "cat_loans"))
        row = await s.get(AppSetting, shipped_rules.DECISIONS_KEY)
        assert row is not None
        row.value = json.dumps([*json.loads(row.value),
                                {"pattern": loans.patterns[-1], "field": loans.match_field, "decision": "deleted"}])
        await s.commit()

    await install.start()

    by_category = {r.category_id: r for r in await install.rules()}
    assert by_category["cat_groceries"].pattern == GROCERIES.pattern
    assert (by_category["cat_insurance"].pattern, by_category["cat_insurance"].is_active) == (insurance.pattern, False)
    assert "cat_loans" not in by_category, "deleted is deleted, under any pattern"
    assert await install.restored_rows() == []
    async with install.sessions() as s:
        decided = await shipped_rules.decisions(s)
    insurance_now = next(s for s in shipped_rules.SHIPPED_RULES if s.category_id == "cat_insurance")
    assert decided == {insurance_now.key: "changed", loans.key: "deleted"}


async def test_the_start_that_gives_a_shipped_rule_its_new_pattern_says_so_in_the_activity_log(install: Install) -> None:
    """One `rule.updated` row per rule the start rewrote, naming the pattern it has now; it moved no row."""
    await install.start()

    async with install.sessions() as s:
        rows = list((await s.execute(
            select(ActivityEvent.detail_json).where(ActivityEvent.event == "rule.updated")
        )).scalars().all())
    assert sorted((d["pattern"], d["field"], d["moved"]) for d in rows) == sorted(
        (s.pattern, s.match_field, 0) for s in shipped_rules.SHIPPED_RULES if s.earlier)
    assert len(rows) == 3


async def test_what_a_shipped_rule_filed_before_this_version_keeps_its_category(install: Install) -> None:
    """No re-sort after the fact (the main session's decision on #1925): a row a shipped rule filed
    before this version keeps its category through the first start after the update and its one-off
    jobs, also where the tightened pattern no longer matches it. Only a new answer meets the cut."""
    from app.services.automatic_filing import filings_outside_the_cut

    await _add(install, {"z0": ("Dienst Toeslagen", "terugvordering", -80.0), "z1": ("Dirk Jansen", "bedankt", -15.0),
                         "z2": ("Jumbo Utrecht", "Jumbo Utrecht NLD pas 001", -30.0)})
    async with install.sessions() as s:
        await s.execute(update(Transaction).where(Transaction.id == "z0").values(
            category_id="cat_tax", categorization_source="rule"))
        await s.execute(update(Transaction).where(Transaction.id.in_(["z1", "z2"])).values(
            category_id="cat_groceries", categorization_source="rule"))
        await s.commit()

    await install.start()
    await main._scheduled_resort_filings_outside_the_cut()
    await main._scheduled_file_what_the_new_cut_files()

    assert await _rows(install, ["z0", "z1", "z2"]) == {
        "z0": ("cat_tax", "rule"), "z1": ("cat_groceries", "rule"), "z2": ("cat_groceries", "rule")}
    async with install.sessions() as s:
        assert not {"z0", "z1", "z2"} & await filings_outside_the_cut(s)


@pytest.mark.parametrize("walk", ["re-sort", "full pass"])
async def test_what_a_shipped_rule_filed_before_keeps_its_category_through_every_walk(install: Install, walk: str) -> None:
    """Not only at the start: the Re-sort button, and the full pass the sync's retrain and an account's
    Reload run with no button pressed, keep it too. Only the reader's own rule outranks such a filing,
    and a payment out is still never income."""
    filed = {"z0": ("Dienst Toeslagen", "terugvordering", -80.0, "cat_tax"),  # the tax rule matches it now
             "z1": ("Dirk Jansen", "bedankt", -15.0, "cat_groceries"),  # only the earlier groceries pattern does
             "z2": ("Jumbo Utrecht", "Jumbo Utrecht NLD pas 001", -30.0, "cat_groceries"),  # the dictionary too
             "z3": ("Simpel", "Factuur 2026-09", -17.5, "cat_telecom"),  # a rule of the reader's names another
             "z4": ("Werkgever BV", "salaris september", -3000.0, "cat_salary")}  # out, so no salary
    await _add(install, {k: (name, desc, amount) for k, (name, desc, amount, _c) in filed.items()})
    async with install.sessions() as s:
        for tx_id, (*_row, category) in filed.items():
            await s.execute(update(Transaction).where(Transaction.id == tx_id).values(
                category_id=category, categorization_source="rule"))
        s.add(Rule(pattern="simpel", match_field="counterparty_name", category_id="cat_subscriptions", priority=1,
                   is_active=True))
        await s.commit()
    await install.start()

    if walk == "re-sort":
        await install.resort()
    else:
        async with install.sessions() as s:
            await recategorize_all(s, refresh_subscriptions=False)
            await s.commit()

    rows = await _rows(install, list(filed))
    assert {k: rows[k] for k in ("z0", "z1", "z2")} == {
        "z0": ("cat_tax", "rule"), "z1": ("cat_groceries", "rule"), "z2": ("cat_groceries", "rule")}
    assert rows["z3"] == ("cat_subscriptions", "rule"), "the reader's rule outranks it"
    assert rows["z4"][0] != "cat_salary", "a payment out is no income"


async def test_an_installation_that_ran_the_re_sort_on_main_does_not_run_it_again(
    install: Install, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The re-sort's revision is the one main ships, so the marker main wrote still says done."""
    from app.services import automatic_filing

    asked: list[str] = []

    async def _spy(_session: AsyncSession) -> set[str]:
        asked.append("filings_outside_the_cut")
        return set()

    async with install.sessions() as s:
        await s.merge(AppSetting(key="start_job.resort_filings_outside_the_cut", value="revision 1"))
        await s.commit()
    monkeypatch.setattr(automatic_filing, "filings_outside_the_cut", _spy)

    await main._scheduled_resort_filings_outside_the_cut()

    assert asked == [], "the re-sort ran again on a database main already sorted"


async def test_what_a_shipped_rule_at_the_line_filed_stays_filed(install: Install, monkeypatch: pytest.MonkeyPatch) -> None:
    """At the line a shipped rule files, so the start's re-sort has nothing to take from it, now or later."""
    from app.services import automatic_filing

    monkeypatch.setattr(automatic_filing, "SHIPPED_RULES_AT_THE_LINE", frozenset({TAX.key}))
    await _add(install, {"z0": ("Dienst Toeslagen", "Naam: Dienst Toeslagen | Omschrijving: terugvordering", -80.0)})
    await install.resort()

    assert (await _rows(install, ["z0"]))["z0"] == ("cat_tax", "rule")
    async with install.sessions() as s:
        assert "z0" not in await automatic_filing.filings_outside_the_cut(s)


async def test_a_row_a_shipped_rule_held_is_filed_once_the_rule_measures_at_the_line(
    install: Install, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The set is filled after the ledger was sorted: the start's one-off filing of what the cut now
    files takes the rows the rule held, and a second pass finds nothing."""
    from app.services import automatic_filing

    await _add(install, {"h0": ("Dienst Toeslagen", "Naam: Dienst Toeslagen | Omschrijving: terugvordering", -80.0)})
    await install.resort()
    assert (await _rows(install, ["h0"]))["h0"] == (CAT_UNCATEGORIZED, None)

    monkeypatch.setattr(automatic_filing, "SHIPPED_RULES_AT_THE_LINE", frozenset({TAX.key}))
    async with install.sessions() as s:
        assert "h0" in await automatic_filing.held_rows_the_cut_now_files(s)
    await main._scheduled_file_what_the_new_cut_files()

    assert (await _rows(install, ["h0"]))["h0"] == ("cat_tax", "rule")
    async with install.sessions() as s:
        assert "h0" not in await automatic_filing.held_rows_the_cut_now_files(s)
        # The cut's own rows wait for a tester's labels (#1926), a shipped rule's do not.
        assert not await start_jobs.done_for_this_version(s, "file_what_the_new_cut_files")


async def test_a_row_a_shipped_rule_held_keeps_asking_where_a_correction_took_the_rule_off_the_line(
    install: Install, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#1946: the start's one-off filing takes no row of a rule a correction took off the line here."""
    from app.services import automatic_filing

    await _add(install, {"h0": ("Dienst Toeslagen", "Naam: Dienst Toeslagen | Omschrijving: terugvordering", -80.0)})
    await install.resort()
    monkeypatch.setattr(automatic_filing, "SHIPPED_RULES_AT_THE_LINE", frozenset({TAX.key}))
    async with install.sessions() as s:
        await shipped_rules.record_off_the_line(s, TAX)
        await s.commit()
        assert "h0" not in await automatic_filing.held_rows_the_cut_now_files(s)
    await main._scheduled_file_what_the_new_cut_files()

    assert (await _rows(install, ["h0"]))["h0"] == (CAT_UNCATEGORIZED, None)


def test_a_key_the_line_gains_runs_the_filing_of_what_the_cut_now_files_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """The commit that fills the set needs no second edit for the start to file what it now files."""
    import importlib

    from app.services import automatic_filing

    before = start_jobs.JOB_REVISIONS["file_what_the_new_cut_files"]
    monkeypatch.setattr(automatic_filing, "SHIPPED_RULES_AT_THE_LINE",
                        automatic_filing.SHIPPED_RULES_AT_THE_LINE | {TAX.key})
    try:
        assert importlib.reload(start_jobs).JOB_REVISIONS["file_what_the_new_cut_files"] != before
    finally:
        monkeypatch.undo()
        importlib.reload(start_jobs)


def test_the_rules_at_the_line_are_shipped_rules_as_they_ship_now() -> None:
    """A key that is not a current shipped rule's would be read nowhere; a changed pattern is measured anew."""
    from app.services.automatic_filing import SHIPPED_RULES_AT_THE_LINE

    assert SHIPPED_RULES_AT_THE_LINE.issubset({s.key for s in shipped_rules.SHIPPED_RULES})


def test_the_groceries_rule_is_at_the_line_and_the_other_nine_are_not() -> None:
    """#1946: measured by the main session on the owner's DEV ledger and pinned sample on 4 October
    2026, groceries 71 of 71 right; telecom 4 of 4, dining, tax 3 of 3, clothing 2 of 2, the rest none."""
    from app.services.automatic_filing import SHIPPED_RULES_AT_THE_LINE

    assert {GROCERIES.key} == SHIPPED_RULES_AT_THE_LINE
    assert start_jobs.JOB_REVISIONS["file_what_the_new_cut_files"] == 2, "the start files what the rule held"


async def test_one_correction_takes_a_shipped_rule_off_the_line_for_good_start_over_included(install: Install) -> None:
    """#1946: one row the groceries rule filed, corrected on the question card's own call, takes the
    rule off the line on this installation, written down in `app_settings`. *Start over* keeps that
    record (an error stays an error): the rows it hands back are filed by the shops list, not the rule."""
    assert (await _rows(install, ["t3_0", "t3_1"])) == {"t3_0": ("cat_groceries", "rule"), "t3_1": ("cat_groceries", "rule")}
    async with install.sessions() as s:
        assert await shipped_rules.off_the_line(s) == set()

    response = await install.client.post("/api/v1/transactions/bulk-categorize",
                                         json={"transaction_ids": ["t3_0"], "category_id": "cat_shopping", "remember": False})
    assert response.status_code == 200, response.text

    async with install.sessions() as s:
        assert await shipped_rules.off_the_line(s) == {GROCERIES.key}
        await reset.reset_categorisation(s, level="all", database_url=install.url)
    async with install.sessions() as s:
        assert await shipped_rules.off_the_line(s) == {GROCERIES.key}, "an error stays an error"
    assert (await _rows(install, ["t3_0", "t3_1"])) == {
        "t3_0": ("cat_groceries", "dictionary"), "t3_1": ("cat_groceries", "dictionary")}
