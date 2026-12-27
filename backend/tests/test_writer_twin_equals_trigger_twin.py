"""The writer's twin against the trigger's twin, on the two Core writers PR5 leaves alone (#1852).

PR5 drops the `money_minor` triggers, and from then on `restamp_sql` is all that keeps a twin right
after a Core UPDATE: the sync's rescue of a balance from the running balance on the pages, which can
change the account's currency and so the twins of the rows that follow it, and the pot move
(`_shift`). Each test here makes one such write twice from the same seed:

* on a database whose triggers are dropped, as PR5 leaves it: the writer alone sets the twins;
* on a database with the triggers in place and the writer's restamp switched off (it returns no
  statement): the triggers alone set them.

Then every stored figure and every stored twin of every money table must be the same on both. A
disagreement between the writer and the trigger shows as a row whose twin differs; the twins are
also held to the integers worked out by hand, so a rule both sides got wrong is seen too.

The instruments: the trigger side is checked to hold its triggers and the writer side to hold none,
each side's restamp is checked to have been reached, and the twins are checked to have moved, so
neither side can pass by leaving the seed's twins standing.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import sqlalchemy as sa
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

import app.models  # noqa: F401 — registers every table on the metadata
from app.core.money import Money
from app.models.account import Account
from app.models.account_balance_adjustment import AccountBalanceAdjustment
from app.models.account_balance_snapshot import AccountBalanceSnapshot
from app.models.base import Base
from app.models.category import Category
from app.models.money_minor_triggers import MONEY_COLUMNS
from app.models.money_minor_writer import restamp_sql
from app.services import sync_service, transfer_matcher
from tests.conftest import _DEFAULT_CATEGORIES
from tests.test_sync_balance_fetch_failure import _provider, _run, _session, _stored_row, _txn
from tests.test_writers_write_their_twins import (  # noqa: F401 — fixtures, asked for by name
    engine,
    triggerless_db,
    wrong_twins,
)

Twins = dict[str, list[tuple[Any, ...]]]


@pytest.fixture(scope="module")
def triggered_db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The schema from the models with every `money_minor` trigger in place."""
    db = tmp_path_factory.mktemp("writer-twin-trigger-twin") / "ledger.db"
    made = sa.create_engine(f"sqlite:///{db}")
    Base.metadata.create_all(made)
    with made.connect() as conn:
        held = conn.execute(
            text("SELECT count(*) FROM sqlite_master WHERE type = 'trigger' AND name LIKE 'money_minor%'")
        ).scalar_one()
    made.dispose()
    # THE INSTRUMENT: without the triggers this side would measure the writer against itself.
    assert held >= len(MONEY_COLUMNS), held
    return db


@pytest.fixture
async def triggered(triggered_db: Path, tmp_path: Path) -> AsyncIterator[AsyncEngine]:
    target = tmp_path / "triggered.db"
    target.write_bytes(triggered_db.read_bytes())
    made = create_async_engine(f"sqlite+aiosqlite:///{target}")

    @event.listens_for(made.sync_engine, "connect")
    def _foreign_keys(dbapi_connection: Any, _record: Any) -> None:
        dbapi_connection.execute("PRAGMA foreign_keys = ON")  # as the app's own engine does

    yield made
    await made.dispose()


async def stored_twins(db: AsyncEngine) -> Twins:
    """Every money column's stored figure and twin, row by row."""
    out: Twins = {}
    async with db.connect() as conn:
        for col in MONEY_COLUMNS:
            rows = (
                await conn.execute(
                    text(f"SELECT rowid, {col.column}, {col.minor} FROM {col.table} ORDER BY rowid")  # noqa: S608 — names from MONEY_COLUMNS
                )
            ).all()
            out[f"{col.table}.{col.column}"] = [tuple(row) for row in rows]
    return out


def restamp_spy(*, through: bool) -> tuple[Callable[..., list[str]], list[str]]:
    """`restamp_sql` that records each table it was asked for, and gives its statements or none."""
    asked: list[str] = []

    def spy(table: str, *, followers: bool) -> list[str]:
        asked.append(f"{table}:{followers}")
        statements = restamp_sql(table, followers=followers)
        return statements if through else []

    return spy, asked


def twin_of(twins: Twins, column: str) -> list[Any]:
    return [row[2] for row in twins[column]]


async def _with_followers(db: AsyncEngine, account_id: str) -> None:
    """An adjustment and three daily snapshots of `account_id`: the rows that follow its currency.

    -1.005 is -100.49999999999999 cents as a double and 0.5005 is 500.49999999999994 thousandths:
    only the trigger's inner ROUND(x, 6) makes them -101 and 501, so a restamp without it disagrees.
    480.5 is a half in yen, and the delta is below zero: each currency's rounding of a follower is
    put to the test, of both signs, not only its scale."""
    async with async_sessionmaker(db, expire_on_commit=False)() as session:
        session.add(AccountBalanceAdjustment(account_id=account_id, old_balance=501.005, new_balance=500.0, delta=-1.005))
        session.add_all(
            AccountBalanceSnapshot(account_id=account_id, snapshot_date=date(2026, 10, day), balance=figure)
            for day, figure in ((1, 480.5), (2, 0.5005), (3, 500.0))
        )
        await session.commit()


async def _rescue_a_balance(db: AsyncEngine, currency: str, running: str) -> None:
    """The sync rescues the balance from the running balance on the pages, in `currency`."""
    async with async_sessionmaker(db, expire_on_commit=False)() as session:
        session.add_all(
            Category(**row, kind="income" if "cat_income" in (row["id"], row.get("parent_id")) else "expense")
            for row in _DEFAULT_CATEGORIES
        )
        await session.commit()
        await _stored_row(session)
    await _with_followers(db, "acc-old-uid")
    txn = _txn("tx-1", running=running)
    txn["balance_after_transaction"]["currency"] = currency
    async with async_sessionmaker(db, expire_on_commit=False)() as session:
        provider = _provider(refused={"acc-new-uid"}, pages={"acc-new-uid": [[txn]]})
        await _run(session, [_session("sess-new", "acc-new-uid")], provider)


@pytest.mark.parametrize(
    ("currency", "running", "balance", "followers"),
    [
        # A currency of no decimals: 480.5 and 0.5005 round half away from zero, -1.005 to -1.
        ("JPY", "880", 880, {"delta": [-1], "snapshot": [481, 1, 500]}),
        # Three decimals: 0.5005 is a double just under it, the trigger's ROUND(x, 6) lifts it to 501.
        ("KWD", "880.255", 880255, {"delta": [-1005], "snapshot": [480500, 501, 500000]}),
        # Two decimals, another currency than the seed's: the followers' integers stay, -1.005 at -101 only
        # by the inner ROUND(x, 6).
        ("USD", "880.25", 88025, {"delta": [-101], "snapshot": [48050, 50, 50000]}),
    ],
)
async def test_a_currency_the_sync_rescues_restamps_the_followers_as_the_trigger_does(
    engine: AsyncEngine,  # noqa: F811 — the fixture imported above, requested by name
    triggered: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    currency: str,
    running: str,
    balance: int,
    followers: dict[str, list[int]],
) -> None:
    """A currency change on an account with follower rows: the sync's Core UPDATE changes the
    account's currency, and the writer's restamp of the account and its followers equals what the
    triggers write for the same UPDATE."""
    trigger_spy, trigger_asked = restamp_spy(through=False)
    monkeypatch.setattr(sync_service, "restamp_sql", trigger_spy)
    await _rescue_a_balance(triggered, currency, running)
    by_trigger = await stored_twins(triggered)

    writer_spy, writer_asked = restamp_spy(through=True)
    monkeypatch.setattr(sync_service, "restamp_sql", writer_spy)
    await _rescue_a_balance(engine, currency, running)
    by_writer = await stored_twins(engine)

    # THE INSTRUMENT: on both sides the rescue's Core UPDATE ran and asked for the followers too.
    assert trigger_asked == writer_asked == ["accounts:True"]
    async with engine.connect() as conn:
        assert (
            await conn.exec_driver_sql("SELECT currency FROM accounts WHERE id = 'acc-old-uid'")
        ).scalar_one() == currency

    assert by_writer == by_trigger
    assert by_writer["accounts.balance"][0][2] == balance
    assert twin_of(by_writer, "account_balance_adjustments.delta") == followers["delta"]
    assert twin_of(by_writer, "account_balance_snapshots.balance") == followers["snapshot"]
    assert (await wrong_twins(engine))[0] == {}


async def _move_a_pot(db: AsyncEngine, currency: str, held: float, moved: str, sign: int) -> None:
    async with async_sessionmaker(db, expire_on_commit=False)() as session:
        session.add(Account(id="pot", iban="NL00MINR0000000099", name="Pot", balance=held, currency=currency, is_active=True, is_manual=True))
        await session.commit()
    await _with_followers(db, "pot")
    async with async_sessionmaker(db, expire_on_commit=False)() as session:
        account = await session.get(Account, "pot")
        assert account is not None
        assert await transfer_matcher._shift(session, account, Money(Decimal(moved), currency), sign) is True
        await session.commit()


@pytest.mark.parametrize(
    ("currency", "held", "moved", "sign", "twin"),
    [
        # A negative balance, further down and back up, in a currency other than EUR.
        ("USD", -250.75, "100.10", -1, -35085),
        ("GBP", -0.5, "1.25", 1, 75),
        ("CHF", 10.0, "20.01", -1, -1001),
        # A currency of no decimals, below zero.
        ("JPY", -500.0, "1234", -1, -1734),
        ("JPY", -1.0, "1234", 1, 1233),
        # A currency of three decimals, below zero and through it.
        ("KWD", -1.5, "0.125", -1, -1625),
        ("KWD", 0.1, "0.345", -1, -245),
    ],
)
async def test_a_pot_move_writes_the_trigger_s_twin(
    engine: AsyncEngine,  # noqa: F811 — the fixture imported above, requested by name
    triggered: AsyncEngine,
    monkeypatch: pytest.MonkeyPatch,
    currency: str,
    held: float,
    moved: str,
    sign: int,
    twin: int,
) -> None:
    """`_shift` on a negative balance, in currencies other than EUR, of 0, 2 and 3 decimals: the
    twin its restamp writes equals what the trigger writes on the same UPDATE, and the rows that
    follow the account's currency are equal on both sides."""
    trigger_spy, trigger_asked = restamp_spy(through=False)
    monkeypatch.setattr(transfer_matcher, "restamp_sql", trigger_spy)
    await _move_a_pot(triggered, currency, held, moved, sign)
    by_trigger = await stored_twins(triggered)

    writer_spy, writer_asked = restamp_spy(through=True)
    monkeypatch.setattr(transfer_matcher, "restamp_sql", writer_spy)
    await _move_a_pot(engine, currency, held, moved, sign)
    by_writer = await stored_twins(engine)

    # THE INSTRUMENT: on both sides the move took the SQL path, the one that restamps.
    assert trigger_asked == writer_asked == ["accounts:False"]

    assert by_writer == by_trigger
    assert by_writer["accounts.balance"][0][2] == twin
    assert (await wrong_twins(engine))[0] == {}
