"""A statement imported twice: the app notices, the reader repairs it from the screen (#847).

WHAT HAS TO HOLD, and what these pin:

  THE COUNT IS STORED, NOT SCANNED ON THE REQUEST. `GET /duplicate-import` returns what the
  background scan stored — `measured: false` and zeros until it has run — and the request's own
  query log holds no self-join. On 200k rows the scan takes four seconds; four seconds on the
  dashboard request is the thing this design refuses.

  THE COUNT IS UNCAPPED. The suspects endpoint stops carrying groups at 200 and said 493 where
  there were 1,520; a notice that under-counts by a factor of three is the same lie in a new place.

  THE NOTICE READS THE STORED FIGURE, is absent on a clean ledger, absent while nothing has been
  measured, and absent after the repair.

  THE BUTTON AND THE COMMAND LINE ARE ONE REPAIR. The same rules, the same run record at the same
  path: `--undo` from the script restores the button's run, and the endpoint's undo restores the
  script's. A merge made by hand survives either undo.

  THE SPLIT SCAN IS THE RULE. `same_movement_halves` unioned gives exactly the pairs
  `same_movement` gives — the ledger from `test_duplicate_one_definition` has one pair down each
  branch and four rejections, so a divergence on either side would show.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import date, datetime
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints import transactions as txn_endpoints
from app.models.account import Account
from app.models.activity_event import ActivityEvent
from app.models.transaction import Transaction
from app.services import alerts, duplicate_import
from app.services.database_backup import NoRoomForCopy
from scripts import _repair_backup
from scripts import undo_duplicate_import as tool
from tests.test_duplicate_one_definition import _pairs_from_the_rule
from tests.test_duplicate_one_definition import _seed as _seed_one_definition_ledger

IBAN = "NL91ABNA0417164300"
# Statement rows (`imp_`): two ids a bank issued are two bookings, never one imported twice (#1964).
RUN_ONE = datetime(2026, 6, 13, 11, 0, 0)
RUN_TWO = datetime(2026, 8, 1, 9, 30, 0)


async def _account(db: AsyncSession) -> Account:
    account = (await db.execute(select(Account).limit(1))).scalar_one_or_none()
    if account is None:
        account = Account(id="acc_dbl", name="Current", iban="NL01BANK0000000042", balance=0.0)
        db.add(account)
        await db.flush()
    return account


async def _row(
    db: AsyncSession,
    txn_id: str,
    *,
    when: datetime,
    day: date = date(2018, 4, 12),
    amount: float = -25.0,
    name: str = "Kiosk",
) -> Transaction:
    account = await _account(db)
    txn = Transaction(
        id=txn_id,
        account_id=account.id,
        booking_date=day,
        amount=amount,
        currency="EUR",
        counterparty_name=name,
        counterparty_iban=IBAN,
        description="Naam: Kiosk | Omschrijving: Krant",
        created_at=when,
    )
    db.add(txn)
    await db.commit()
    return txn


@pytest.fixture
def _ledger_here(tmp_path, monkeypatch: pytest.MonkeyPatch):
    """The run record and the backup inside the test's own directory — for BOTH readers."""
    monkeypatch.setattr(_repair_backup, "repair_backup_dir", lambda _url: tmp_path)
    monkeypatch.setattr(_repair_backup, "take_repair_backup", lambda _url, _tag: tmp_path / "copy.db")
    monkeypatch.setattr(tool, "repair_backup_dir", lambda _url: tmp_path)
    monkeypatch.setattr(tool, "take_repair_backup", lambda _url, _tag: tmp_path / "copy.db")
    return tmp_path


@pytest.fixture(autouse=True)
def _forget_the_count():
    """Each test starts with no measurement, the way a process does."""
    duplicate_import.invalidate_count()
    yield
    duplicate_import.invalidate_count()


async def _run_cli(session: AsyncSession, monkeypatch: pytest.MonkeyPatch, *argv: str) -> None:
    monkeypatch.setattr(tool.sys, "argv", ["undo_duplicate_import", *argv])

    class _Ctx:
        async def __aenter__(self) -> AsyncSession:
            return session

        async def __aexit__(self, *_: object) -> None:
            return None

    import app.core.database as db_module

    monkeypatch.setattr(db_module, "AsyncSessionLocal", lambda: _Ctx())
    await tool.main()


# ── the count ──────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_the_count_is_stored_and_the_request_runs_no_scan(
    client: AsyncClient, db_session: AsyncSession, _ledger_here
) -> None:
    await _row(db_session, "imp_keep", when=RUN_ONE)
    await _row(db_session, "imp_hide", when=RUN_TWO)

    statements: list[str] = []

    def _watch(_conn, _cursor, statement, *_args) -> None:
        statements.append(statement)

    engine = db_session.get_bind()
    event.listen(engine, "before_cursor_execute", _watch)
    try:
        before = await client.get("/api/v1/duplicate-import")
    finally:
        event.remove(engine, "before_cursor_execute", _watch)
    assert before.status_code == 200, before.text
    assert before.json()["measured"] is False
    assert before.json()["hidden_rows"] == 0
    assert not [s for s in statements if "transactions AS t1" in s], (
        "the request ran the self-join itself"
    )

    await duplicate_import.measure_count(db_session)
    after = await client.get("/api/v1/duplicate-import")
    body = after.json()
    assert body["measured"] is True
    assert body["hidden_rows"] == 1
    assert body["pairs"] == 1
    assert body["measured_at"] is not None
    assert body["undo_available"] is False


@pytest.mark.asyncio
async def test_the_count_is_uncapped_where_the_screen_is_not(
    client: AsyncClient, db_session: AsyncSession, _ledger_here
) -> None:
    account = await _account(db_session)
    pairs = txn_endpoints._DUP_MAX_GROUPS + 50
    for i in range(pairs):
        for run, when in (("a", RUN_ONE), ("b", RUN_TWO)):
            db_session.add(
                Transaction(
                    id=f"imp_{i}_{run}",
                    account_id=account.id,
                    booking_date=date(2018, 1, 1),
                    amount=-(10.0 + i),
                    currency="EUR",
                    counterparty_name=f"Shop {i}",
                    counterparty_iban=IBAN,
                    description=f"Order {i}",
                    created_at=when,
                )
            )
    await db_session.commit()

    count = await duplicate_import.measure_count(db_session)
    assert count.pairs == pairs
    assert count.hidden_rows == pairs

    txn_endpoints._invalidate_duplicate_cache()
    screen = (await client.get("/api/v1/transactions/duplicate-suspects")).json()
    assert screen["returned_groups"] < pairs, "the screen's list is bounded; the count must not be"


@pytest.mark.asyncio
async def test_the_split_scan_is_the_rule(db_session: AsyncSession) -> None:
    await _seed_one_definition_ledger(db_session)
    from_the_rule = {p for p in await _pairs_from_the_rule(db_session) if p[0].startswith(("dup_", "no_"))}
    from_the_scan = {p for p in await duplicate_import.suspect_pairs(db_session) if p[0].startswith(("dup_", "no_"))}
    assert from_the_scan == from_the_rule == {("dup_iban_a", "dup_iban_b"), ("dup_name_a", "dup_name_b")}


# ── the notice ─────────────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_the_notice_reads_the_stored_count_and_retires_at_zero(
    client: AsyncClient, db_session: AsyncSession, _ledger_here
) -> None:
    await _row(db_session, "imp_keep", when=RUN_ONE)
    await _row(db_session, "imp_hide", when=RUN_TWO)

    assert alerts._double_import_alerts() == [], "nothing measured, nothing said"

    await duplicate_import.measure_count(db_session)
    [notice] = alerts._double_import_alerts()
    assert notice.kind == "double_import"
    assert notice.amount == 1.0
    assert notice.limit == 1.0

    repaired = await client.post("/api/v1/duplicate-import/repair")
    assert repaired.status_code == 200, repaired.text
    assert repaired.json()["hidden"] == 1
    assert alerts._double_import_alerts() == [], "a repair forgets the old figure at once"
    await duplicate_import.measure_count(db_session)
    assert alerts._double_import_alerts() == []


@pytest.mark.asyncio
async def test_one_statement_listing_a_payment_twice_is_not_a_re_import(
    db_session: AsyncSession, _ledger_here
) -> None:
    await _row(db_session, "imp_a", when=RUN_ONE)
    await _row(db_session, "imp_b", when=RUN_ONE)

    count = await duplicate_import.measure_count(db_session)
    assert count.pairs == 1
    assert count.hidden_rows == 0
    assert alerts._double_import_alerts() == []


# ── the button and the command line ────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_the_button_and_the_cli_undo_each_other(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, _ledger_here
) -> None:
    await _row(db_session, "imp_keep", when=RUN_ONE)
    hidden = await _row(db_session, "imp_hide", when=RUN_TWO)
    by_hand = await _row(db_session, "imp_hand", when=RUN_ONE, day=date(2019, 7, 1), amount=-9.0)
    by_hand.duplicate_of_id = "imp_keep"
    await db_session.commit()

    # The button's run, the script's undo.
    repaired = await client.post("/api/v1/duplicate-import/repair")
    assert repaired.status_code == 200, repaired.text
    assert repaired.json() == {"hidden": 1, "renamed": 0, "backup": "copy.db"}
    await db_session.refresh(hidden)
    assert hidden.duplicate_of_id == "imp_keep"
    record = json.loads((_ledger_here / tool.LEDGER_NAME).read_text())
    assert record["hidden"] == ["imp_hide"]
    assert (await client.get("/api/v1/duplicate-import")).json()["undo_available"] is True

    await _run_cli(db_session, monkeypatch, "--undo")
    await db_session.refresh(hidden)
    await db_session.refresh(by_hand)
    assert hidden.duplicate_of_id is None
    assert by_hand.duplicate_of_id == "imp_keep", "a merge made by hand survives the undo"
    assert not (_ledger_here / tool.LEDGER_NAME).exists()

    # The script's run, the button's undo.
    await _run_cli(db_session, monkeypatch, "--apply")
    await db_session.refresh(hidden)
    assert hidden.duplicate_of_id == "imp_keep"

    undone = await client.post("/api/v1/duplicate-import/undo")
    assert undone.status_code == 200, undone.text
    assert undone.json() == {"restored": 1, "hidden_by_run": 1, "names_back": 0}
    await db_session.refresh(hidden)
    assert hidden.duplicate_of_id is None
    assert (await client.get("/api/v1/duplicate-import")).json()["undo_available"] is False
    assert (await client.post("/api/v1/duplicate-import/undo")).status_code == 404

    events = (
        await db_session.execute(select(ActivityEvent).order_by(ActivityEvent.occurred_at))
    ).scalars().all()
    assert [(e.kind, e.event) for e in events] == [
        ("import", "import.double_repaired"),
        ("import", "import.double_repair_undone"),
    ]
    assert events[0].detail_json == {"hidden": 1, "renamed": 0}


@pytest.mark.asyncio
async def test_a_repair_with_nothing_to_hide_writes_nothing(
    client: AsyncClient, db_session: AsyncSession, _ledger_here
) -> None:
    await _row(db_session, "imp_solo", when=RUN_ONE)

    repaired = await client.post("/api/v1/duplicate-import/repair")
    assert repaired.status_code == 200, repaired.text
    assert repaired.json() == {"hidden": 0, "renamed": 0, "backup": ""}
    assert not (_ledger_here / tool.LEDGER_NAME).exists()
    assert not (_ledger_here / "copy.db").exists()


@pytest.mark.asyncio
async def test_a_repair_refuses_when_it_cannot_back_up(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, _ledger_here
) -> None:
    await _row(db_session, "imp_keep", when=RUN_ONE)
    hidden = await _row(db_session, "imp_hide", when=RUN_TWO)
    monkeypatch.setattr(_repair_backup, "take_repair_backup", lambda _url, _tag: None)

    refused = await client.post("/api/v1/duplicate-import/repair")
    assert refused.status_code == 409, refused.text
    await db_session.refresh(hidden)
    assert hidden.duplicate_of_id is None


@pytest.mark.asyncio
async def test_a_repair_refuses_when_the_copy_itself_fails(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, _ledger_here
) -> None:
    """#1984: a database the backup cannot copy whole is refused rather than copied bare, and the
    route says so as it does for a database it cannot find: 409, nothing hidden."""
    await _row(db_session, "imp_keep", when=RUN_ONE)
    hidden = await _row(db_session, "imp_hide", when=RUN_TWO)

    def _refused(_url: str, _tag: str) -> None:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(_repair_backup, "take_repair_backup", _refused)

    refused = await client.post("/api/v1/duplicate-import/repair")
    assert refused.status_code == 409, refused.text
    await db_session.refresh(hidden)
    assert hidden.duplicate_of_id is None


@pytest.mark.asyncio
async def test_a_repair_without_room_for_its_copy_answers_507(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, _ledger_here
) -> None:
    """#2326: the copy's room check refuses before a byte is written; the route says so with 507,
    not a 500, and hides nothing."""
    await _row(db_session, "imp_keep", when=RUN_ONE)
    hidden = await _row(db_session, "imp_hide", when=RUN_TWO)

    def _no_room(_url: str, _tag: str) -> None:
        raise NoRoomForCopy("Not enough free disk space to copy the database aside first.")

    monkeypatch.setattr(_repair_backup, "take_repair_backup", _no_room)

    refused = await client.post("/api/v1/duplicate-import/repair")
    assert refused.status_code == 507, refused.text
    assert "Not enough free disk space" in refused.json()["detail"]
    await db_session.refresh(hidden)
    assert hidden.duplicate_of_id is None


@pytest.mark.asyncio
async def test_the_copy_is_taken_off_the_event_loop(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, _ledger_here
) -> None:
    """#1596: the copy reads the whole database, and taken in the handler itself it held every
    other request for as long as that took. It runs in a worker thread now: not the thread this
    test and the app share, which is the one running the event loop."""
    await _row(db_session, "imp_keep", when=RUN_ONE)
    await _row(db_session, "imp_hide", when=RUN_TWO)
    threads: list[int] = []

    def _copy(_url: str, _tag: str) -> Path:
        threads.append(threading.get_ident())
        return _ledger_here / "copy.db"

    monkeypatch.setattr(_repair_backup, "take_repair_backup", _copy)

    repaired = await client.post("/api/v1/duplicate-import/repair")

    assert repaired.status_code == 200, repaired.text
    assert repaired.json()["hidden"] == 1
    assert len(threads) == 1
    assert threads[0] != threading.get_ident(), "the copy ran on the event loop"


@pytest.mark.asyncio
async def test_the_background_measurement_stores_the_figure(
    db_session: AsyncSession, own_session, _ledger_here
) -> None:
    await _row(db_session, "imp_keep", when=RUN_ONE)
    await _row(db_session, "imp_hide", when=RUN_TWO)

    assert duplicate_import.current_count() is None
    await duplicate_import.warm_count(delay=0)
    stored = duplicate_import.current_count()
    assert stored is not None
    assert stored.hidden_rows == 1
