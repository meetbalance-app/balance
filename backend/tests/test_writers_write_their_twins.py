"""The writers write every `*_minor` twin themselves (#1852, PR2): no trigger needed.

`app/models/money_minor_writer` computes each twin in Python, by the triggers' rule, on every ORM
insert and update, and rebases the stored twins that follow an owner's currency or the base. PR5
drops the triggers; so this file drops them first, writes through the ORM, and holds every stored
twin equal to what the trigger's own SQL (`minor_sql` over `currency_sql`) gives on the stored Float.
`test_money_minor_triggers.py` keeps the triggers' side; the two together say both writers agree.

A Core `insert()`/`update()` passes no mapper event: such a writer sets the twin itself, which the
last tests pin for the explicit twin the ORM must leave as it is, and for two such writers, the
sync's rescue of a balance and the erase's reset (the third, the pot move, is in
`test_core_writers_write_their_twins.py`, inside mutmut's selection; these two stay out of it,
because the erase builds its database from the migrations and the mutation run's sandbox holds none).
"""

from __future__ import annotations

import math
import random
import shutil
import sqlite3
import struct
from collections.abc import AsyncIterator
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import Session

import app.models  # noqa: F401 — registers every table on the metadata
from app.core.money import _MINOR_EXPONENTS
from app.data.shipped_categories import SHIPPED_CATEGORIES
from app.models import money_minor_writer
from app.models.account import Account
from app.models.account_balance_adjustment import AccountBalanceAdjustment
from app.models.account_balance_snapshot import AccountBalanceSnapshot
from app.models.app_setting import AppSetting
from app.models.base import Base
from app.models.budget_envelope import BudgetEnvelope
from app.models.category import Category
from app.models.investment import Investment
from app.models.manual_asset import ManualAsset
from app.models.money_minor_triggers import (
    BASE_CURRENCY_KEY,
    MONEY_COLUMNS,
    currency_sql,
    minor_sql,
)
from app.models.money_minor_writer import minor_of, restamp_sql
from app.models.transaction import Transaction
from app.models.transaction_attachment import TransactionAttachment
from scripts import erase_instance
from tests.alembic_template import database_at
from tests.conftest import _DEFAULT_CATEGORIES
from tests.test_money_minor_fill_matches_its_trigger import JUST_UNDER_A_HALF
from tests.test_money_minor_triggers import DAY, seed
from tests.test_schema_matches_migrations import _build_from_migrations
from tests.test_sync_balance_fetch_failure import _provider, _run, _session, _stored_row, _txn

TABLES = sorted({col.table for col in MONEY_COLUMNS})


@pytest.fixture(scope="module")
def triggerless_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The schema from the models with every `money_minor` trigger dropped, as PR5 will leave it."""
    db = tmp_path_factory.mktemp("writers-write-twins") / "ledger.db"
    made = sa.create_engine(f"sqlite:///{db}")
    Base.metadata.create_all(made)
    with made.begin() as conn:
        names = conn.execute(
            text("SELECT name FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'money_minor%'")
        ).scalars().all()
        # THE INSTRUMENT FIRST: with no trigger to drop, this file would test the triggers again.
        assert len(names) >= len(MONEY_COLUMNS), names
        for name in names:
            conn.execute(text(f'DROP TRIGGER "{name}"'))
    made.dispose()
    return db


@pytest.fixture
async def engine(triggerless_db: Path, tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    target = tmp_path / "ledger.db"
    shutil.copy(triggerless_db, target)
    made = create_async_engine(f"sqlite+aiosqlite:///{target}")

    @event.listens_for(made.sync_engine, "connect")
    def _foreign_keys(dbapi_connection: Any, _record: Any) -> None:
        dbapi_connection.execute("PRAGMA foreign_keys = ON")  # as the app's own engine does

    yield made
    await made.dispose()


async def wrong_twins(engine: AsyncEngine) -> tuple[dict[str, list[tuple[Any, ...]]], dict[str, int]]:
    """Every stored twin that differs from the trigger's SQL on its stored Float, and how many
    non-NULL figures were compared per money column."""
    wrong: dict[str, list[tuple[Any, ...]]] = {}
    figures: dict[str, int] = {}
    async with engine.connect() as conn:
        left = (
            await conn.execute(text("SELECT count(*) FROM sqlite_master WHERE name LIKE 'money_minor%'"))
        ).scalar_one()
        assert left == 0, "a money_minor trigger is back: this file would measure the trigger"
        for col in MONEY_COLUMNS:
            expected = minor_sql(f"t.{col.column}", currency_sql(col, "t"))
            rows = (
                await conn.execute(
                    text(f"SELECT t.rowid, t.{col.column}, t.{col.minor}, {expected} FROM {col.table} AS t")  # noqa: S608 — names from MONEY_COLUMNS
                )
            ).all()
            figures[f"{col.table}.{col.column}"] = sum(row[1] is not None for row in rows)
            bad = [tuple(row) for row in rows if row[2] != row[3]]
            if bad:
                wrong[f"{col.table}.{col.column}"] = bad
    return wrong, figures


def attr_of(obj: object, column: str) -> str:
    mapper = sa.inspect(type(obj), raiseerr=True)
    return mapper.get_property_by_column(mapper.local_table.c[column]).key


async def test_an_orm_insert_writes_every_twin(engine: AsyncEngine) -> None:
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        await seed(session)
    wrong, figures = await wrong_twins(engine)
    assert wrong == {}
    # THE INSTRUMENT: every money column holds a figure, or a column could be skipped unseen.
    assert [column for column, count in figures.items() if count == 0] == []
    assert len(figures) == len(MONEY_COLUMNS)


async def test_a_none_the_insert_leaves_to_the_column_s_default_gets_the_default_s_twin(
    engine: AsyncEngine,
) -> None:
    """An INSERT leaves out a column the object holds None in, so its default is stored: the twin is
    the default's, in the default currency, not NULL or the base's."""
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        await seed(session)
        session.add(AppSetting(key=BASE_CURRENCY_KEY, value="JPY"))
        await session.commit()
        session.add_all([
            Account(id="acc-none", iban="NL00MINR0000000009", name="Spare", balance=None, currency="EUR"),
            ManualAsset(id="ma-none", name="Boat", current_value=12.345, currency=None),
            BudgetEnvelope(id="env-none", month_key="2025-12", category_id="cat-minor", spent_amount=None),
            Transaction(id="tx-none", account_id="acc-1", booking_date=DAY, amount=-3.21, amount_minor=None,
                        currency="EUR"),
        ])
        await session.commit()
    async with engine.connect() as conn:
        held = (
            await conn.execute(text(
                "SELECT (SELECT balance_minor FROM accounts WHERE id = 'acc-none'),"
                " (SELECT current_value_minor FROM manual_assets WHERE id = 'ma-none'),"
                " (SELECT spent_amount_minor FROM budget_envelopes WHERE id = 'env-none'),"
                " (SELECT amount_minor FROM transactions WHERE id = 'tx-none')"
            ))
        ).one()
    assert tuple(held) == (0, 1235, 0, -321)
    wrong, _ = await wrong_twins(engine)
    assert wrong == {}


async def test_an_orm_update_of_every_figure_writes_its_twin(engine: AsyncEngine) -> None:
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        held = await seed(session)
        changed = 0
        for obj in held:
            table = getattr(type(obj), "__tablename__", "")
            for col in MONEY_COLUMNS:
                if col.table != table:
                    continue
                key = attr_of(obj, col.column)
                old = getattr(obj, key)
                setattr(obj, key, (old or 1.0) * 1.5 + 0.005)
                changed += 1
        assert changed == len(MONEY_COLUMNS)
        await session.commit()
    wrong, _ = await wrong_twins(engine)
    assert wrong == {}


async def test_a_new_currency_moves_the_row_s_twins_and_its_followers(engine: AsyncEngine) -> None:
    maker = async_sessionmaker(engine, expire_on_commit=False)
    async with maker() as session:
        await seed(session)
        account = await session.get(Account, "acc-1")
        booking = await session.get(Transaction, "tx-1")
        asset = await session.get(ManualAsset, "ma-1")
        fund = await session.get(Investment, "inv-1")
        assert account and booking and asset and fund
        account.currency = "JPY"
        booking.currency = "kwd"  # SQLite's UPPER: the ASCII letters
        asset.currency = "BHD"
        fund.currency = "usd"
        await session.commit()
    wrong, _ = await wrong_twins(engine)
    assert wrong == {}
    async with engine.connect() as conn:
        # The receipt follows its booking into dinars: three places.
        assert (await conn.execute(text("SELECT extracted_amount_minor FROM transaction_attachments"))).scalar_one() == 12340
        assert (await conn.execute(text("SELECT balance_minor FROM account_balance_snapshots"))).scalar_one() == 100


async def test_a_row_moved_to_another_owner_takes_that_owner_s_currency(engine: AsyncEngine) -> None:
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        await seed(session)
        session.add(Account(id="acc-2", iban="NL00MINR0000000002", name="Yen", balance=5.0, currency="JPY"))
        await session.flush()
        snapshot = (await session.execute(sa.select(AccountBalanceSnapshot))).scalar_one()
        snapshot.account_id = "acc-2"
        await session.commit()
    wrong, _ = await wrong_twins(engine)
    assert wrong == {}


async def test_an_owner_and_its_new_rows_in_one_flush(engine: AsyncEngine) -> None:
    """Whichever the unit of work writes first, the twins end on the owner's new currency."""
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        await seed(session)
        account = await session.get(Account, "acc-1")
        assert account is not None
        account.currency = "KWD"
        session.add(AccountBalanceAdjustment(account_id="acc-1", old_balance=1.0, new_balance=2.5, delta=1.5))
        session.add(AccountBalanceSnapshot(account_id="acc-1", snapshot_date=DAY.replace(day=1)
                                           if DAY.day != 1 else DAY.replace(day=2), balance=7.123))
        session.add(Account(id="acc-3", iban="NL00MINR0000000003", name="New", balance=3.3, currency="JPY"))
        session.add(AccountBalanceSnapshot(account_id="acc-3", snapshot_date=DAY, balance=3.3))
        await session.commit()
    wrong, _ = await wrong_twins(engine)
    assert wrong == {}


@pytest.mark.parametrize(
    ("model", "row_id", "first", "expired", "changed", "value"),
    [
        # The figure expired, the currency moves: the figure comes from the row as stored.
        (Account, "acc-1", {}, "balance", "currency", "KWD"),
        # The currency expired, the figure moves: the twin takes the stored yen, not the base.
        (Transaction, "tx-1", {"currency": "JPY"}, "currency", "amount", -1234.567),
        # The owner's key expired, the figure moves: the owner (in yen) is read from the row as stored.
        (AccountBalanceSnapshot, None, {"account_id": "acc-2"}, "account_id", "balance", 98.765),
    ],
    ids=["figure-expired", "currency-expired", "owner-key-expired"],
)
async def test_an_input_the_session_expired_is_read_from_the_stored_row(
    engine: AsyncEngine,
    model: type[Any],
    row_id: str | None,
    first: dict[str, Any],
    expired: str,
    changed: str,
    value: Any,
) -> None:
    """An expired attribute is not in the object's dict: the writer reads it from the row by its
    key, so the twin is the stored value's, not NULL, the base's, or left as it was."""
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        await seed(session)
        session.add(Account(id="acc-2", iban="NL00MINR0000000002", name="Yen", balance=5.0, currency="JPY"))
        await session.commit()
        if row_id is None:
            obj = (await session.execute(sa.select(model))).scalars().first()
        else:
            obj = await session.get(model, row_id)
        assert obj is not None
        for key, new in first.items():
            setattr(obj, attr_of(obj, key), new)
        await session.commit()
        session.expire(obj, [attr_of(obj, expired)])
        state = sa.inspect(obj)
        # THE INSTRUMENT: the input really is out of the dict, or this tests the dict again.
        assert attr_of(obj, expired) not in state.dict
        setattr(obj, attr_of(obj, changed), value)
        await session.commit()
    wrong, _ = await wrong_twins(engine)
    assert wrong == {}


@pytest.mark.parametrize(("changed", "value"), [("currency", "JPY"), ("balance", 98.765)])
async def test_an_object_the_session_expired_whole_is_found_by_its_identity(
    engine: AsyncEngine, changed: str, value: Any
) -> None:
    """A commit with expire_on_commit, a rollback or `expire(obj)` empties the whole dict, the key
    with it: the writer finds the row by the identity the session holds, so the account's twin and
    its followers' move to the new currency, and a new figure gets its twin."""
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        await seed(session)
        account = await session.get(Account, "acc-1")
        assert account is not None
        session.expire(account)
        state = sa.inspect(account)
        # THE INSTRUMENT: the key really is out of the dict, or this tests the dict again.
        assert attr_of(account, "id") not in state.dict
        setattr(account, attr_of(account, changed), value)
        await session.commit()
    wrong, _ = await wrong_twins(engine)
    assert wrong == {}


@pytest.mark.parametrize("first", ["insert", "update"])
async def test_a_new_base_rebases_what_the_base_prices(engine: AsyncEngine, first: str) -> None:
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        await seed(session)
        if first == "update":
            session.add(AppSetting(key=BASE_CURRENCY_KEY, value="EUR"))
            await session.commit()
            setting = await session.get(AppSetting, BASE_CURRENCY_KEY)
            assert setting is not None
            setting.value = "KWD"
        else:
            session.add(AppSetting(key=BASE_CURRENCY_KEY, value="JPY"))
        await session.commit()
    wrong, _ = await wrong_twins(engine)
    assert wrong == {}
    async with engine.connect() as conn:
        budget = (await conn.execute(text("SELECT monthly_budget_minor FROM categories"))).scalar_one()
        assert budget == (250750 if first == "update" else 251)


async def test_a_figure_set_to_none_drops_its_twin(engine: AsyncEngine) -> None:
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        await seed(session)
        category = await session.get(Category, "cat-minor")
        assert category is not None
        category.target_amount = None
        await session.commit()
    async with engine.connect() as conn:
        assert (await conn.execute(text("SELECT target_amount_minor FROM categories"))).scalar_one() is None
    wrong, _ = await wrong_twins(engine)
    assert wrong == {}


async def test_a_twin_the_writer_sets_is_left_as_set(engine: AsyncEngine) -> None:
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        await seed(session)
        session.add(Transaction(id="tx-2", account_id="acc-1", booking_date=DAY, amount=-1.0, amount_minor=-7,
                                currency="EUR"))
        await session.commit()
        booking = await session.get(Transaction, "tx-1")
        assert booking is not None
        booking.amount = -2.0
        booking.amount_minor = -9
        await session.commit()
    async with engine.connect() as conn:
        rows = (await conn.execute(text("SELECT id, amount_minor FROM transactions"))).all()
    twins = {row[0]: row[1] for row in rows}
    assert twins == {"tx-1": -9, "tx-2": -7}



async def test_an_insert_retried_after_a_rollback_writes_its_twin_again(engine: AsyncEngine) -> None:
    """The twin the writer put on a pending row is its own: a retry with a new figure is written anew."""
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        await seed(session)
        retried = Transaction(id="tx-2", account_id="acc-1", booking_date=DAY, amount=1.0, currency="EUR")
        session.add(retried)
        session.add(Transaction(id="tx-1", account_id="acc-1", booking_date=DAY, amount=3.0, currency="EUR"))
        with pytest.raises(sa.exc.IntegrityError):
            await session.commit()
        await session.rollback()
        assert retried.amount_minor == 100  # THE INSTRUMENT: the failed flush did write the twin
        retried.amount = 2.0
        session.add(retried)
        await session.commit()
    async with engine.connect() as conn:
        got = (await conn.execute(text("SELECT amount_minor FROM transactions WHERE id = 'tx-2'"))).scalar_one()
    assert got == 200
    wrong, _ = await wrong_twins(engine)
    assert wrong == {}


async def test_a_decimal_figure_gets_the_twin_of_its_float(engine: AsyncEngine) -> None:
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        await seed(session)
        session.add(Transaction(id="tx-2", account_id="acc-1", booking_date=DAY, amount=Decimal("10.255"),
                                currency="EUR"))
        await session.commit()
    async with engine.connect() as conn:
        got = (await conn.execute(text("SELECT amount, amount_minor FROM transactions WHERE id = 'tx-2'"))).one()
    assert got[0] == 10.255
    assert got[1] == minor_of(10.255, "EUR")
    wrong, _ = await wrong_twins(engine)
    assert wrong == {}

async def test_a_receipt_on_a_booking_the_session_does_not_hold(engine: AsyncEngine) -> None:
    """A REF row reads its owner's currency from the database, not from the session."""
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        await seed(session)
        await session.execute(text("UPDATE transactions SET currency = 'JPY'"))
        await session.commit()
    async with async_sessionmaker(engine)() as fresh:
        fresh.add(TransactionAttachment(transaction_id="tx-1", filename="s.pdf", storage_path="x/s.pdf",
                                        extracted_amount=99.5))
        await fresh.commit()
    async with engine.connect() as conn:
        got = (await conn.execute(text("SELECT extracted_amount_minor FROM transaction_attachments "
                                       "WHERE filename = 's.pdf'"))).scalar_one()
    assert got == 100  # 99.5 yen rounds half away from zero, once


@pytest.mark.parametrize("followers", [True, False])
async def test_a_core_update_restamps_its_row_and_its_followers(engine: AsyncEngine, followers: bool) -> None:
    """A Core UPDATE passes no mapper event: `restamp_sql` rewrites what it left behind."""
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        await seed(session)
    async with engine.begin() as conn:
        await conn.execute(sa.update(Account).where(Account.id == "acc-1").values(balance=4321.005, currency="JPY"))
    assert (await wrong_twins(engine))[0], "the instrument: a Core update leaves a stale twin"
    async with engine.begin() as conn:
        for statement in restamp_sql("accounts", followers=followers):
            await conn.execute(text(statement), {"id": "acc-1"})
    wrong, _ = await wrong_twins(engine)
    if followers:
        assert wrong == {}
    else:
        # The row itself is right; the rows that follow its currency are left for the caller.
        assert "accounts.balance" not in wrong
        assert wrong


class _NotSqlite:
    """A connection to a database that is not SQLite: any statement sent to it fails the test."""

    class dialect:  # noqa: N801 — the attribute SQLAlchemy's connection carries
        name = "postgresql"

    def execute(self, *_args: Any, **_kwargs: Any) -> Any:
        raise AssertionError("the writer sent SQL to a database that is not SQLite")


def test_on_a_database_that_is_not_sqlite_the_writer_does_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """The triggers' SQL rule is SQLite's (`typeof()`, `ROUND(x, 6)`), and on PostgreSQL the
    triggers are not created: there the writer sends nothing and sets no twin, as before #1852."""
    connection: Any = _NotSqlite()
    mapper = sa.inspect(Account)
    account = Account(id="pg-1", iban="NL00MINR0000000098", name="PG", balance=12.34, currency="EUR")
    money_minor_writer._before_insert(mapper, connection, account)
    assert account.balance_minor is None

    account.currency = "JPY"  # the owner's currency changes: the rebase of its followers
    money_minor_writer._after_owner_update(mapper, connection, account)
    money_minor_writer._before_update(mapper, connection, account)
    money_minor_writer._rebase(connection, "USD")
    assert account.balance_minor is None

    assert restamp_sql("accounts", followers=True), "the instrument: on SQLite it restamps"
    monkeypatch.setattr(money_minor_writer.get_settings(), "DATABASE_URL", "postgresql+asyncpg://u@db/balance")
    assert restamp_sql("accounts", followers=True) == []


def sqlite_minor(conn: sqlite3.Connection, value: float, currency: str) -> int | None:
    result = conn.execute(f"SELECT {minor_sql('?1', '?2')}", (value, currency)).fetchone()[0]  # noqa: S608 — the trigger's own SQL
    return None if result is None else int(result)


def test_minor_of_is_the_trigger_s_rule_bit_for_bit() -> None:
    """The Python rule against SQLite's on the values just under a half, the edges, and a random
    spread over every currency scale."""
    conn = sqlite3.connect(":memory:")
    rng = random.Random(1852)
    values = [value for *_, value, _twin in JUST_UNDER_A_HALF]
    values += [0.0, -0.0, 1.005, 2.675, 1.015, 1e15, -1e15, 9e13 + 0.005, 2**53 / 100, 9e15, 9.000000000000002e15,
               math.inf, -math.inf, math.nan, 1e300, 5e-324]
    for _ in range(20000):
        whole = rng.randint(-10**9, 10**9)
        half = (whole + 0.5) / 100
        values += [half, math.nextafter(half, math.inf), math.nextafter(half, -math.inf),
                   (whole + 0.4999995) / 100, rng.uniform(-9e13, 9e13), rng.randint(-10**8, 10**8) / 100 * 1.1,
                   struct.unpack("d", struct.pack("Q", rng.getrandbits(62)))[0] % 1e12]
    currencies = sorted({"EUR", "XYZ", *_MINOR_EXPONENTS})
    scales = {10 ** _MINOR_EXPONENTS.get(code, 2): code for code in currencies}
    # THE INSTRUMENT: the spread covers every scale the currency table knows.
    assert {1, 100, 1000} <= set(scales)
    wrong = [
        (value, code, sqlite_minor(conn, value, code), minor_of(value, code))
        for value in values
        for code in scales.values()
        if sqlite_minor(conn, value, code) != minor_of(value, code)
    ]
    assert wrong == []


async def test_a_balance_the_feed_rescued_writes_its_twin(
    engine: AsyncEngine,
) -> None:
    async with async_sessionmaker(engine, expire_on_commit=False)() as session:
        # The categories the sync files the row under, through the ORM so their twins are written.
        session.add_all(
            Category(**row, kind="income" if "cat_income" in (row["id"], row.get("parent_id")) else "expense")
            for row in _DEFAULT_CATEGORIES
        )
        await session.commit()
        await _stored_row(session)
        provider = _provider(refused={"acc-new-uid"}, pages={"acc-new-uid": [[_txn("tx-1", running="880.25")]]})

        await _run(session, [_session("sess-new", "acc-new-uid")], provider)

    async with engine.connect() as conn:
        stored = (
            await conn.exec_driver_sql("SELECT balance, balance_source, balance_minor FROM accounts WHERE id = 'acc-old-uid'")
        ).one()
    # THE INSTRUMENT: the Core UPDATE of the rescue ran, or the twin would be the ORM's own.
    assert stored[0] == pytest.approx(880.25)
    assert stored[1] == "transactions"
    assert stored[2] == 88025
    assert (await wrong_twins(engine))[0] == {}


def test_an_erase_resets_the_twins_of_the_shipped_categories(tmp_path: Path) -> None:
    database = tmp_path / "balance.db"
    database_at(database, "head", builder=_build_from_migrations)
    with sqlite3.connect(database) as conn:
        names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'money_minor%'")]
        assert names, "no money_minor trigger to drop: this test would measure nothing"
        for name in names:
            conn.execute(f'DROP TRIGGER "{name}"')

    shipped = SHIPPED_CATEGORIES[0][0]
    made = sa.create_engine(f"sqlite:///{database}")
    with Session(made) as db:
        category = db.get(Category, shipped)
        assert category is not None
        category.monthly_budget = 300.0
        category.target_amount = 50.0
        db.commit()
    made.dispose()
    with sqlite3.connect(database) as conn:
        # THE INSTRUMENT: the ORM wrote the twins, so a reset that forgets them leaves these.
        assert conn.execute(
            "SELECT monthly_budget_minor, target_amount_minor FROM categories WHERE id = ?", (shipped,)
        ).fetchone() == (30000, 5000)

    erase_instance.erase(database, {}, apply=True)

    with sqlite3.connect(database) as conn:
        assert conn.execute(
            "SELECT monthly_budget, monthly_budget_minor, target_amount, target_amount_minor FROM categories WHERE id = ?",
            (shipped,),
        ).fetchone() == (0, 0, None, None)
