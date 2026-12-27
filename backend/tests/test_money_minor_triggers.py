"""The dual write of #1847: every `*_minor` twin follows its Float on every kind of write.

The twins are kept by SQLite triggers, because a bulk `update()` and a raw `text()` UPDATE never
reach an ORM event. The migration creates them on a real database; `app/models/money_minor_triggers`
creates the same ones after every `create_all` (#1849), the build of the suite's own database, the
demo households and `scripts/seed_demo_db.py`. So every test that writes runs on both builds: the
real migration chain on a throwaway file, as `test_fts5_triggers.py` does, and `create_all` on
another; each writes through the ORM, a bulk `update()` and raw SQL.
`test_schema_matches_migrations.py` holds the two builds' trigger text equal.

A future `batch_alter_table` on one of these tables rebuilds it and drops its triggers without a
word; the first test here names every trigger that is gone.

The session sees what the triggers wrote (#1849): an object the ORM inserted or updated, or holds
while a trigger rewrites its twins from another row, carries the stored twin after the flush and
the commit. And a `create_all` of some tables gets the twin triggers of the money tables among them.
"""

from __future__ import annotations

import shutil
import sqlite3
from collections.abc import AsyncIterator
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy import FetchedValue, event, text, update
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session

import app.models  # noqa: F401 — registers every table on the metadata
from app.core.timezone import today_local
from app.models.account import Account
from app.models.account_balance_adjustment import AccountBalanceAdjustment
from app.models.account_balance_snapshot import AccountBalanceSnapshot
from app.models.app_setting import AppSetting
from app.models.auth import AuthUser
from app.models.base import Base
from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.models.category import Category
from app.models.crypto_wallet import CryptoWallet
from app.models.exchange_rate import ExchangeRate
from app.models.investment import Investment
from app.models.investment_snapshot import InvestmentSnapshot
from app.models.manual_asset import ManualAsset, ManualAssetValuation
from app.models.money_minor_triggers import MONEY_COLUMNS, REF, trigger_name
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.models.transaction_attachment import TransactionAttachment
from app.services import fx
from scripts.money_parity import seed as seed_household
from scripts.verify_money_migration import load_migration
from tests.alembic_template import database_at

BACKEND_DIR = Path(__file__).resolve().parents[1]


def money_columns() -> list[tuple[type, str]]:
    """(model, Float column) for every model column with a `*_minor` twin — read from the models."""
    by_table = {mapper.class_.__tablename__: mapper.class_ for mapper in Base.registry.mappers}
    found = []
    for table in Base.metadata.tables.values():
        for column in table.columns:
            if column.name.endswith("_minor"):
                found.append((by_table[table.name], column.name.removesuffix("_minor")))
    # THE INSTRUMENT FIRST: with no twin in the models every loop below checks nothing and passes.
    assert len(found) == 28, f"{len(found)} money columns carry a `*_minor` twin, not #1847's 29 less the one #1911 dropped"
    return sorted(found, key=lambda pair: (pair[0].__tablename__, pair[1]))


@pytest.fixture(scope="module")
def head_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """`alembic upgrade head` on an empty database: the run's template (`tests/alembic_template.py`)."""
    return database_at(tmp_path_factory.mktemp("money-minor-head") / "head.db", "head")


@pytest.fixture(scope="module")
def modelled_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The schema from the models, built as the suite, the demo households and the seed build it."""
    db = tmp_path_factory.mktemp("money-minor-create-all") / "modelled.db"
    made = sa.create_engine(f"sqlite:///{db}")
    Base.metadata.create_all(made)
    made.dispose()
    return db


@pytest.fixture(params=["migration", "create_all"])
def build(request: pytest.FixtureRequest) -> str:
    """Which way the database under test was built; `engine` copies that one."""
    return str(request.param)


@pytest.fixture
async def engine(build: str, request: pytest.FixtureRequest, tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    target = tmp_path / "ledger.db"
    shutil.copy(request.getfixturevalue("head_db" if build == "migration" else "modelled_db"), target)
    made = create_async_engine(f"sqlite+aiosqlite:///{target}")

    @event.listens_for(made.sync_engine, "connect")
    def _foreign_keys(dbapi_connection: Any, _record: Any) -> None:
        dbapi_connection.execute("PRAGMA foreign_keys = ON")  # as the app's own engine does

    yield made
    await made.dispose()


#: The value each column is first written with, and on which rows (model, primary key).
DAY = today_local()


async def seed(session: AsyncSession, *, commit: bool = True) -> list[object]:
    """One row in every table with a money column, through the ORM, all in EUR; `commit=False`
    leaves the last rows flushed, not committed. Returns the rows: a session holds an object it
    has flushed only as long as someone else does."""
    user = AuthUser(username="minor-owner", password_hash="x")
    session.add(user)
    await session.flush()
    owners: list[object] = [
        Account(id="acc-1", iban="NL00MINR0000000001", name="Main", balance=100.25, currency="EUR",
                savings_goal=5000.5, low_balance_threshold=50.1),
        Category(id="cat-minor", name="Minor", monthly_budget=250.75, target_amount=1000.1),
        Investment(id="inv-1", name="Fund", current_value=1500.55, cost_basis=1400.45, currency="EUR",
                   expected_monthly_payout=99.99),
        ManualAsset(id="ma-1", name="House", current_value=300000.0, currency="EUR"),
    ]
    session.add_all(owners)
    await session.flush()
    rows: list[object] = [
        Transaction(id="tx-1", account_id="acc-1", booking_date=DAY, amount=-12.34, currency="EUR"),
        AccountBalanceAdjustment(account_id="acc-1", old_balance=100.0, new_balance=100.25, delta=0.25),
        AccountBalanceSnapshot(account_id="acc-1", snapshot_date=DAY, balance=100.25),
        CryptoWallet(id="cw-1", label="w", blockchain="BTC", address="addr-minor", balance_native=0.01,
                     balance_eur=580.5),
        NetWorthSnapshot(snapshot_date=DAY, total_balance=12345.67),
        ManualAssetValuation(id="mv-1", asset_id="ma-1", as_of=DAY, value=299000.5, created_at=datetime(2026, 1, 1)),
        BudgetEnvelope(id="env-1", month_key=DAY.strftime("%Y-%m"), category_id="cat-minor", opening_balance=10.1,
                       budgeted_amount=20.2, spent_amount=5.3, rollover_in=0.0, rollover_out=0.0,
                       closing_balance=25.0),
        InvestmentSnapshot(id="is-1", investment_id="inv-1", snapshot_date=DAY, value_eur=1500.55),
        Rule(pattern="shop-minor", amount_min=-100.5, amount_max=-0.01),
    ]
    session.add_all(rows)
    await session.flush()
    papers: list[object] = [
        TransactionAttachment(transaction_id="tx-1", filename="r.pdf", storage_path="x/r.pdf", extracted_amount=12.34),
        BudgetEnvelopePosting(id="post-1", envelope_id="env-1", posting_type="allocate", amount=20.2,
                              source_type="manual"),
    ]
    session.add_all(papers)
    await (session.commit() if commit else session.flush())
    return [user, *owners, *rows, *papers]


async def minors(engine: AsyncEngine, model: type, column: str) -> list[tuple[float | None, int | None]]:
    """(Float, twin) for every row of the column's table."""
    async with engine.connect() as conn:
        rows = await conn.execute(text(f"SELECT {column}, {column}_minor FROM {model.__tablename__}"))  # noqa: S608 — names from the models
        return [(row[0], row[1]) for row in rows]


def cents(value: float) -> int:
    """The expected twin of an EUR test value, from its decimal text."""
    return round(float(value) * 100)


def mismatches(pairs: list[tuple[float | None, int | None]]) -> list[tuple[float | None, int | None]]:
    return [(value, minor) for value, minor in pairs if (value is None) != (minor is None)
            or (value is not None and minor != cents(value))]


def test_every_trigger_is_there_at_head(head_db: Path) -> None:
    with sqlite3.connect(head_db) as conn:
        present = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")}
    expected = set()
    for model, column in money_columns():
        expected |= {f"money_minor_{model.__tablename__}_{column}_ins", f"money_minor_{model.__tablename__}_{column}_upd"}
    expected |= {"money_minor_base_ins", "money_minor_base_upd",
                 "exchange_rates_quote_stale", "exchange_rate_history_quote_stale"}
    assert sorted(expected - present) == [], "a money trigger is missing at head: the twin stops following its Float"


async def test_an_orm_insert_fills_every_twin(engine: AsyncEngine) -> None:
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        await seed(session)
    wrong = {}
    for model, column in money_columns():
        pairs = await minors(engine, model, column)
        assert any(value is not None for value, _ in pairs), f"{model.__tablename__}.{column} was not seeded"
        if bad := mismatches(pairs):
            wrong[f"{model.__tablename__}.{column}"] = bad
    assert wrong == {}


@pytest.mark.parametrize("path", ["orm", "bulk", "raw"])
async def test_every_kind_of_update_moves_every_twin(engine: AsyncEngine, path: str) -> None:
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        await seed(session)
    new_value = {"orm": 7.77, "bulk": 8.88, "raw": 9.99}[path]
    wrong = {}
    for model, column in money_columns():
        async with maker() as session:
            if path == "orm":
                for row in (await session.execute(sa.select(model))).scalars():
                    setattr(row, column, new_value)
            elif path == "bulk":
                await session.execute(update(model).values({column: new_value}))
            else:
                await session.execute(text(f"UPDATE {model.__tablename__} SET {column} = :v"), {"v": new_value})  # noqa: S608 — names from the models
            await session.commit()
        pairs = await minors(engine, model, column)
        if bad := mismatches(pairs) or [p for p in pairs if p[0] != new_value]:
            wrong[f"{model.__tablename__}.{column}"] = bad
    assert wrong == {}


async def test_a_twin_follows_its_currency_its_owner_s_currency_and_the_base(engine: AsyncEngine, build: str) -> None:
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        await seed(session)
        await session.execute(text("UPDATE account_balance_snapshots SET balance = 5000"))
        await session.execute(text("UPDATE transactions SET amount = -1200"))
        await session.commit()

        account = await session.get(Account, "acc-1")
        assert account is not None
        account.currency = "JPY"
        account.balance = 150000.0
        await session.execute(update(Transaction).values(currency="JPY"))
        await session.commit()

        async with engine.connect() as conn:
            assert (await conn.execute(text("SELECT balance_minor FROM accounts"))).scalar_one() == 150000
            assert (await conn.execute(text("SELECT balance_minor FROM account_balance_snapshots"))).scalar_one() == 5000
            assert (await conn.execute(text("SELECT amount_minor FROM transactions"))).scalar_one() == -1200
            # The goal and the threshold are in the base, whatever the account holds.
            assert (await conn.execute(text("SELECT savings_goal_minor FROM accounts"))).scalar_one() == 500050
            # The receipt follows its booking into yen: 12.34 is no whole yen, so it rounds once.
            assert (await conn.execute(text("SELECT extracted_amount_minor FROM transaction_attachments"))).scalar_one() == 12

        setting = await session.get(AppSetting, "BASE_CURRENCY")
        if build == "migration":
            assert setting is not None and setting.value == "EUR"
            setting.value = "KWD"
        else:
            # create_all writes no setting: absent is the euro, the triggers' reading rule, and
            # every twin above was filled in euros without it. A base chosen later is an insert.
            assert setting is None
            session.add(AppSetting(key="BASE_CURRENCY", value="KWD"))
        await session.commit()
        async with engine.connect() as conn:
            assert (await conn.execute(text("SELECT monthly_budget_minor FROM categories WHERE id = 'cat-minor'"))).scalar_one() == 250750
            assert (await conn.execute(text("SELECT amount_min_minor FROM rules WHERE pattern = 'shop-minor'"))).scalar_one() == -100500


async def test_a_rate_that_moves_without_its_quote_loses_the_quote(engine: AsyncEngine) -> None:
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        session.add(ExchangeRate(currency="USD", rate=1.0 / 1.085, source="ecb", quote="1.085"))
        await session.commit()
        await session.execute(update(ExchangeRate).values(rate=1.0 / 1.085))  # the same publication again
        await session.commit()
        assert (await session.execute(text("SELECT quote FROM exchange_rates"))).scalar_one() == "1.085"

        await session.execute(update(ExchangeRate).values(rate=1.0 / 1.0912))
        await session.commit()
        assert (await session.execute(text("SELECT quote FROM exchange_rates"))).scalar_one() is None

        await session.execute(update(ExchangeRate).values(rate=1.0 / 1.1, quote="1.1"))
        await session.commit()
        assert (await session.execute(text("SELECT quote FROM exchange_rates"))).scalar_one() == "1.1"


# ── The session sees what the triggers wrote (#1849) ─────────────────────────────────────────────
# The triggers write a twin after the ORM's INSERT or UPDATE, so the object the ORM wrote does not
# know it; and the app's sessions keep an object's values past the commit (`expire_on_commit=False`).
# A money path that reads a twin off an object it wrote (or holds) earlier in the request read None
# or the old figure while the database held the right one.

NOT_LOADED = "<not loaded>"


async def stale_twins(session: AsyncSession, *, unloaded_ok: bool = False) -> dict[str, list[tuple[Any, Any]]]:
    """{table.twin: [(held, stored)]} for every twin a held object carries unlike its row.

    Read on the session's own connection, so a flushed, uncommitted row is the one compared. Held
    is what reading the attribute gives without the database: its value, None for a twin the ORM
    never loaded, or NOT_LOADED for one it unloaded, which counts unless `unloaded_ok`: an async
    session refuses the read that would fetch it (MissingGreenlet), so a money path would get an
    error, not a figure.
    """
    connection = await session.connection()
    wrong: dict[str, list[tuple[Any, Any]]] = {}
    compared: set[str] = set()
    for obj in list(session.identity_map.values()):
        state = sa.inspect(obj)
        table = state.mapper.local_table
        twins = [column for column in table.columns if column.name.endswith("_minor")]
        if not twins:
            continue
        where = state.mapper.primary_key[0] == state.identity[0]
        stored = (await connection.execute(sa.select(*twins).where(where))).one()
        for column, value in zip(twins, stored, strict=True):
            name = f"{table.name}.{column.name}"
            key = state.mapper.get_property_by_column(column).key
            held = state.dict.get(key, NOT_LOADED if key in state.expired_attributes else None)
            if value is not None:
                compared.add(name)
            if held != value and not (unloaded_ok and held == NOT_LOADED):
                wrong.setdefault(name, []).append((held, value))
    # THE INSTRUMENT FIRST: no held object, or no twin the trigger filled, and nothing is compared.
    assert len(compared) == 28, f"{len(compared)} twins held and filled, not the 28: {sorted(compared)}"
    return wrong


def test_every_twin_is_marked_as_written_by_the_database() -> None:
    """No DDL: `FetchedValue` tells SQLAlchemy the database sets the twin, on insert and on update."""
    marked = [
        f"{table.name}.{column.name}"
        for table in Base.metadata.tables.values()
        for column in table.columns
        if column.name.endswith("_minor")
        and isinstance(column.server_default, FetchedValue)
        and isinstance(column.server_onupdate, FetchedValue)
    ]
    assert len(marked) == 28, f"{len(marked)} of the 28 twins are marked: {sorted(marked)}"


@pytest.mark.parametrize("step", ["flush", "commit"])
async def test_the_session_holds_the_twin_its_insert_and_its_update_wrote(engine: AsyncEngine, step: str) -> None:
    """After an ORM insert and an ORM update the object carries the twin the trigger wrote."""
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        held = await seed(session, commit=step == "commit")
        assert await stale_twins(session) == {}, f"after the inserts' {step}"

        for model, column in money_columns():
            for obj in held:
                if isinstance(obj, model):
                    setattr(obj, column, 3.21)
        await (session.commit() if step == "commit" else session.flush())
        assert await stale_twins(session) == {}, f"after the updates' {step}"


async def test_a_bulk_update_leaves_no_old_twin_on_a_held_object(engine: AsyncEngine) -> None:
    """An ORM `update()` sets the new Float on the objects it matched; the twin it cannot know, so
    it unloads it, and the next read fetches it (`await session.refresh(obj)` in an async session)."""
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        held = await seed(session)
        for model, column in money_columns():
            await session.execute(update(model).values({column: 4.56}))
        await session.commit()
        assert await stale_twins(session, unloaded_ok=True) == {}
        assert len(held) == 16


async def test_an_owner_s_new_currency_and_a_new_base_reach_the_twins_the_session_holds(
    engine: AsyncEngine, build: str
) -> None:
    """A trigger that rewrites OTHER rows' twins — the owner's currency, the base — reaches the
    objects the session already holds, not only the row the ORM wrote."""
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        held = await seed(session)
        account = await session.get(Account, "acc-1")
        booking = await session.get(Transaction, "tx-1")
        snapshot = (await session.execute(sa.select(AccountBalanceSnapshot))).scalar_one()
        receipt = (await session.execute(sa.select(TransactionAttachment))).scalar_one()
        category = await session.get(Category, "cat-minor")
        assert account is not None and booking is not None and category is not None
        account.currency = "JPY"
        booking.currency = "JPY"
        await session.flush()
        assert (snapshot.balance_minor, receipt.extracted_amount_minor) == (100, 12)
        assert await stale_twins(session) == {}, "after the owners' new currency"

        setting = await session.get(AppSetting, "BASE_CURRENCY")
        if setting is None:  # create_all writes no setting; absent reads as the euro
            session.add(AppSetting(key="BASE_CURRENCY", value="KWD"))
        else:
            setting.value = "KWD"
        await session.commit()
        assert category.monthly_budget_minor == 250750
        assert await stale_twins(session) == {}, "after the new base"
        assert len(held) == 16


@pytest.mark.parametrize("table", sorted({column.table for column in MONEY_COLUMNS}))
def test_a_create_all_of_one_money_table_gets_its_twins_triggers(table: str) -> None:
    """A partial `create_all` holding a money table gets that table's twin triggers (#1849).

    Their bodies read `app_settings` (the base) and, for a twin in its owner's currency, the owner.
    A `create_all` without those got no twin trigger at all, and its twins stayed NULL: the
    property walks' four tables and the demo checks' categories did.
    """
    made = sa.create_engine("sqlite://")
    Base.metadata.create_all(made, tables=[Base.metadata.tables[table]])
    with made.connect() as conn:
        present = set(conn.execute(text("SELECT name FROM sqlite_master WHERE type = 'trigger'")).scalars())
    made.dispose()
    expected = {
        trigger_name(column, kind)
        for column in MONEY_COLUMNS
        if column.table == table
        for kind in ("ins", "upd", *(("ref",) if column.source == REF else ()))
    }
    assert expected and sorted(expected - present) == []


def test_a_create_all_of_some_tables_gets_the_triggers_whose_tables_it_holds(tmp_path: Path) -> None:
    """SQLite checks a trigger's body only when it fires: one naming a missing table breaks writes.

    So a trigger is made only where every table it names is there. A money table brings
    `app_settings` along (#1849); the base pair, which rewrites all eight base tables, needs them all.
    """
    made = sa.create_engine(f"sqlite:///{tmp_path / 'some.db'}")
    Base.metadata.create_all(made, tables=[Account.__table__, ExchangeRate.__table__])
    with Session(made) as session:
        tables = set(session.execute(text("SELECT name FROM sqlite_master WHERE type = 'table'")).scalars())
        present = set(session.execute(text("SELECT name FROM sqlite_master WHERE type = 'trigger'")).scalars())
        session.add_all([Account(id="acc-some", iban="NL00MINR0000000003", name="Some", balance=1.5, currency="EUR"),
                         ExchangeRate(currency="USD", rate=1.0 / 1.1, source="ecb", quote="1.1")])
        session.commit()
        session.execute(update(ExchangeRate).values(rate=1.0 / 1.2))
        session.commit()
        quote = session.execute(text("SELECT quote FROM exchange_rates")).scalar_one()
        twin = session.execute(text("SELECT balance_minor FROM accounts")).scalar_one()
    made.dispose()
    assert tables == {"accounts", "app_settings", "exchange_rates"}
    accounts = {trigger_name(column, kind) for column in MONEY_COLUMNS if column.table == "accounts"
                for kind in ("ins", "upd")}
    assert present == {"exchange_rates_quote_stale", *accounts}
    assert (quote, twin) == (None, 150)


async def test_the_suite_s_own_database_fills_the_twins(db_session: AsyncSession) -> None:
    """The database every other test runs on is a `create_all` one: its twins are filled too."""
    db_session.add(Account(id="acc-suite", iban="NL00MINR0000000002", name="Suite", balance=-42.1,
                           currency="EUR"))
    await db_session.flush()
    db_session.add(Transaction(id="tx-suite", account_id="acc-suite", booking_date=DAY, amount=-7.05,
                               currency="EUR"))
    await db_session.flush()
    twins = (await db_session.execute(text(
        "SELECT a.balance_minor, t.amount_minor FROM accounts AS a JOIN transactions AS t "
        "ON t.account_id = a.id WHERE a.id = 'acc-suite'"
    ))).one()
    assert tuple(twins) == (-4210, -705)


@pytest.mark.parametrize("household", ["nl", "us"])
def test_every_twin_equals_its_float_on_the_demo_households(household: str, tmp_path: Path) -> None:
    """Seeded as `scripts/money_parity.py seed` builds it: no twin missing, none a cent off.

    Measured against the migration's own column list, currency rule and rounding (the Float from
    its shortest text, half away from zero), not against the trigger text it checks.
    """
    mig = load_migration()
    database = tmp_path / f"{household}.db"
    seed_household(household, database, today_local())
    checked = 0
    missing: dict[str, int] = {}
    wrong: dict[str, int] = {}
    stray: dict[str, int] = {}
    # The migration's columns that still exist: a later migration dropped a table of its list (#1911).
    present = [col for col in mig.MONEY_COLUMNS if col in MONEY_COLUMNS]
    assert len(present) == len(MONEY_COLUMNS)
    with sqlite3.connect(database) as conn:
        for col in present:
            rows = conn.execute(
                f"SELECT t.{col.column}, t.{col.minor}, {mig.currency_sql(col, 't')} FROM {col.table} AS t"  # noqa: S608 — names from MONEY_COLUMNS
            ).fetchall()
            for value, minor, code in rows:
                if value is None:
                    if minor is not None:
                        stray[col.name] = stray.get(col.name, 0) + 1
                    continue
                checked += 1
                if minor is None:
                    missing[col.name] = missing.get(col.name, 0) + 1
                elif minor != mig._float_minor(value, code):
                    wrong[col.name] = wrong.get(col.name, 0) + 1
    # THE INSTRUMENT FIRST: a household that seeded nothing has no twin to get wrong.
    assert checked > 1000, f"only {checked} money values in the {household} household"
    assert (missing, wrong, stray) == ({}, {}, {})


class _EcbFeed:
    """`httpx.AsyncClient` stand-in for `fx.refresh_rates`: the same body for the daily feed and
    the ninety-day one. The ECB is never reached."""

    def __init__(self, day: str, usd: str) -> None:
        self.text = (
            '<gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01" '
            'xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">'
            f'<Cube><Cube time="{day}"><Cube currency="USD" rate="{usd}"/></Cube></Cube>'
            "</gesmes:Envelope>"
        )

    def __call__(self, **kwargs: object) -> _EcbFeed:
        return self

    async def __aenter__(self) -> _EcbFeed:
        return self

    async def __aexit__(self, *exc_info: object) -> bool:
        return False

    async def get(self, url: str) -> _EcbFeed:
        return self

    def raise_for_status(self) -> None:
        return None


async def test_a_refresh_writes_its_quote_with_its_rate_so_the_trigger_leaves_it(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1848: `fx.refresh_rates` writes the new publication's quote together with its rate, in the
    rate table and in the history, so `_quote_stale` (a rate that moved WITHOUT its quote) never
    fires on it; a coin's price, which has no quote, stays NULL."""
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        session.add(ExchangeRate(currency="BTC", rate=58000.5, source="coingecko"))
        await session.commit()
        monkeypatch.setattr(fx.httpx, "AsyncClient", _EcbFeed("2026-05-19", "1.0850"))
        await fx.refresh_rates(session)
        monkeypatch.setattr(fx.httpx, "AsyncClient", _EcbFeed("2026-05-20", "1.0912"))
        await fx.refresh_rates(session)

    async with engine.connect() as conn:
        rates = (await conn.execute(text("SELECT currency, rate, quote FROM exchange_rates"))).all()
        history = (await conn.execute(text("SELECT day, rate, quote FROM exchange_rate_history"))).all()
    assert sorted(rates) == [("BTC", 58000.5, None), ("USD", 1.0 / 1.0912, "1.0912")]
    assert sorted(history) == [("2026-05-19", 1.0 / 1.085, "1.0850"), ("2026-05-20", 1.0 / 1.0912, "1.0912")]
    async with maker() as session:
        assert await fx.load_quotes(session) == {"EUR": Decimal(1), "USD": Decimal("1.0912")}
        assert await fx.get_base_currency(session) == "EUR"


async def test_a_key_held_in_another_type_than_its_column_reads_back(db_session: AsyncSession) -> None:
    """`Account(id=1)` on a TEXT key: the column gives "1" back, and the read-back still finds the object.

    The read-back looked the row up by the key as the object held it, so an int key raised a
    KeyError at flush and took every test that builds an account that way with it (30 in the
    recurring suites).
    """
    account = Account(id=1, iban="NL00MINR0000000009", name="Int key", balance=12.34, currency="EUR")  # type: ignore[arg-type]  # the point: an int on a str key
    db_session.add(account)
    await db_session.flush()
    assert account.balance_minor == 1234
