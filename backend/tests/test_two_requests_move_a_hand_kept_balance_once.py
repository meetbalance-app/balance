"""Hiding a row, undoing an import and undoing a double-import repair move a hand-kept balance once,
also when two requests ask at the same moment (#1994).

Each route read the row, saw it visible (or hidden), asked the database more and then changed it,
and moved the balance in Python from the figure its session had read. Two requests that both read
the row before either wrote it both changed it, and each moved the balance: a pot of 1700 that a
hidden row gives 500 back to stood at 700. The change of state is one conditional UPDATE now, and
only the request whose UPDATE matched the row moves the balance, in SQL, from what the database
holds.

These run against a database FILE in WAL mode, with the production engine's pragmas and a
connection per session, because that is where two requests are two connections and a write waits
for the other's commit (as `test_one_time_credentials_are_spent_once.py`). Each request gets a
session of its own, and a session that has read the rows waits there until the other request has
read them too. Then the first goes on, and the second goes on once the first has committed, or as
soon as the first has written its first statement: then the second's write waits for the first's
commit inside SQLite.
"""
from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.deps import get_db, get_overlay_db
from app.api.v1.endpoints import duplicate_import as duplicate_import_endpoint
from app.core import database
from app.core.money import minor_exponent
from app.main import app
from app.models.account import Account
from app.models.import_run import ImportRun
from app.models.transaction import Transaction
from app.services import duplicate_import
from tests.schema_template import create_schema

pytestmark = pytest.mark.asyncio

_DAY = date(2026, 5, 10)
_CREATED = datetime(2026, 1, 1, 12, 0)
#: The second request goes on once the first has committed, or once it has written its first statement.
_RELEASES = ("after_commit", "after_first_write")


class _Turns:
    """Holds both requests until each has read the rows, then lets them go one after the other."""

    def __init__(self, release: str) -> None:
        self.release = release
        self.arrived = 0
        self.both_read = asyncio.Event()
        self.first_wrote = asyncio.Event()
        self.first_closed = asyncio.Event()

    async def arrive(self) -> int:
        self.arrived += 1
        turn = self.arrived
        if turn == 2:
            self.both_read.set()
        await asyncio.wait_for(self.both_read.wait(), timeout=10)
        if turn == 2:
            gate = self.first_closed if self.release == "after_commit" else self.first_wrote
            await asyncio.wait_for(gate.wait(), timeout=10)
        return turn


class _FileDatabase:
    def __init__(self, path: Path) -> None:
        self.engine = create_async_engine(
            f"sqlite+aiosqlite:///{path}",
            connect_args={"check_same_thread": False, "timeout": 30},
            poolclass=NullPool,
        )
        # The production engine's own pragmas: WAL, busy_timeout, foreign keys.
        event.listen(self.engine.sync_engine, "connect", database._configure_sqlite_pragmas)
        self.plain = async_sessionmaker(bind=self.engine, expire_on_commit=False, autoflush=False)

    def take_turns(self, turns: _Turns) -> None:
        """From here on every request gets a session of its own, held the first time it reads
        transactions (`db.get` or a select of rows)."""

        class TakesTurns(AsyncSession):
            turn: int | None = None

            async def _read_rows(self) -> None:
                if self.turn is None:
                    self.turn = await turns.arrive()

            async def get(self, entity: Any, ident: Any, **kwargs: Any) -> Any:
                row = await super().get(entity, ident, **kwargs)
                if entity is Transaction:
                    await self._read_rows()
                return row

            async def execute(self, statement: Any, *args: Any, **kwargs: Any) -> Any:
                result = await super().execute(statement, *args, **kwargs)
                described = getattr(statement, "column_descriptions", None) or [{}]
                if getattr(statement, "is_select", False) and described[0].get("entity") is Transaction:
                    await self._read_rows()
                elif self.turn == 1 and getattr(statement, "is_dml", False):
                    turns.first_wrote.set()
                return result

            async def close(self) -> None:
                await super().close()
                if self.turn == 1:
                    turns.first_wrote.set()
                    turns.first_closed.set()

        sessions = async_sessionmaker(
            bind=self.engine, class_=TakesTurns, expire_on_commit=False, autoflush=False
        )

        async def session_per_request() -> AsyncGenerator[AsyncSession, None]:
            async with sessions() as session:
                yield session

        app.dependency_overrides[get_db] = session_per_request
        app.dependency_overrides[get_overlay_db] = session_per_request

    async def balance(self, account_id: str) -> float:
        """The balance as stored, after checking that its minor-units twin (#1847) moved with it."""
        async with self.plain() as db:
            account = await db.get(Account, account_id)
            assert account is not None
            scale = 10 ** minor_exponent(account.currency)
            assert account.balance_minor == round(account.balance * scale), account.balance_minor
            return account.balance


@pytest_asyncio.fixture
async def file_db(tmp_path: Path) -> AsyncGenerator[_FileDatabase, None]:
    db = _FileDatabase(tmp_path / "balance.db")
    async with db.engine.begin() as conn:
        await conn.run_sync(create_schema)
    yield db
    await db.engine.dispose()


@pytest_asyncio.fixture
async def file_client(file_db: _FileDatabase) -> AsyncGenerator[AsyncClient, None]:
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
            yield ac
    finally:
        app.dependency_overrides.clear()


async def _seed(
    file_db: _FileDatabase,
    *rows: Transaction,
    cash: float = 0.0,
    pot: float = 0.0,
    run: bool = False,
    cash_currency: str = "EUR",
) -> None:
    async with file_db.plain() as db:
        db.add_all([
            Account(id="chk1994", iban="NL00TWOCHK0000019941", name="Checking", balance=0.0,
                    currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                    created_at=_CREATED),
            Account(id="sav1994", iban="NL00TWOSAV0000019942", name="Savings", balance=pot,
                    currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                    created_at=_CREATED),
            Account(id="cash1994", iban="NL00TWOCSH0000019943", name="Cash", balance=cash, currency=cash_currency,
                    is_active=True, is_manual=True, is_own_account=True, created_at=_CREATED),
        ])
        if run:
            db.add(ImportRun(id="run1994", created_at=_CREATED, account_id="chk1994", source_format="csv",
                             imported=len(rows)))
        await db.flush()
        db.add_all(rows)
        await db.commit()


def _moved_the_pot(row_id: str, **kwargs: Any) -> Transaction:
    """A debit of 500 that the one-sided pass booked into the hand-kept savings account."""
    return Transaction(id=row_id, account_id="chk1994", booking_date=_DAY, value_date=_DAY,
                       amount=-500.0, currency="EUR", counterparty_iban="NL00TWOSAV0000019942",
                       counterparty_name="Savings", moved_manual_account_id="sav1994",
                       moved_manual_minor_units=-50000, **kwargs)


def _typed(row_id: str, amount: float, currency: str = "EUR", **kwargs: Any) -> Transaction:
    """A row the reader typed by hand on the cash account: it moved that account by its amount."""
    return Transaction(id=row_id, account_id="cash1994", booking_date=_DAY, value_date=_DAY,
                       amount=amount, currency=currency, counterparty_name="Typed", **kwargs)


#: A row that moved a hand-kept balance: one the reader typed (30 on the cash account, which then
#: holds 1030), or a bank row the pass booked into the pot (500, the pot then holding 1500).
_KINDS = ("typed", "pot")


async def _seed_one_that_moved(
    file_db: _FileDatabase, kind: str, *, hidden: bool, survivor: bool = False
) -> tuple[str, str, float]:
    """Seed the row, visible (its move counted) or hidden (given back), and a survivor of the same
    amount when asked: the row's id, the account it moved, and that account's balance without it."""
    behind = {"duplicate_of_id": "manual_a1994" if kind == "typed" else "d1994"} if hidden else {}
    row = _typed("manual_a1994", 30.0, **behind) if kind == "typed" else _moved_the_pot("d1994", **behind)
    moved = 0.0 if hidden else (30.0 if kind == "typed" else 500.0)
    keep = [Transaction(id="keep1994", account_id="chk1994", booking_date=_DAY, value_date=_DAY,
                        amount=row.amount, currency="EUR", counterparty_name="Survivor")] if survivor else []
    await _seed(file_db, row, *keep, **{"cash" if kind == "typed" else "pot": 1000.0 + moved})
    return row.id, "cash1994" if kind == "typed" else "sav1994", 1000.0


@pytest.mark.parametrize("release", _RELEASES)
async def test_one_row_hidden_twice_at_once_gives_the_pot_its_move_back_once(
    file_client: AsyncClient, file_db: _FileDatabase, release: str
) -> None:
    await _seed(file_db, _moved_the_pot("d1994"), pot=1700.0)
    file_db.take_turns(_Turns(release))

    answers = await asyncio.gather(
        *(file_client.post("/api/v1/transactions/d1994/hide") for _ in range(2))
    )

    assert await file_db.balance("sav1994") == pytest.approx(1200.0)
    assert sorted(answer.json()["hidden"] for answer in answers) == [0, 1], [a.text for a in answers]


@pytest.mark.parametrize("release", _RELEASES)
async def test_one_typed_row_hidden_twice_at_once_gives_its_account_the_amount_back_once(
    file_client: AsyncClient, file_db: _FileDatabase, release: str
) -> None:
    await _seed(file_db, _typed("manual_a1994", 30.0), cash=130.0)
    file_db.take_turns(_Turns(release))

    answers = await asyncio.gather(
        *(file_client.post("/api/v1/transactions/manual_a1994/hide") for _ in range(2))
    )

    assert await file_db.balance("cash1994") == pytest.approx(100.0)
    assert sorted(answer.json()["hidden"] for answer in answers) == [0, 1], [a.text for a in answers]


@pytest.mark.parametrize("release", _RELEASES)
@pytest.mark.parametrize(
    ("currency", "first", "second", "held", "left"),
    [
        ("EUR", 30.0, 20.0, 150.0, 100.0),
        ("KWD", 0.333, 0.111, 1.5, 1.056),
        ("JPY", 300.0, 200.0, 1500.0, 1000.0),
    ],
)
async def test_two_typed_rows_hidden_at_once_each_give_their_amount_back(
    file_client: AsyncClient,
    file_db: _FileDatabase,
    release: str,
    currency: str,
    first: float,
    second: float,
    held: float,
    left: float,
) -> None:
    """Two rows, one account: each request moves the balance from what the database holds, not
    from the figure its session read before the other request wrote; on the account's own grid,
    three decimals for the dinar and none for the yen."""
    await _seed(
        file_db,
        _typed("manual_a1994", first, currency),
        _typed("manual_b1994", second, currency),
        cash=held,
        cash_currency=currency,
    )
    file_db.take_turns(_Turns(release))

    answers = await asyncio.gather(
        *(file_client.post(f"/api/v1/transactions/{tid}/hide") for tid in ("manual_a1994", "manual_b1994"))
    )

    assert await file_db.balance("cash1994") == pytest.approx(left)
    assert [answer.json()["hidden"] for answer in answers] == [1, 1], [a.text for a in answers]


@pytest.mark.parametrize("release", _RELEASES)
async def test_one_import_undone_twice_at_once_gives_the_pot_its_move_back_once(
    file_client: AsyncClient, file_db: _FileDatabase, release: str
) -> None:
    await _seed(file_db, _moved_the_pot("imp_1994", import_run_id="run1994"), pot=1700.0, run=True)
    file_db.take_turns(_Turns(release))

    answers = await asyncio.gather(
        *(file_client.post("/api/v1/transactions/import/runs/run1994/undo") for _ in range(2))
    )

    assert await file_db.balance("sav1994") == pytest.approx(1200.0)
    assert [answer.status_code for answer in answers] == [200, 200], [a.text for a in answers]
    assert sorted(answer.json()["hidden"] for answer in answers) == [0, 1]
    # The request that lost the row counts it as hidden already: the four counts still add up.
    for body in (answer.json() for answer in answers):
        assert body["hidden"] + body["already_hidden"] + body["kept_edited"] + body["kept_linked"] == 1


@pytest.mark.parametrize("release", _RELEASES)
async def test_one_repair_undone_twice_at_once_puts_the_pot_move_back_once(
    file_client: AsyncClient,
    file_db: _FileDatabase,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    release: str,
) -> None:
    """The double-import repair hid the copy and gave the pot its move back; the undo puts it back."""
    keep = Transaction(id="keep1994", account_id="chk1994", booking_date=_DAY, value_date=_DAY,
                       amount=-500.0, currency="EUR", counterparty_name="Savings")
    await _seed(file_db, keep, _moved_the_pot("copy1994", duplicate_of_id="keep1994"), pot=1200.0)
    ledger = tmp_path / duplicate_import.LEDGER_NAME
    ledger.write_text(json.dumps({"hidden": ["copy1994"], "renamed": {}, "moves_taken_back": True}))
    monkeypatch.setattr(duplicate_import_endpoint, "_ledger_path", lambda: ledger)
    monkeypatch.setattr(duplicate_import, "schedule_warm_count", lambda: None)
    file_db.take_turns(_Turns(release))

    answers = await asyncio.gather(*(file_client.post("/api/v1/duplicate-import/undo") for _ in range(2)))

    assert await file_db.balance("sav1994") == pytest.approx(1700.0)
    assert [answer.status_code for answer in answers] == [200, 200], [a.text for a in answers]
    assert sorted(answer.json()["restored"] for answer in answers) == [0, 1]


# The routes beside them (review of #1994): each read the row's state in Python and moved the
# balance twice once the move became SQL. A typed row's own account is read with the row, so while
# the move was Python two requests wrote one figure and the account moved once by accident.
# Merge, put-back and hide-again read the row again in their loop (the session holds rows weakly,
# so what `_load_rows` read is gone by then): after the first request's commit the second finds
# it changed and skips it, so for them only `after_first_write` reaches the race.


@pytest.mark.parametrize("release", _RELEASES)
async def test_one_typed_row_deleted_twice_at_once_gives_its_account_the_amount_back_once(
    file_client: AsyncClient, file_db: _FileDatabase, release: str
) -> None:
    await _seed(file_db, _typed("manual_a1994", 30.0), cash=130.0)
    file_db.take_turns(_Turns(release))

    answers = await asyncio.gather(
        *(file_client.delete("/api/v1/transactions/manual_a1994") for _ in range(2))
    )

    assert await file_db.balance("cash1994") == pytest.approx(100.0)
    assert [answer.status_code for answer in answers] == [204, 204], [a.text for a in answers]


@pytest.mark.parametrize("release", _RELEASES)
@pytest.mark.parametrize("kind", _KINDS)
async def test_one_row_put_back_twice_at_once_makes_its_move_once(
    file_client: AsyncClient, file_db: _FileDatabase, release: str, kind: str
) -> None:
    """The Undo after a hide or a merge, sent twice."""
    row_id, account_id, without = await _seed_one_that_moved(file_db, kind, hidden=True)
    file_db.take_turns(_Turns(release))

    answers = await asyncio.gather(
        *(
            file_client.post("/api/v1/transactions/duplicate-suspects/unmerge", json={"ids": [row_id]})
            for _ in range(2)
        )
    )

    assert await file_db.balance(account_id) == pytest.approx(without + (30.0 if kind == "typed" else 500.0))
    assert sorted(answer.json()["restored"] for answer in answers) == [0, 1], [a.text for a in answers]


@pytest.mark.parametrize("release", _RELEASES)
@pytest.mark.parametrize("kind", _KINDS)
async def test_one_row_merged_twice_at_once_gives_its_move_back_once(
    file_client: AsyncClient, file_db: _FileDatabase, release: str, kind: str
) -> None:
    row_id, account_id, without = await _seed_one_that_moved(file_db, kind, hidden=False, survivor=True)
    file_db.take_turns(_Turns(release))

    answers = await asyncio.gather(
        *(
            file_client.post(
                "/api/v1/transactions/duplicate-suspects/merge",
                json={"keep_id": "keep1994", "hide_ids": [row_id]},
            )
            for _ in range(2)
        )
    )

    assert await file_db.balance(account_id) == pytest.approx(without)
    assert sorted(answer.json()["merged"] for answer in answers) == [0, 1], [a.text for a in answers]


@pytest.mark.parametrize("release", _RELEASES)
@pytest.mark.parametrize("kind", _KINDS)
@pytest.mark.parametrize("behind", ["itself", "survivor"])
async def test_one_row_hidden_again_twice_at_once_gives_its_move_back_once(
    file_client: AsyncClient, file_db: _FileDatabase, release: str, kind: str, behind: str
) -> None:
    """The Undo of a group put back, sent twice: the row back on its own, or behind its survivor."""
    row_id, account_id, without = await _seed_one_that_moved(file_db, kind, hidden=False, survivor=True)
    file_db.take_turns(_Turns(release))
    rows = [{"id": row_id, "duplicate_of_id": row_id if behind == "itself" else "keep1994"}]

    answers = await asyncio.gather(
        *(file_client.post("/api/v1/transactions/duplicate-suspects/hide-again", json={"rows": rows}) for _ in range(2))
    )

    assert await file_db.balance(account_id) == pytest.approx(without)
    assert sorted(answer.json()["hidden"] for answer in answers) == [0, 1], [a.text for a in answers]
    assert [answer.json()["left"] for answer in answers] == [0, 0]
