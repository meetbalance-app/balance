"""Rehearse the exact-money migration (#1847) on a COPY of a database, and print only the verdict.

FOR THE OWNER'S PRODUCTION COPY, before the update carries the migration to the live ledger. It
never writes to the file it is given: it copies it (SQLite's backup API, reading the source
read-only) into a private temporary directory and works on the copy, which it deletes at the end.

On the copy it:
1. brings the schema to the revision before the migration (`alembic upgrade c3a1f7e5b208`);
2. counts what the migration would refuse, per column, and how many values in the DERIVED columns
   lie off a whole cent (`DERIVED_COLUMNS` in the migration, which rounds them once since #1878);
3. runs `alembic upgrade` to v0.4.0's head, the release that carries it, and times it (a later
   floor, #1911, refuses a database from before v0.4.0 a run straight to head);
4. runs `scripts.verify_money_migration` on the copy with `--unchanged`;
5. downgrades to the revision before and upgrades to v0.4.0's head again, and verifies again.

WHAT IT PRINTS: pass or fail, per money column its row count and whether the control table holds
the same figure before and after, the per-kind figure counts, the derived-column stop count, and
the run time. Never a row, an account, a name, an IBAN or an amount, and never alembic's own output
(which it keeps to itself); on a failure it says which step, and `--keep` leaves the copy for a
look by hand.

Run:  cd backend && uv run --no-sync python -m scripts.rehearse_money_migration /path/to/copy.db [--keep]
Exit: 0 pass, 1 fail, 2 the file cannot be read or has already run the migration.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from types import ModuleType
from urllib.parse import quote

import sqlalchemy as sa

from scripts import verify_money_migration
from scripts.verify_money_migration import (
    BACKEND_DIR,
    Report,
    load_migration,
    read_only_engine,
    verify,
)

V040_HEAD = "5a3c9e7b1d24"


def copy_database(source: Path, dest: Path) -> None:
    """A consistent copy through SQLite's backup API, the source opened read-only (see
    `verify_money_migration.read_only_engine` for why `immutable` when no `-wal` is beside it)."""
    real = source.resolve()
    flags = "mode=ro" if Path(f"{real}-wal").exists() else "mode=ro&immutable=1"
    src = sqlite3.connect(f"file:{quote(str(real))}?{flags}", uri=True)
    try:
        out = sqlite3.connect(dest)
        try:
            src.backup(out)
        finally:
            out.close()
    finally:
        src.close()


def alembic(db: Path, *args: str) -> bool:
    """Run alembic on `db` in a child process; its output stays here, unprinted."""
    result = subprocess.run(  # noqa: S603 — this interpreter, a fixed module, arguments from this file
        [sys.executable, "-m", "alembic", *args],
        cwd=str(BACKEND_DIR),
        env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
        capture_output=True,
        text=True,
        check=False,
    )
    return result.returncode == 0


def current_revision(db: Path) -> str | None:
    with sqlite3.connect(f"file:{quote(str(db))}?mode=ro", uri=True) as conn:
        try:
            row = conn.execute("SELECT version_num FROM alembic_version").fetchone()
        except sqlite3.OperationalError:
            return None
    return row[0] if row else None


def scan_copy(db: Path, mig: ModuleType) -> tuple[list[tuple[str, str, int, bool]], int]:
    """(what the migration would refuse, derived-column values off a whole minor unit). Reads only."""
    engine = read_only_engine(db)
    try:
        with engine.connect() as conn:
            refused = mig.scan(conn)
            derived_off = 0
            for col in mig.MONEY_COLUMNS:
                if col.name not in mig.DERIVED_COLUMNS:
                    continue
                for _rowid, value, code in conn.execute(
                    sa.text(f"SELECT t.rowid, t.{col.column}, {mig.currency_sql(col, 't')} FROM {col.table} AS t "  # noqa: S608 — names from the migration's list
                            f"WHERE t.{col.column} IS NOT NULL")
                ):
                    if mig.exact(value) is not None and mig.minor_of(value, code) is None:
                        derived_off += 1
    finally:
        engine.dispose()
    return refused, derived_off


def column_lines(report: Report, mig: ModuleType) -> list[str]:
    """Per money column: rows, and whether the control table's before equals its after."""
    out = [f"  {'column':<48} {'rows':>8}  before==after"]
    for col in mig.MONEY_COLUMNS:
        before = {k: v for k, v in report.stored_before.items() if k[0] == "column" and k[1] == col.name}
        after = {k: v for k, v in report.stored_after.items() if k[0] == "column" and k[1] == col.name}
        rows = sum(count for count, _total in after.values())
        out.append(f"  {col.name:<48} {rows:>8}  {'yes' if before == after else 'NO'}")
    kinds: dict[str, int] = {}
    for key in report.stored_after:
        kinds[key[0]] = kinds.get(key[0], 0) + 1
    same = not report.stored_diff
    out.append(
        "  figures per kind: "
        + ", ".join(f"{kind} {count}" for kind, count in sorted(kinds.items()))
        + f"; before==after: {'yes' if same else 'NO'}"
    )
    return out


def rehearse(source: Path, *, keep: bool = False) -> int:
    started = time.monotonic()
    mig = load_migration()
    work_dir = Path(tempfile.mkdtemp(prefix="balance-money-rehearsal-"))
    os.chmod(work_dir, 0o700)
    work = work_dir / "copy.db"
    verdict = 1
    try:
        copy_database(source, work)
        revision = current_revision(work)
        if revision == mig.revision or _has_checks(work, mig):
            print("rehearse_money_migration: this copy has already run the migration; rehearse on one from before it")
            return 2
        if not alembic(work, "upgrade", str(mig.down_revision)):
            print(f"FAIL: alembic could not bring the copy to {mig.down_revision}, the revision before the migration")
            return 1
        refused, derived_off = scan_copy(work, mig)
        print(f"scan: {sum(n for *_, n, _d in refused)} value(s) the migration would refuse")
        for name, reason, rows, derived in refused:
            print(f"  {name}: {rows} row(s) {reason}{' (derived)' if derived else ''}")
        if mig.ROUND_DERIVED_OFF_CENT:
            print(f"derived-column values off a whole minor unit: {derived_off} "
                  "(the migration rounds each once, half away from zero, and counts them, #1878)")
        else:
            print(f"derived-column values off a whole minor unit: {derived_off} (they stop the migration)")
        if refused:
            print("FAIL: the migration would stop on this data (above); nothing further was run")
            return 1

        upgrade_started = time.monotonic()
        if not alembic(work, "upgrade", V040_HEAD):
            print("FAIL: alembic upgrade to v0.4.0 failed on the copy (its output is withheld; --keep and rerun by hand)")
            return 1
        print(f"upgrade to v0.4.0: {time.monotonic() - upgrade_started:.1f} s")
        first = verify(work, unchanged=True)
        for line in column_lines(first, mig):
            print(line)
        print(f"verify after the upgrade: {'PASS' if first.ok else 'FAIL'}")
        if not first.ok:
            # Counts and names only: the missing tables and the figures that differ, which the column table hides.
            for line in verify_money_migration.lines(first, mig):
                print(line)

        again = alembic(work, "downgrade", str(mig.down_revision)) and alembic(work, "upgrade", V040_HEAD)
        second = verify(work, unchanged=True) if again else None
        print(f"downgrade and upgrade again: {'PASS' if again and second and second.ok else 'FAIL'}")
        verdict = 0 if first.ok and second is not None and second.ok else 1
        return verdict
    finally:
        print(f"run time: {time.monotonic() - started:.1f} s")
        print(f"RESULT: {'PASS' if verdict == 0 else 'FAIL'}")
        if keep:
            print(f"the copy is kept at {work} — it holds the whole ledger; delete it when done")
        else:
            shutil.rmtree(work_dir, ignore_errors=True)


def _has_checks(db: Path, mig: ModuleType) -> bool:
    with sqlite3.connect(f"file:{quote(str(db))}?mode=ro", uri=True) as conn:
        return conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table' AND name = ?", (mig.CHECKS_TABLE,)
        ).fetchone()[0] == 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("database", type=Path, help="the database file to copy; it is never written")
    parser.add_argument("--keep", action="store_true", help="keep the rehearsed copy (it holds the whole ledger)")
    args = parser.parse_args(argv)
    if not args.database.is_file():
        print(f"rehearse_money_migration: no database file at {args.database}")
        return 2
    return rehearse(args.database, keep=args.keep)


if __name__ == "__main__":
    sys.exit(main())
