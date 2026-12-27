"""Read-only check of the exact-money migration (#1847): its control table, and every figure again.

WHAT IT CHECKS. Migration `4f7a2c9e1b85` put a whole-minor-unit twin (`*_minor`) beside each money
column and wrote a control table, `money_migration_checks`: every figure once from the Float columns
and once from the minor columns. This script opens the database READ-ONLY and asks:

- the control table: is every figure the same before and after;
- re-derived now: is every figure, computed afresh from the Float columns and from the minor
  columns, the same both ways;
- every row: does each minor value hold what the triggers' rule gives for its Float (SQLite's own
  arithmetic, the triggers' exact expression), and how many Floats lie off a whole minor unit;
- the triggers that keep the twins equal are all there, the base-currency setting is set, and every
  ECB quote reads back as its rate;
- with `--unchanged`: is every figure still what the migration recorded, which holds on a copy
  nothing has written to since (the rehearsal's case), and not on a running installation.

It also prints how many rows of each computed column the migration rounded, as it recorded them
(phase `rounded`, #1878). It prints counts and column names only: never an amount, an account, a
name or an IBAN.

WHEN A DIFFERENCE IS NOT A FAULT. Until the money paths move to the twins (#1849), the app keeps
writing Floats, and a figure it computes off a whole cent (a converted total) gets its twin from
the trigger, rounded once, half away from zero. A column sum can then differ by a cent between the
two worlds, and this script says which column. Right after the migration nothing is off a cent.

Run:  cd backend && uv run --no-sync python -m scripts.verify_money_migration [--db PATH] [--unchanged]
Exit: 0 every check holds, 1 a difference, 2 the database cannot be read or never ran the migration.
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any
from urllib.parse import quote

import sqlalchemy as sa

BACKEND_DIR = Path(__file__).resolve().parents[1]
REVISION = "4f7a2c9e1b85"
#: The tables of the migration's list a later migration drops (975cf049d1bf, #2216). Any other
#: money table that is missing is lost, not dropped, and fails the run (#2221).
DROPPED_LATER = frozenset({"scenario_events"})


def load_migration() -> ModuleType:
    """The migration module itself: its column list, its rule and its figures are the definition."""
    [path] = sorted((BACKEND_DIR / "alembic" / "versions").glob(f"*_{REVISION}_*.py"))
    spec = importlib.util.spec_from_file_location(f"money_migration_{REVISION}", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def read_only_engine(path: Path) -> sa.Engine:
    """SQLite opened with `mode=ro`: a write through it fails rather than lands.

    A WAL database read with plain `mode=ro` CREATES its `-wal` and `-shm` beside it when they are
    not there (measured, 30 September 2026), and a pair made by root beside the live database is
    one the service cannot open. So with no `-wal` present the file is opened `immutable`, which
    creates nothing; with one present (the service is running) the reader uses the pair that is.
    """
    real = path.resolve()
    flags = "mode=ro" if Path(f"{real}-wal").exists() else "mode=ro&immutable=1"
    return sa.create_engine(f"sqlite:///file:{quote(str(real))}?{flags}&uri=true")


@dataclass
class Report:
    stored_before: dict[Any, Any] = field(default_factory=dict)
    stored_after: dict[Any, Any] = field(default_factory=dict)
    #: The rows of each computed column the migration rounded (phase `rounded`); None when unrecorded.
    stored_rounded: dict[Any, Any] | None = None
    now_float: dict[Any, Any] = field(default_factory=dict)
    now_minor: dict[Any, Any] = field(default_factory=dict)
    stored_diff: dict[str, list[str]] = field(default_factory=dict)
    now_diff: dict[str, list[str]] = field(default_factory=dict)
    changed_diff: dict[str, list[str]] | None = None
    rows: int = 0
    #: The migration's columns checked, and those whose table a later migration dropped (#1911).
    columns: int = 0
    dropped: list[str] = field(default_factory=list)
    #: The money tables that are missing although no migration drops them: nothing else is checked.
    missing: list[str] = field(default_factory=list)
    row_mismatch: dict[str, int] = field(default_factory=dict)
    off_cent: dict[str, int] = field(default_factory=dict)
    triggers_expected: int = 0
    triggers_missing: list[str] = field(default_factory=list)
    base_set: bool = False
    quotes_exact: int = 0
    quotes_wrong: dict[str, int] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not (
            self.missing
            or self.stored_diff
            or self.now_diff
            or self.changed_diff
            or self.row_mismatch
            or self.triggers_missing
            or not self.base_set
            or self.quotes_wrong
        )


class NotMigrated(RuntimeError):
    """The database holds no control table: the migration never ran on it."""


def _stored(conn: sa.Connection, mig: ModuleType) -> tuple[dict[Any, Any], dict[Any, Any], dict[Any, Any] | None]:
    phases: dict[str, dict[Any, Any]] = {"before": {}, "after": {}}
    for phase, kind, subject, currency, count, total in conn.execute(
        sa.text(f"SELECT phase, kind, subject, currency, row_count, total_minor FROM {mig.CHECKS_TABLE}")  # noqa: S608 — the migration's constant
    ):
        phases.setdefault(phase, {})[(kind, subject, currency)] = (count, total)
    return phases["before"], phases["after"], phases.get("rounded")


def verify(path: Path, *, unchanged: bool = False) -> Report:
    mig = load_migration()
    report = Report()
    engine = read_only_engine(path)
    try:
        with engine.connect() as conn:
            tables = {row[0] for row in conn.execute(sa.text("SELECT name FROM sqlite_master WHERE type = 'table'"))}
            if mig.CHECKS_TABLE not in tables:
                raise NotMigrated(f"{path.name} has no {mig.CHECKS_TABLE}: the exact-money migration never ran on it")
            report.missing = sorted({col.table for col in mig.MONEY_COLUMNS} - tables - DROPPED_LATER)
            if report.missing:
                return report
            # A private copy of the module: its figures and triggers then leave out what is gone.
            report.dropped = [col.name for col in mig.MONEY_COLUMNS if col.table not in tables]
            vars(mig)["MONEY_COLUMNS"] = tuple(col for col in mig.MONEY_COLUMNS if col.table in tables)
            report.columns = len(mig.MONEY_COLUMNS)

            report.stored_before, report.stored_after, report.stored_rounded = _stored(conn, mig)
            report.stored_diff = mig.differences(report.stored_before, report.stored_after)
            report.now_float = mig.figures(conn, minor=False)
            report.now_minor = mig.figures(conn, minor=True)
            report.now_diff = mig.differences(report.now_float, report.now_minor)
            if unchanged:
                kept = {key: figure for key, figure in report.stored_after.items()
                        if not (key[0] == "column" and key[1] in report.dropped)}
                report.changed_diff = mig.differences(kept, report.now_minor)

            for col in mig.MONEY_COLUMNS:
                rule = mig.minor_sql(f"t.{col.column}", mig.currency_sql(col, "t"))
                total, wrong = conn.execute(
                    sa.text(f"SELECT COUNT(*), SUM(t.{col.minor} IS NOT {rule}) FROM {col.table} AS t")  # noqa: S608 — names from the migration's list
                ).one()
                report.rows += total
                if wrong:
                    report.row_mismatch[col.name] = wrong
                off = 0
                for _rowid, value, code in conn.execute(
                    sa.text(f"SELECT t.rowid, t.{col.column}, {mig.currency_sql(col, 't')} FROM {col.table} AS t "  # noqa: S608 — names from the migration's list
                            f"WHERE t.{col.column} IS NOT NULL")
                ):
                    if mig.minor_of(value, code) is None:
                        off += 1
                if off:
                    report.off_cent[col.name] = off

            present = {row[0] for row in conn.execute(sa.text("SELECT name FROM sqlite_master WHERE type = 'trigger'"))}
            expected = list(mig.trigger_ddl())
            report.triggers_expected = len(expected)
            report.triggers_missing = [name for name in expected if name not in present]
            report.base_set = conn.execute(
                sa.text("SELECT COUNT(*) FROM app_settings WHERE key = :key"), {"key": mig.BASE_CURRENCY_KEY}
            ).scalar_one() == 1

            for table in mig.RATE_TABLES:
                wrong_quotes = 0
                for rate, text in conn.execute(sa.text(f"SELECT rate, quote FROM {table} WHERE quote IS NOT NULL")):  # noqa: S608 — names from the migration's list
                    if 1.0 / float(text) == rate:
                        report.quotes_exact += 1
                    else:
                        wrong_quotes += 1
                if wrong_quotes:
                    report.quotes_wrong[table] = wrong_quotes
    finally:
        engine.dispose()
    return report


def lines(report: Report, mig: ModuleType) -> list[str]:
    """What the run prints: counts and column names, never a value or a subject."""
    out = [f"verify_money_migration: {'PASS' if report.ok else 'FAIL'}"]
    if report.missing:
        out.extend(f"  missing: {table}: no migration drops it" for table in report.missing)
        return [*out, "  nothing else was checked: the figures need every money table"]
    out.append(
        f"  control table: {len(report.stored_before)} figure(s) before, {len(report.stored_after)} after; "
        f"{sum(len(v) for v in report.stored_diff.values())} differ"
        + (f" — {mig.describe_differences(report.stored_diff)}" if report.stored_diff else "")
    )
    out.append(
        f"  re-derived now: {len(report.now_float)} figure(s) from the Float columns, "
        f"{len(report.now_minor)} from the minor columns; {sum(len(v) for v in report.now_diff.values())} differ"
        + (f" — {mig.describe_differences(report.now_diff)}" if report.now_diff else "")
    )
    # The count the migration recorded and printed (#1997); the rows line below re-derives it now.
    if report.stored_rounded is None:
        out.append("  rounded by the migration: not recorded (a control table from before #1878)")
    else:
        rounded = {subject: count for (_kind, subject, _code), (count, _total) in report.stored_rounded.items() if count}
        out.append(
            f"  rounded by the migration: {sum(rounded.values())} row(s) in the computed columns, "
            "once, half away from zero"
        )
        for name, count in sorted(rounded.items()):
            out.append(f"    rounded: {name}: {count} row(s)")
    if report.changed_diff is not None:
        out.append(
            f"  unchanged since the migration: {sum(len(v) for v in report.changed_diff.values())} figure(s) differ"
            + (f" — {mig.describe_differences(report.changed_diff)}" if report.changed_diff else "")
        )
    out.append(
        f"  rows: {report.rows} in {report.columns} money column(s); "
        f"{sum(report.row_mismatch.values())} whose minor value is not the rule's; "
        f"{sum(report.off_cent.values())} off a whole minor unit"
    )
    for name in report.dropped:
        out.append(f"    not checked: {name}: a later migration dropped its table")
    for name, count in sorted(report.row_mismatch.items()):
        out.append(f"    not the rule's: {name}: {count} row(s)")
    for name, count in sorted(report.off_cent.items()):
        out.append(f"    off a whole minor unit (the trigger rounds it once): {name}: {count} row(s)")
    out.append(f"  triggers: {report.triggers_expected - len(report.triggers_missing)} of {report.triggers_expected} present")
    for name in report.triggers_missing:
        out.append(f"    missing: {name}")
    out.append(f"  base currency setting: {'set' if report.base_set else 'MISSING'}")
    out.append(
        f"  ECB quotes: {report.quotes_exact} exact, {sum(report.quotes_wrong.values())} that do not read back as their rate"
    )
    return out


def _default_db() -> Path:
    from app.core.config import get_settings

    url = get_settings().DATABASE_URL
    if ":memory:" in url:
        raise SystemExit("verify_money_migration: the configured database is in memory; pass --db")
    return Path(url.split(":///", 1)[1])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--db", type=Path, help="the database file (default: the configured one)")
    parser.add_argument(
        "--unchanged", action="store_true", help="also require every figure to be what the migration recorded"
    )
    args = parser.parse_args(argv)
    path = args.db or _default_db()
    if not path.is_file():
        print(f"verify_money_migration: no database file at {path}")
        return 2
    try:
        report = verify(path, unchanged=args.unchanged)
    except NotMigrated as exc:
        print(f"verify_money_migration: {exc}")
        return 2
    for line in lines(report, load_migration()):
        print(line)
    return 0 if report.ok else 1


if __name__ == "__main__":
    sys.exit(main())
