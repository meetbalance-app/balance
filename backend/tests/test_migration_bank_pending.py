"""Migration `6b1e4d9a2f37` fills `transactions.bank_pending` safely on a live ledger (#2827, F1).

The real chain on a file database, as the updater runs it. The column comes out equal to
`same_booking.is_pending` of each row's payload and no other byte of a row moves; a run that fails
leaves the database as it was and the next run finishes; a run over the migration's own partial state
ends exact; the downgrade gives the schema back and a second upgrade the same column; the fill holds
no row in memory however long the ledger; and the updater's safety point works across it: the copy
taken before, the migration run, the copy restored as the updater's restore helper restores it,
and the restored database is the one from before, which migrates again to the same result.

Invented rows only.
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import sqlite3
import subprocess
import sys
from typing import Any

import pytest

from app.services import backup_cipher
from app.services.same_booking import is_pending
from tests.alembic_template import database_at

BACKEND_DIR = pathlib.Path(__file__).resolve().parents[1]
MIGRATION = BACKEND_DIR / "alembic/versions/20261114_6b1e4d9a2f37_transactions_bank_pending.py"
BEFORE = "21d88ae1872a"
THIS = "6b1e4d9a2f37"
NAMES = ("transactions_bank_pending_ins", "transactions_bank_pending_upd")

# Stored payload texts, as json.dumps writes them, and two the code never writes.
PAYLOADS: dict[str, str | None] = {
    "pending": json.dumps({"status": "PDNG", "remittance_information": ["card 1234"]}),
    "on_hold": json.dumps({"status": "HOLD"}),
    "pending_lower": json.dumps({"status": "pdng"}),
    "booked": json.dumps({"status": "BOOK", "note": "was PDNG"}),
    "refused": json.dumps({"status": "RJCT"}),
    "no_status": json.dumps({"entry_reference": "x"}),
    "pending_nan": json.dumps({"status": "PDNG", "amount": float("nan")}),
    "hold_infinity": json.dumps({"status": "HOLD", "amount": float("-inf")}),
    "a_list": json.dumps(["HOLD"]),
    "json_null": "null",
    "sql_null": None,
    "not_json": 'not json "PDNG"',
}


def _pending(text: str | None) -> bool:
    try:
        return is_pending(json.loads(text)) if text is not None else False
    except ValueError:
        return False


def _alembic(db: pathlib.Path, *args: str, ok: bool = True) -> str:
    result = subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(BACKEND_DIR),
        env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
        capture_output=True,
        text=True,
    )
    assert (result.returncode == 0) is ok, f"alembic {' '.join(args)}:\n{result.stderr or result.stdout}"
    return result.stdout + result.stderr


def _insert(conn: sqlite3.Connection, txn_id: str, payload: str | None, amount: float = -12.5) -> None:
    conn.execute(
        "INSERT INTO transactions (id, account_id, booking_date, amount, currency, raw_payload, "
        "is_manual_override, is_locked_by_user, is_internal_transfer, is_subscription, is_fixed_cost, "
        "created_at, updated_at) VALUES (?, 'acc_2827', '2026-10-01', ?, 'EUR', ?, 0, 0, 0, 0, 0, "
        "'2026-10-01 10:00:00', '2026-10-01 10:00:00')",
        (txn_id, amount, payload),
    )


@pytest.fixture(scope="module")
def before_db(tmp_path_factory: pytest.TempPathFactory) -> pathlib.Path:
    db = tmp_path_factory.mktemp("bank-pending-migration") / "before.db"
    database_at(db, BEFORE)
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO accounts (id, iban, name) VALUES ('acc_2827', 'NL00TEST0028270002', 'Current')")
        for key, payload in PAYLOADS.items():
            _insert(conn, f"t_2827_{key}", payload)
    return db


@pytest.fixture
def db(before_db: pathlib.Path, tmp_path: pathlib.Path) -> pathlib.Path:
    copy = tmp_path / "copy.db"
    shutil.copy(before_db, copy)
    return copy


def _flags(db: pathlib.Path) -> dict[str, bool]:
    with sqlite3.connect(db) as conn:
        return {txn_id: bool(flag) for txn_id, flag in conn.execute("SELECT id, bank_pending FROM transactions")}


EXPECTED = {f"t_2827_{key}": _pending(payload) for key, payload in PAYLOADS.items()}


def _rows(db: pathlib.Path) -> list[tuple[Any, ...]]:
    """Every row of every table but the migration's own bookkeeping, the new column left out."""
    with sqlite3.connect(db) as conn:
        tables = [name for (name,) in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' "
            "AND name NOT LIKE '%_fts%' AND name != 'alembic_version' ORDER BY name"
        )]
        out: list[tuple[Any, ...]] = []
        for table in tables:
            columns = [row[1] for row in conn.execute(f'PRAGMA table_info("{table}")') if row[1] != "bank_pending"]
            listed = ", ".join(f'"{column}"' for column in columns)
            out += [(table, *row) for row in conn.execute(f'SELECT {listed} FROM "{table}" ORDER BY rowid')]  # noqa: S608 — names from the schema itself
        return out


def _schema(db: pathlib.Path) -> tuple[str, list[tuple[str, str]], list[str]]:
    with sqlite3.connect(db) as conn:
        (version,) = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        objects = sorted(conn.execute("SELECT type, name FROM sqlite_master WHERE name IS NOT NULL"))
        columns = [row[1] for row in conn.execute("PRAGMA table_xinfo(transactions)")]
        return version, objects, columns


def _sound(db: pathlib.Path) -> None:
    with sqlite3.connect(db) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []


def test_the_chain_fills_the_column_from_the_payload_and_moves_nothing_else(db: pathlib.Path) -> None:
    rows = _rows(db)
    output = _alembic(db, "upgrade", THIS)
    assert "bank_pending: 5 row(s) set from their payload" in output
    assert _flags(db) == EXPECTED
    assert _rows(db) == rows
    _sound(db)
    with sqlite3.connect(db) as conn:
        names = {name for (name,) in conn.execute("SELECT name FROM sqlite_master")}
        assert set(NAMES) <= names
        # The triggers keep it from here on, a write by code that does not know the column included.
        _insert(conn, "t_2827_later", json.dumps({"status": "HOLD"}))
        conn.execute("UPDATE transactions SET raw_payload = '{\"status\": \"BOOK\"}' WHERE id = 't_2827_pending'")
    assert _flags(db) == {**EXPECTED, "t_2827_later": True, "t_2827_pending": False}


def test_a_failed_run_leaves_the_database_as_it_was_and_the_next_one_finishes(db: pathlib.Path) -> None:
    """A trigger of the test's own refuses every update of a row, so the fill fails after the ALTER."""
    with sqlite3.connect(db) as conn:
        conn.execute(
            "CREATE TRIGGER test_refuses_an_update BEFORE UPDATE ON transactions "
            "BEGIN SELECT RAISE(ABORT, 'refused by the test'); END"
        )
    before, rows = _schema(db), _rows(db)
    output = _alembic(db, "upgrade", THIS, ok=False)
    assert "refused by the test" in output
    assert _schema(db) == before
    assert "bank_pending" not in before[2]
    assert _rows(db) == rows
    with sqlite3.connect(db) as conn:
        conn.execute("DROP TRIGGER test_refuses_an_update")
    _alembic(db, "upgrade", THIS)
    assert _flags(db) == EXPECTED
    _sound(db)


def test_a_run_over_its_own_partial_state_ends_exact(db: pathlib.Path) -> None:
    """The column there already with wrong values, both triggers' names taken by other text (one
    that would undo the fill), rows older code wrote past it: the run makes what is missing or
    different and gives every row the rule."""
    mig = _load()
    with sqlite3.connect(db) as conn:
        conn.execute("ALTER TABLE transactions ADD COLUMN bank_pending BOOLEAN DEFAULT 0 NOT NULL")
        conn.execute("UPDATE transactions SET bank_pending = 1 WHERE id IN ('t_2827_booked', 't_2827_sql_null')")
        conn.execute(mig.TRIGGERS["transactions_bank_pending_upd"])
        conn.execute(
            "CREATE TRIGGER transactions_bank_pending_ins AFTER INSERT ON transactions WHEN 0 "
            "BEGIN SELECT 1; END"
        )
        # An update trigger of the same name that would undo the fill as it fires: every pending row back to 0.
        conn.execute("DROP TRIGGER transactions_bank_pending_upd")
        conn.execute(
            "CREATE TRIGGER transactions_bank_pending_upd AFTER UPDATE OF bank_pending ON transactions "
            "WHEN NEW.bank_pending = 1 BEGIN UPDATE transactions SET bank_pending = 0 WHERE id = NEW.id; END"
        )
    output = _alembic(db, "upgrade", THIS)
    assert "bank_pending: 7 row(s) set from their payload" in output
    assert _flags(db) == EXPECTED
    with sqlite3.connect(db) as conn:
        made = dict(conn.execute("SELECT name, sql FROM sqlite_master WHERE name LIKE 'transactions_bank_pending_%'"))
    assert {name: " ".join(sql.split()) for name, sql in made.items()} == {
        name: " ".join(ddl.split()) for name, ddl in mig.TRIGGERS.items()
    }


def test_the_downgrade_gives_the_schema_back_and_a_second_upgrade_the_same_column(db: pathlib.Path) -> None:
    before, rows = _schema(db), _rows(db)
    _alembic(db, "upgrade", THIS)
    _alembic(db, "downgrade", BEFORE)
    assert _schema(db) == before
    assert _rows(db) == rows
    _sound(db)
    _alembic(db, "upgrade", THIS)
    assert _flags(db) == EXPECTED


def test_the_copy_taken_before_restores_the_ledger_and_migrates_again(db: pathlib.Path, tmp_path: pathlib.Path) -> None:
    """The updater's safety point: `backup_cipher.snapshot` as the updater takes it, then the
    migration, then the restore as the updater's restore helper does it (`backup_copy decrypt`
    into a new file, moved over the database)."""
    with sqlite3.connect(db) as conn:
        assert conn.execute("PRAGMA journal_mode = WAL").fetchone() == ("wal",)  # as the app runs it
    before, rows = _schema(db), _rows(db)
    with sqlite3.connect(db) as conn:
        dump = sorted(conn.iterdump())  # VACUUM INTO writes the schema in another order
    copy = tmp_path / "balance.db.pre-update.bak"
    backup_cipher.snapshot(db, copy, secret_key=os.environ["SECRET_KEY"])
    assert backup_cipher.is_encrypted(copy)

    _alembic(db, "upgrade", THIS)
    assert _flags(db) == EXPECTED

    opened = tmp_path / "opened.db"
    result = subprocess.run(
        [sys.executable, "-m", "scripts.backup_copy", "decrypt", str(copy), str(opened)],
        cwd=str(BACKEND_DIR), env=dict(os.environ), capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr or result.stdout
    os.replace(opened, db)
    for left in (pathlib.Path(f"{db}-wal"), pathlib.Path(f"{db}-shm")):  # the helper clears them
        left.unlink(missing_ok=True)

    _sound(db)
    assert _schema(db) == before
    assert _rows(db) == rows
    with sqlite3.connect(db) as conn:
        assert sorted(conn.iterdump()) == dump
    _alembic(db, "upgrade", THIS)
    assert _flags(db) == EXPECTED
    _sound(db)


def _load() -> Any:
    import importlib.util

    spec = importlib.util.spec_from_file_location("mig_6b1e4d9a2f37", MIGRATION)
    assert spec and spec.loader, f"cannot load {MIGRATION}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# The fill in a process of its own, reporting the most memory it held (`ru_maxrss`, KiB on Linux).
_MEASURE = """
import importlib.util, resource, sys
import sqlalchemy as sa
spec = importlib.util.spec_from_file_location("mig", sys.argv[1])
mig = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mig)
engine = sa.create_engine("sqlite:///" + sys.argv[2])
with engine.begin() as conn:
    changed = mig.add_bank_pending(conn)
print(changed, resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
"""


def _ledger(before: pathlib.Path, target: pathlib.Path, rows: int) -> pathlib.Path:
    """`rows` bank-sized payloads (about 2 KB each), one in ten pending."""
    shutil.copy(before, target)
    filler = "x" * 2000
    with sqlite3.connect(target) as conn:
        for n in range(rows):
            status = "PDNG" if n % 10 == 0 else "BOOK"
            _insert(conn, f"t_long_{n:06d}", json.dumps({"status": status, "remittance_information": [filler]}))
    return target


def _fill_memory(db: pathlib.Path) -> tuple[int, int]:
    result = subprocess.run(
        [sys.executable, "-c", _MEASURE, str(MIGRATION), str(db)],
        cwd=str(BACKEND_DIR), capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    changed, kib = result.stdout.split()
    return int(changed), int(kib)


def test_the_fill_holds_no_row_in_memory_however_long_the_ledger(
    before_db: pathlib.Path, tmp_path: pathlib.Path
) -> None:
    """A ledger of 2,000 rows and one of 30,000 (about 60 MB of payload text): the long one's fill
    takes no more memory than the short one's, give or take 16 MB, a quarter of its text."""
    short = _ledger(before_db, tmp_path / "short.db", 2_000)
    long = _ledger(before_db, tmp_path / "long.db", 30_000)
    changed_short, kib_short = _fill_memory(short)
    changed_long, kib_long = _fill_memory(long)
    assert (changed_short, changed_long) == (200 + 5, 3_000 + 5)
    assert kib_long - kib_short < 16 * 1024, f"the fill grew by {kib_long - kib_short} KiB on the long ledger"
