"""A sync or an import stopped between two commits, and the run after it that heals the ledger (#1697).

A sync does not write in one transaction: it commits the refreshed consent, the accounts, each
account's pages as a checkpoint, the net-worth snapshot, the matched transfers and the categories,
each on its own. An import commits inside the categorisation of its rows, again in
`_finalize_import`, and once more for the activity log. A process that ends between two of those
(`apply_update.sh` restarting the service, an OOM kill, the power) leaves one half in the database.
What existed: an exception that rolls a run back, and every best-effort commit skipped
(`tests/skip_commit_chaos.py`). What did not: a run that stops after commit N without rolling back,
and the next run carrying on from what it finds.

`commits_counted` counts every `AsyncSession.commit` in the process and, asked to, raises
`ProcessGone` straight after the N-th one returns. `ProcessGone` is a `BaseException`, so no
`except Exception` handler rolls anything back or records a failure: what was committed stays, and
what was not is gone with the session, as with a kill. Each case counts its own boundaries with a run
that is not stopped first, so a commit added later is covered without anyone listing it, and prints
the count.

- The sync, against the fake bank of `tests/sync_harness.py`: two accounts, five pages, a transfer
  between them and a pending row. Stopped after every commit and followed by a plain sync, the
  ledger is that of one sync that was never stopped: the same rows and none twice, balances within
  `MONEY_EPSILON`, each transfer linked on both sides or neither, every row categorised; and the
  healing sync itself synced both accounts without an error.
- The import, a CAMT.053 statement through `/transactions/import/bank/commit`. Stopped after every
  commit: either no row of it stands, or every row carries its `import_run_id` and the run's
  `imported` equals the rows pointing at it. The same file imported again then ends in the ledger of
  one clean import.
- Once for real: a sync in a process of its own on a WAL SQLite file, killed with SIGKILL while it
  writes the second account's pages (the first account committed, a page of the second flushed and
  not). `PRAGMA integrity_check` answers `ok`, only the committed account's rows stand, and a sync
  after it meets the same requirements as above.
"""

from __future__ import annotations

import contextlib
import json
import os
import select as fd_select
import signal
import sqlite3
import subprocess
import sys
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy import event, func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.v1.endpoints.transactions import _invalidate_duplicate_cache
from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.import_run import ImportRun
from app.models.transaction import Transaction
from app.services import sync_service
from tests.conftest import _DEFAULT_CATEGORIES, _reset_database
from tests.schema_template import create_schema
from tests.sync_harness import CHECKING, assert_same_ledger, ledger, run_sync, wire_balance
from tests.test_import_no_duplicates import _camt

pytestmark = pytest.mark.asyncio

BACKEND = Path(__file__).resolve().parents[1]


class ProcessGone(BaseException):
    """The process ended straight after a commit: no handler ran and no rollback was sent."""


def _is_gone(exc: BaseException) -> bool:
    """The stop, as raised or as a task group wrapped it on its way out of the ASGI stack."""
    if isinstance(exc, ProcessGone):
        return True
    return isinstance(exc, BaseExceptionGroup) and any(_is_gone(inner) for inner in exc.exceptions)


@contextlib.contextmanager
def commits_counted(stop_after: int | None = None) -> Iterator[list[int]]:
    """Count every commit in the process; with `stop_after`, end the work right after that one."""
    counted = [0]
    real_commit = AsyncSession.commit

    async def commit(self: AsyncSession) -> None:
        await real_commit(self)
        counted[0] += 1
        if counted[0] == stop_after:
            raise ProcessGone(f"stopped after commit {stop_after}")

    with patch.object(AsyncSession, "commit", commit):
        yield counted


def _restart(db: AsyncSession) -> None:
    """What a new process starts from: nothing the stopped one held in memory."""
    db.expunge_all()
    _invalidate_duplicate_cache()


# ── the bank ─────────────────────────────────────────────────────────────────────────────────────

SAVINGS = {
    "uid": "acc-savings",
    "id": "acc-savings",
    "name": "Spaarrekening",
    "currency": "EUR",
    "cash_account_type": "SVGS",
    "account_id": {"iban": "NL01BANK0000000003"},
}
ACCOUNTS = [CHECKING, SAVINGS]
BALANCES = {CHECKING["uid"]: wire_balance("1234.56"), SAVINGS["uid"]: wire_balance("5210.77")}


def _day(days_ago: int) -> str:
    return (today_local() - timedelta(days=days_ago)).isoformat()


def _txn(ref: str, amount: str, days_ago: int, name: str, iban: str | None = None, *,
         credit: bool = False, status: str = "BOOK") -> dict:
    party, party_account = ("debtor", "debtor_account") if credit else ("creditor", "creditor_account")
    row: dict = {
        "entry_reference": ref,
        "status": status,
        "booking_date": _day(days_ago),
        "value_date": _day(days_ago),
        "transaction_amount": {"amount": amount, "currency": "EUR"},
        "credit_debit_indicator": "CRDT" if credit else "DBIT",
        party: {"name": name},
        "remittance_information": [name],
    }
    if iban:
        row[party_account] = {"iban": iban}
    return row


PAGES = {
    CHECKING["uid"]: [
        [_txn("a-groceries", "12.34", 3, "Albert Heijn", "NL44RABO0123456789"),
         _txn("a-hotel-hold", "86.20", 1, "Hotel Krasnapolsky", status="PDNG")],
        [_txn("a-transfer", "257.13", 6, "Spaarrekening", SAVINGS["account_id"]["iban"]),
         _txn("a-rent", "975.40", 8, "Woonstichting", "NL55ABNA0987654321")],
        [_txn("a-salary", "3141.59", 10, "Werkgever BV", "NL66INGB0555555555", credit=True)],
    ],
    SAVINGS["uid"]: [
        [_txn("b-transfer", "257.13", 6, "Betaalrekening", CHECKING["account_id"]["iban"], credit=True)],
        [_txn("b-interest", "1.07", 9, "Rente", credit=True)],
    ],
}


async def _sync(db: AsyncSession) -> None:
    await run_sync(db, ACCOUNTS, BALANCES, pages=PAGES)


async def assert_healed(db: AsyncSession, reference: dict, when: str) -> None:
    """The ledger of one sync that was never stopped, and the invariants spelled out."""
    now = await ledger(db)
    assert_same_ledger(now, reference, when)
    rows = now["rows"]
    for row_id, row in rows.items():
        assert row.category_id is not None, f"{when}: {row_id} is not categorised"
        if row.matched_transfer_id is not None:
            partner = rows.get(row.matched_transfer_id)
            assert partner is not None and partner.matched_transfer_id == row_id, (
                f"{when}: {row_id} is linked to {row.matched_transfer_id}, which is not linked back"
            )
    assert sum(row.matched_transfer_id is not None for row in rows.values()) == 2, (
        f"{when}: the transfer is not linked on both sides"
    )


def _healing_run_synced_everything(when: str) -> None:
    status = sync_service.get_sync_status()
    assert status.accounts_synced == len(ACCOUNTS) and not status.account_errors, (
        f"{when}: the healing sync did not sync every account: {status.account_errors}"
    )


# ── the sync ─────────────────────────────────────────────────────────────────────────────────────


async def test_a_sync_stopped_after_any_commit_is_healed_by_the_next(
    db_session: AsyncSession, record_property: pytest.RecordProperty
) -> None:
    with commits_counted() as counted:
        await _sync(db_session)
    reference = await ledger(db_session)
    await assert_healed(db_session, reference, "one sync without a stop")
    boundaries = counted[0]
    record_property("commit_boundaries", boundaries)
    print(f"sync: {boundaries} commit boundaries, stopped after each and healed")
    assert boundaries >= 5, "fewer commits than the sync is known to make: is the counter reached?"

    for n in range(1, boundaries + 1):
        await _reset_database(db_session)
        with commits_counted(stop_after=n), pytest.raises(ProcessGone):
            await _sync(db_session)
        _restart(db_session)
        await _sync(db_session)
        _healing_run_synced_everything(f"after a stop at commit {n} of {boundaries}")
        await assert_healed(db_session, reference, f"after a stop at commit {n} of {boundaries}")


# ── the import ───────────────────────────────────────────────────────────────────────────────────

IMPORT_ACCOUNT, IMPORT_IBAN = "acc-imported", "NL77BANK0000000077"


def _statement() -> bytes:
    return _camt(IMPORT_IBAN, [
        (_day(12), "-12.34", "Coffee Shop", "NL22RABO0111111111"),
        (_day(9), "-2.50", "Bakker Jansen", None),
        (_day(9), "-2.50", "Bakker Jansen", None),
        (_day(4), "1000.00", "Employer BV", "NL33INGB0222222222"),
    ])


async def _import(client: AsyncClient, *, stop_after: int | None = None) -> list[int]:
    """The dialog with every row ticked; the commit request stopped after commit `stop_after`."""
    payload = _statement()
    preview = await client.post(
        "/api/v1/transactions/import/bank/preflight",
        data={"target_account_id": IMPORT_ACCOUNT},
        files={"file": ("statement.xml", payload, "application/xml")},
    )
    assert preview.status_code == 200, preview.text
    tokens = [row["import_token"] for row in preview.json()["rows"]]
    with commits_counted(stop_after) as counted:
        try:
            response = await client.post(
                "/api/v1/transactions/import/bank/commit",
                data={"target_account_id": IMPORT_ACCOUNT, "selected_tokens_json": json.dumps(tokens)},
                files={"file": ("statement.xml", payload, "application/xml")},
            )
        except BaseException as exc:
            if stop_after is None or not _is_gone(exc):
                raise
        else:
            assert stop_after is None, f"the commit request ended before commit {stop_after}"
            assert response.status_code == 200, response.text
    return counted


async def _runs(db: AsyncSession) -> tuple[int, list[tuple[int, int]]]:
    """The import's rows, and per run (`imported`, the rows pointing at it)."""
    rows = list((await db.execute(
        select(Transaction.id, Transaction.import_run_id).where(Transaction.account_id == IMPORT_ACCOUNT)
    )).all())
    missing = [row.id for row in rows if row.import_run_id is None]
    assert not missing, f"rows of the import without their run: {missing}"
    pointing = (
        select(func.count()).select_from(Transaction).where(Transaction.import_run_id == ImportRun.id)
        .scalar_subquery()
    )
    runs = [(imported, count) for imported, count in (
        await db.execute(select(ImportRun.imported, pointing).where(ImportRun.account_id == IMPORT_ACCOUNT))
    ).all()]
    return len(rows), runs


async def _fresh_import_account(db: AsyncSession) -> None:
    await _reset_database(db)
    db.add(Account(id=IMPORT_ACCOUNT, iban=IMPORT_IBAN, name="Imported", balance=0.0, currency="EUR",
                   is_active=True, is_manual=True, manual_account_kind="checking"))
    await db.commit()


async def test_an_import_stopped_after_any_commit_leaves_all_or_nothing_and_imports_again_cleanly(
    db_session: AsyncSession, client: AsyncClient, record_property: pytest.RecordProperty
) -> None:
    await _fresh_import_account(db_session)
    counted = await _import(client)
    reference = await ledger(db_session)
    reference_runs = await _runs(db_session)
    assert reference_runs == (4, [(4, 4)]), reference_runs
    boundaries = counted[0]
    record_property("commit_boundaries", boundaries)
    print(f"import: {boundaries} commit boundaries, stopped after each and imported again")
    assert boundaries >= 2, "fewer commits than the import is known to make: is the counter reached?"

    for n in range(1, boundaries + 1):
        when = f"an import stopped at commit {n} of {boundaries}"
        await _fresh_import_account(db_session)
        await _import(client, stop_after=n)
        _restart(db_session)
        rows, runs = await _runs(db_session)
        assert rows == 0 or runs == [(rows, rows)], f"{when}: {rows} row(s), runs {runs}"

        await _import(client)
        assert_same_ledger(await ledger(db_session), reference, f"{when}, then imported again")
        assert await _runs(db_session) == reference_runs, f"{when}, then imported again"


# ── once for real ────────────────────────────────────────────────────────────────────────────────

#: The sync in a process of its own, on the file `DATABASE_URL` names. It stalls after the first
#: page of the account named `stall_on` is flushed and not committed, and says so on stdout.
CHILD = r"""
import asyncio, json, os, sys

backend, bank_file = sys.argv[1], sys.argv[2]
import app
assert os.path.realpath(app.__file__).startswith(os.path.realpath(backend) + os.sep), app.__file__
from app.core.database import AsyncSessionLocal
from app.services import sync_service
from tests.sync_harness import run_sync

bank = json.loads(open(bank_file).read())
real_upsert = sync_service._upsert_transactions


async def upsert_then_stall(session, account_id, raw, **kwargs):
    written = await real_upsert(session, account_id, raw, **kwargs)
    if account_id == bank["stall_on"]:
        await session.flush()
        print("stalled", flush=True)
        await asyncio.sleep(3600)
    return written


sync_service._upsert_transactions = upsert_then_stall


async def main():
    async with AsyncSessionLocal() as session:
        await run_sync(session, bank["accounts"], bank["balances"], pages=bank["pages"])


asyncio.run(main())
"""


async def _file_database(path: Path) -> None:
    """The schema and the categories every test starts from, in a WAL file."""
    engine = create_async_engine(f"sqlite+aiosqlite:///{path}")
    async with engine.begin() as conn:
        await conn.exec_driver_sql("PRAGMA journal_mode=WAL")
        await conn.run_sync(create_schema)
        await conn.execute(insert(Category), [
            {**row, "kind": "income" if "cat_income" in (row["id"], row.get("parent_id")) else "expense"}
            for row in _DEFAULT_CATEGORIES
        ])
    await engine.dispose()


async def test_a_sync_killed_mid_pages_leaves_a_sound_file_and_heals(
    db_session: AsyncSession, tmp_path: Path
) -> None:
    await _sync(db_session)
    reference = await ledger(db_session)

    database = tmp_path / "balance.db"
    await _file_database(database)
    bank = tmp_path / "bank.json"
    bank.write_text(json.dumps({"accounts": ACCOUNTS, "balances": BALANCES, "pages": PAGES,
                                "stall_on": SAVINGS["uid"]}))
    child_log = tmp_path / "child.log"
    # A reader stays connected, as the app's other requests do: without one, the last connection to
    # close checkpoints the log away, and the kill has no log to leave behind.
    with contextlib.closing(sqlite3.connect(database)) as reader:
        reader.execute("SELECT count(*) FROM categories").fetchone()
        with child_log.open("w") as stderr:
            child = subprocess.Popen(
                [sys.executable, "-c", CHILD, str(BACKEND), str(bank)],
                cwd=BACKEND, stdout=subprocess.PIPE, stderr=stderr, text=True,
                env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{database}"},
            )
        try:
            ready, _, _ = fd_select.select([child.stdout], [], [], 120)
            said = child.stdout.readline().strip() if ready and child.stdout else ""
            assert said == "stalled", f"the child never reached the pages:\n{child_log.read_text()[-4000:]}"
            os.kill(child.pid, signal.SIGKILL)
            assert child.wait(timeout=30) == -signal.SIGKILL
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=30)
            if child.stdout:
                child.stdout.close()

        wal = database.with_name(database.name + "-wal")
        assert wal.exists() and wal.stat().st_size > 0, "the kill left no write-ahead log to recover from"
        with contextlib.closing(sqlite3.connect(database)) as connection:
            assert connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            stood = {account for (account,) in connection.execute("SELECT DISTINCT account_id FROM transactions")}
    assert stood == {CHECKING["uid"]}, f"the kill should leave the first account committed, the second not: {stood}"

    engine = create_async_engine(f"sqlite+aiosqlite:///{database}")
    event.listen(engine.sync_engine, "connect", lambda conn, _record: conn.execute("PRAGMA foreign_keys = ON"))
    try:
        async with async_sessionmaker(engine, expire_on_commit=False, autoflush=False)() as session:
            await _sync(session)
            _healing_run_synced_everything("the sync after the kill")
            await assert_healed(session, reference, "the sync after the kill")
    finally:
        await engine.dispose()
