"""The exact-money migration (#1847) on synthetic databases: what it fills, what it refuses, and
that its control table holds the same figure before and after.

Every database here is built by the test: `alembic upgrade c3a1f7e5b208` (the revision before the
migration) on a temp file (a copy of the run's template, `tests/alembic_template.py`, which that
command built once), rows written with sqlite3, then the migration run in a CHILD process with
the temp file in the child's `DATABASE_URL` only — the idiom `test_schema_matches_migrations.py`
explains: in-process, alembic reads the lru_cached settings.

The expected minor amounts are written out by hand from the decimal text of each value, not
computed with the migration's own rule.
"""

from __future__ import annotations

import ast
import importlib
import importlib.util
import math
import os
import random
import shutil
import sqlite3
import subprocess
import sys
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from types import ModuleType

import pytest

from app.core.timezone import today_local
from tests.alembic_template import database_at

BACKEND_DIR = Path(__file__).resolve().parents[1]
REVISION = "4f7a2c9e1b85"
BEFORE = "c3a1f7e5b208"


def migration_path() -> Path:
    found = sorted((BACKEND_DIR / "alembic" / "versions").glob(f"*_{REVISION}_*.py"))
    assert found, f"no migration {REVISION} in alembic/versions"
    return found[0]


def load_migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("money_minor_migration_under_test", migration_path())
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def alembic(db: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=str(BACKEND_DIR),
        env={**os.environ, "DATABASE_URL": f"sqlite+aiosqlite:///{db}"},
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture(scope="module")
def template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """`alembic upgrade BEFORE` on an empty database: the run's template (`tests/alembic_template.py`)."""
    db = database_at(tmp_path_factory.mktemp("money-minor") / "before.db", BEFORE)
    assert db.stat().st_size > 0
    return db


@pytest.fixture
def db(template: Path, tmp_path: Path) -> Path:
    target = tmp_path / "ledger.db"
    shutil.copy(template, target)
    return target


# ── Writing synthetic rows ───────────────────────────────────────────────────────────────────────

def _placeholder(declared: str, n: int) -> object:
    kind = declared.upper()
    if kind.startswith(("VARCHAR", "TEXT", "CHAR")):
        return f"p{n}"[: int(kind[8:-1])] if kind.startswith("VARCHAR(") else f"p{n}"
    if kind.startswith(("INTEGER", "BOOLEAN")):
        return 0
    if kind.startswith(("FLOAT", "REAL", "NUMERIC")):
        return 0.0
    if kind == "DATE":
        return today_local().isoformat()
    if kind == "DATETIME":
        return f"{today_local().isoformat()} 00:00:00"
    if kind == "JSON":
        return "{}"
    return f"p{n}"


def insert(conn: sqlite3.Connection, table: str, **values: object) -> int:
    """Insert one row, filling every NOT NULL column without a default that `values` leaves out."""
    row = dict(values)
    for n, (_cid, name, declared, notnull, default, pk) in enumerate(conn.execute(f'PRAGMA table_info("{table}")')):
        if name in row or not notnull or default is not None or (pk and declared.upper() == "INTEGER"):
            continue
        row[name] = _placeholder(declared, n)
    columns = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    cursor = conn.execute(f'INSERT INTO "{table}" ({columns}) VALUES ({marks})', tuple(row.values()))  # noqa: S608 — test data
    return int(cursor.lastrowid or 0)


def f(text: str) -> float:
    """The float a decimal literal is stored as."""
    return float(text)


DAY = today_local()
MONTHS = [(DAY.replace(day=1) - timedelta(days=40 * k)).strftime("%Y-%m") for k in range(3)]

#: (table, column, key of the row, the value's decimal text, the expected minor amount)
EXPECTED: list[tuple[str, str, str, str, int]] = []


def seed(conn: sqlite3.Connection, *, amount_text: str = "-12.34") -> None:
    """One synthetic ledger touching all 29 money columns, in EUR, USD, JPY and KWD."""
    def put(table: str, column: str, key: str, text: str, minor: int, **row: object) -> None:
        insert(conn, table, **{column: f(text)}, **row)
        EXPECTED.append((table, column, key, text, minor))

    EXPECTED.clear()
    accounts = [
        # id, currency, balance text, minor, kind, is_manual, source, hidden
        ("acc-eur", "EUR", "1234.56", 123456, None, 0, "provider", 0),
        ("acc-usd", "USD", "-45.10", -4510, "card", 0, "provider", 0),
        ("acc-jpy", "JPY", "150000", 150000, None, 0, "provider", 0),
        ("acc-kwd", "KWD", "12.345", 12345, None, 0, "provider", 0),
        ("acc-hidden", "EUR", "10.00", 1000, None, 0, "provider", 1),
        ("acc-card-positive", "EUR", "20.00", 2000, "card", 0, "provider", 0),
        ("acc-manual", "EUR", "5000.10", 500010, "savings", 1, "user", 0),
    ]
    for n, (acc, code, text, minor, kind, manual, source, hidden) in enumerate(accounts):
        put("accounts", "balance", acc, text, minor, id=acc, iban=f"NL00TEST{n:010d}", name=f"Account {n}",
            currency=code, manual_account_kind=kind, is_manual=manual, balance_source=source,
            hidden_by_user=hidden, is_active=1)
    conn.execute("UPDATE accounts SET savings_goal = ?, low_balance_threshold = ? WHERE id = 'acc-manual'",
                 (f("7500.5"), f("100.25")))
    # On a JPY account, in the base: 7500.5 is not a whole yen, and must not be read as one.
    conn.execute("UPDATE accounts SET low_balance_threshold = ? WHERE id = 'acc-jpy'", (f("99.99"),))
    EXPECTED.extend([
        ("accounts", "savings_goal", "acc-manual", "7500.5", 750050),
        ("accounts", "low_balance_threshold", "acc-manual", "100.25", 10025),
        ("accounts", "low_balance_threshold", "acc-jpy", "99.99", 9999),
    ])

    bookings = [
        ("tx-1", "acc-eur", "EUR", amount_text), ("tx-2", "acc-eur", "EUR", "0.1"), ("tx-3", "acc-eur", "EUR", "0.2"),
        ("tx-4", "acc-eur", "USD", "-19.99"), ("tx-5", "acc-jpy", "JPY", "-1200"), ("tx-6", "acc-kwd", "KWD", "1.005"),
        ("tx-7", "acc-usd", "USD", "-45.10"), ("tx-8", "acc-eur", "EUR", "-1234.56"),
    ]
    minors = {"-12.34": -1234, "0.1": 10, "0.2": 20, "-19.99": -1999, "-1200": -1200, "1.005": 1005,
              "-45.10": -4510, "-1234.56": -123456}
    for tx, acc, code, text in bookings:
        insert(conn, "transactions", id=tx, account_id=acc, booking_date=DAY.isoformat(), amount=f(text),
               currency=code, is_internal_transfer=0, is_manual_override=0)
        if text in minors:
            EXPECTED.append(("transactions", "amount", tx, text, minors[text]))

    # `new - old` in float: 250.1 - 100.0 is 150.10000000000002, noise within the tolerance.
    insert(conn, "account_balance_adjustments", account_id="acc-manual", old_balance=f("100.0"),
           new_balance=f("250.1"), delta=f("250.1") - f("100.0"))
    EXPECTED.extend([
        ("account_balance_adjustments", "old_balance", "1", "100.0", 10000),
        ("account_balance_adjustments", "new_balance", "1", "250.1", 25010),
        ("account_balance_adjustments", "delta", "1", "150.1", 15010),
    ])
    for k, (acc, text, minor) in enumerate([("acc-eur", "1234.56", 123456), ("acc-jpy", "150000", 150000),
                                            ("acc-kwd", "12.34", 12340)]):
        put("account_balance_snapshots", "balance", str(k + 1), text, minor, account_id=acc,
            snapshot_date=(DAY - timedelta(days=k)).isoformat())

    insert(conn, "categories", id="cat-minor", name="Minor test", monthly_budget=f("250.75"),
           target_amount=f("1000.1"), is_system=0)
    EXPECTED.extend([("categories", "monthly_budget", "cat-minor", "250.75", 25075),
                     ("categories", "target_amount", "cat-minor", "1000.1", 100010)])
    put("crypto_wallets", "balance_eur", "cw-1", "580.5", 58050, id="cw-1", label="w", blockchain="BTC",
        address="addr-minor-1", balance_native=0.01)

    # Several snapshots a month; the last one of each month is the month's figure.
    for k, month in enumerate(MONTHS):
        for d, text in (("05", "100.10"), ("20", "0.30000000000000004" if k == 0 else "2500.25")):
            insert(conn, "net_worth_snapshots", snapshot_date=f"{month}-{d}", total_balance=f(text))
    EXPECTED.extend([("net_worth_snapshots", "total_balance", "1", "100.10", 10010),
                     ("net_worth_snapshots", "total_balance", "2", "0.30000000000000004", 30)])

    put("manual_assets", "current_value", "ma-eur", "300000", 30000000, id="ma-eur", name="House", currency="EUR")
    put("manual_assets", "current_value", "ma-jpy", "5000000", 5000000, id="ma-jpy", name="Flat", currency="JPY")
    put("manual_asset_valuations", "value", "mv-1", "299000.5", 29900050, id="mv-1", asset_id="ma-eur",
        as_of=DAY.isoformat())
    put("manual_asset_valuations", "value", "mv-2", "4900000", 4900000, id="mv-2", asset_id="ma-jpy",
        as_of=DAY.isoformat())
    # A receipt on a KWD booking takes the booking's three decimals.
    put("transaction_attachments", "extracted_amount", "1", "1.005", 1005, transaction_id="tx-6",
        filename="r.pdf", storage_path="x/r.pdf")

    for k, month in enumerate(MONTHS[:2]):
        # Holds: 10.10 + 20.20 - 5.30 - 0 = 25.00. The second month does not, by a whole euro, and
        # the control table must carry that residual across unchanged, not require zero.
        closing = "25.00" if k == 0 else "26.00"
        insert(conn, "budget_envelopes", id=f"env-{k}", month_key=month, category_id="cat-minor",
               opening_balance=f("10.10"), budgeted_amount=f("20.20"), spent_amount=f("5.30"),
               rollover_in=f("0.0"), rollover_out=f("0.0"), closing_balance=f(closing), status="open")
        insert(conn, "budget_envelope_postings", id=f"post-{k}", envelope_id=f"env-{k}", posting_type="allocate",
               amount=f("20.20"), source_type="manual")
    EXPECTED.extend([
        ("budget_envelopes", "opening_balance", "env-0", "10.10", 1010),
        ("budget_envelopes", "budgeted_amount", "env-0", "20.20", 2020),
        ("budget_envelopes", "spent_amount", "env-0", "5.30", 530),
        ("budget_envelopes", "rollover_in", "env-0", "0.0", 0),
        ("budget_envelopes", "rollover_out", "env-0", "0.0", 0),
        ("budget_envelopes", "closing_balance", "env-1", "26.00", 2600),
        ("budget_envelope_postings", "amount", "post-0", "20.20", 2020),
    ])

    put("investments", "current_value", "inv-usd", "1500.55", 150055, id="inv-usd", name="Fund", currency="USD",
        cost_basis=f("1400.45"), expected_monthly_payout=f("99.99"))
    EXPECTED.extend([("investments", "cost_basis", "inv-usd", "1400.45", 140045),
                     ("investments", "expected_monthly_payout", "inv-usd", "99.99", 9999)])
    put("investments", "current_value", "inv-jpy", "250000", 250000, id="inv-jpy", name="Nikkei", currency="JPY")
    put("investment_snapshots", "value_eur", "is-1", "250000", 250000, id="is-1", investment_id="inv-jpy",
        snapshot_date=DAY.isoformat())
    put("rules", "amount_min", "shop-minor", "-100.5", -10050, pattern="shop-minor", amount_max=f("-0.01"))
    EXPECTED.append(("rules", "amount_max", "shop-minor", "-0.01", -1))
    insert(conn, "auth_users", username="minor-owner", password_hash="x")
    insert(conn, "scenarios", id="sc-1", user_id=1, name="S")
    put("scenario_events", "amount", "se-1", "45.67", 4567, id="se-1", scenario_id="sc-1",
        event_date=DAY.isoformat(), event_type="expense", currency="EUR")

    # Rates as `fx.refresh_rates` stores them: EUR per unit, the inverse of the ECB's quote.
    for code, quote in (("USD", "1.0850"), ("JPY", "163.20"), ("GBP", "0.84600"), ("CZK", "25.123")):
        insert(conn, "exchange_rates", currency=code, rate=1.0 / float(quote), source="ecb")
        insert(conn, "exchange_rate_history", currency=code, day=DAY.isoformat(), rate=1.0 / float(quote),
               source="ecb")
    insert(conn, "exchange_rates", currency="BTC", rate=58234.12, source="coingecko")
    conn.commit()


def seeded(db: Path, **kwargs: str) -> Path:
    with sqlite3.connect(db) as conn:
        seed(conn, **kwargs)
    return db


def _key_column(table: str) -> str:
    if table == "rules":
        return "pattern"
    return "rowid" if table in {"account_balance_adjustments", "account_balance_snapshots", "transaction_attachments",
                                "net_worth_snapshots"} else "id"


# ── The migration fills and proves ───────────────────────────────────────────────────────────────

def test_exact_values_fill_every_twin_and_the_control_table_matches(db: Path) -> None:
    seeded(db)
    result = alembic(db, "upgrade", REVISION)
    assert result.returncode == 0, result.stderr or result.stdout

    with sqlite3.connect(db) as conn:
        assert {table for table, *_ in EXPECTED} >= {c.split(".")[0] for c in load_migration().DERIVED_COLUMNS}
        covered = {(t, c) for t, c, *_ in EXPECTED}
        assert len(covered) == 29, f"the synthetic ledger touches {len(covered)} of the 29 money columns"
        for table, column, key, text, minor in EXPECTED:
            got = conn.execute(
                f"SELECT {column}_minor FROM {table} WHERE {_key_column(table)} = ?", (key,)  # noqa: S608 — test data
            ).fetchone()
            assert got == (minor,), f"{table}.{column} {key}: {text} -> {got}, expected {minor}"

        checks = conn.execute(
            "SELECT phase, kind, subject, currency, row_count, total_minor FROM money_migration_checks"
        ).fetchall()
        before = {row[1:4]: row[4:] for row in checks if row[0] == "before"}
        after = {row[1:4]: row[4:] for row in checks if row[0] == "after"}
        assert before == after
        kinds = {kind for kind, *_ in before}
        assert kinds == {"column", "account", "bookings", "envelope", "net_worth_month"}

        # The figures are the ones the app's own rules give, not only equal to each other.
        assert after[("column", "transactions.amount", "EUR")] == (4, -1234 + 10 + 20 - 123456)
        assert after[("column", "transactions.amount", "USD")] == (2, -1999 - 4510)
        assert after[("column", "transactions.amount", "KWD")] == (1, 1005)
        assert after[("account", "acc-eur", "EUR")] == (1, 123456)
        assert after[("account", "acc-card-positive", "EUR")] == (0, None), "a positive synced card is withheld"
        assert ("account", "acc-hidden", "EUR") not in after, "a hidden account is not in the totals"
        assert after[("envelope", "env-0", "EUR")] == (1, 0)
        assert after[("envelope", "env-1", "EUR")] == (1, -100), "a residual is carried, not zeroed"
        assert after[("net_worth_month", MONTHS[0], "EUR")] == (2, 30), "0.30000000000000004 is 30 cents"
        assert after[("bookings", "acc-eur", "USD")] == (1, -1999)

        assert conn.execute("SELECT value FROM app_settings WHERE key = 'BASE_CURRENCY'").fetchone() == ("EUR",)
        quotes = dict(conn.execute("SELECT currency, quote FROM exchange_rates").fetchall())
        assert quotes == {"USD": "1.085", "JPY": "163.2", "GBP": "0.846", "CZK": "25.123", "BTC": None}
        history = dict(conn.execute("SELECT currency, quote FROM exchange_rate_history").fetchall())
        assert history == {"USD": "1.085", "JPY": "163.2", "GBP": "0.846", "CZK": "25.123"}


def test_a_value_off_a_whole_cent_stops_the_migration_and_changes_nothing(db: Path) -> None:
    seeded(db, amount_text="-12.345")
    result = alembic(db, "upgrade", REVISION)

    assert result.returncode != 0, "a half-cent amount went through"
    output = result.stderr + result.stdout
    assert "transactions.amount: 1 row(s) not on a whole minor unit" in output
    assert "-12.345" not in output, "the refusal names the column and the count, never the value"
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchone() == (BEFORE,)
        columns = {row[1] for row in conn.execute("PRAGMA table_info(transactions)")}
        assert "amount_minor" not in columns
        assert conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE name = 'money_migration_checks' OR name LIKE 'money_minor_%'"
        ).fetchone() == (0,)
        assert conn.execute("SELECT COUNT(*) FROM app_settings WHERE key = 'BASE_CURRENCY'").fetchone() == (0,)
        # Put right by hand, the same database migrates: nothing half-done was left behind.
        conn.execute("UPDATE transactions SET amount = -12.35 WHERE id = 'tx-1'")
        conn.commit()
    again = alembic(db, "upgrade", REVISION)
    assert again.returncode == 0, again.stderr or again.stdout


def test_every_problem_is_named_in_one_run_and_a_derived_column_says_so(db: Path) -> None:
    seeded(db)
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE net_worth_snapshots SET total_balance = 1000.004")
        conn.execute("UPDATE investments SET current_value = 12.5 WHERE id = 'inv-jpy'")  # half a yen
        conn.execute("UPDATE crypto_wallets SET balance_eur = 1e300")
        conn.execute("UPDATE exchange_rates SET rate = 1.085 WHERE currency = 'USD'")  # a quote, not an inverse
        conn.commit()
    result = alembic(db, "upgrade", REVISION)

    assert result.returncode != 0
    output = result.stderr + result.stdout
    # Off a cent in a computed column is rounded since #1878, so it is no problem to name; beyond the
    # exact range still is, in a computed column too.
    assert "net_worth_snapshots.total_balance" not in output
    assert "investments.current_value: 1 row(s) not on a whole minor unit\n" in output + "\n"
    assert "crypto_wallets.balance_eur: 1 row(s) beyond the exact range (derived)" in output
    assert "exchange_rates.rate: 1 row(s) no ECB quote reads back as it" in output


def test_a_computed_column_off_a_cent_is_rounded_once_and_counted(db: Path) -> None:
    """#1878, the owner's decision of 1 October 2026: the five columns the app computes are rounded
    once, half away from zero, where they hold a value off a whole cent, and the control table counts
    the rows per column; verify reads it green. A stated amount off a cent still stops the migration
    (`test_a_value_off_a_whole_cent_stops_the_migration_and_changes_nothing`)."""
    seeded(db)
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE net_worth_snapshots SET total_balance = 1000.005 WHERE rowid = 1")
        conn.execute("UPDATE net_worth_snapshots SET total_balance = -2.675 WHERE rowid = 2")
        conn.execute("UPDATE crypto_wallets SET balance_eur = 12.344 WHERE id = 'cw-1'")
        conn.commit()
    result = alembic(db, "upgrade", REVISION)
    assert result.returncode == 0, result.stderr or result.stdout

    with sqlite3.connect(db) as conn:
        minor = dict(conn.execute("SELECT rowid, total_balance_minor FROM net_worth_snapshots WHERE rowid IN (1, 2)"))
        assert minor == {1: 100001, 2: -268}, "half away from zero, once"
        assert conn.execute("SELECT balance_eur_minor FROM crypto_wallets WHERE id = 'cw-1'").fetchone() == (1234,)
        rounded = dict(conn.execute(
            "SELECT subject, row_count FROM money_migration_checks WHERE phase = 'rounded' AND kind = 'column'"
        ))
        assert rounded == {
            "net_worth_snapshots.total_balance": 2,
            "crypto_wallets.balance_eur": 1,
            "investment_snapshots.value_eur": 0,
            "account_balance_snapshots.balance": 0,
            "account_balance_adjustments.delta": 0,
        }
        checks = conn.execute("SELECT phase, kind, subject, currency, row_count, total_minor FROM money_migration_checks")
        rows = checks.fetchall()
        before = {row[1:4]: row[4:] for row in rows if row[0] == "before"}
        after = {row[1:4]: row[4:] for row in rows if row[0] == "after"}
        assert before == after
    verify = subprocess.run(
        [sys.executable, "-m", "scripts.verify_money_migration", "--db", str(db), "--unchanged"],
        cwd=str(BACKEND_DIR), capture_output=True, text=True, check=False,
    )
    assert verify.returncode == 0, verify.stdout + verify.stderr
    assert "1000.005" not in verify.stdout and "2.675" not in verify.stdout


def test_a_control_figure_that_differs_fails_the_migration_and_takes_every_change_back(
    db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second refusal, after the ALTERs: the whole migration rolls back, columns included.

    Run in-process on a sync engine bound to the temp file (never through `env.py`, which would
    read the suite's settings), with one after-figure nudged by a cent.
    """
    from alembic.operations import Operations
    from alembic.runtime.migration import MigrationContext
    from sqlalchemy import create_engine

    seeded(db)
    mig = load_migration()
    real = mig.figures

    def nudged(bind: object, *, minor: bool) -> dict[tuple[str, str, str], tuple[int, int | None]]:
        out = real(bind, minor=minor)
        if minor:
            count, total = out[("column", "transactions.amount", "EUR")]
            out[("column", "transactions.amount", "EUR")] = (count, (total or 0) + 1)
        return out

    monkeypatch.setattr(mig, "figures", nudged)
    engine = create_engine(f"sqlite:///{db}")
    try:
        with engine.connect() as conn:
            context = MigrationContext.configure(conn)
            with (
                Operations.context(context),
                pytest.raises(mig.Refused, match=r"column: 1 \(transactions.amount\)"),
                context.begin_transaction(_per_migration=True),
            ):
                mig.upgrade()
    finally:
        engine.dispose()

    with sqlite3.connect(db) as conn:
        assert "amount_minor" not in {row[1] for row in conn.execute("PRAGMA table_info(transactions)")}
        assert conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE name = 'money_migration_checks' OR name LIKE 'money_minor_%'"
        ).fetchone() == (0,)
        assert conn.execute("SELECT COUNT(*) FROM app_settings WHERE key = 'BASE_CURRENCY'").fetchone() == (0,)


def _upgrade_in_process(db: Path, mig: ModuleType) -> Exception | None:
    """Run the migration's `upgrade()` on a sync engine bound to `db`, as the test above does; returns
    its refusal, or None when it went through."""
    from alembic.operations import Operations
    from alembic.runtime.migration import MigrationContext
    from sqlalchemy import create_engine

    engine = create_engine(f"sqlite:///{db}")
    try:
        with engine.connect() as conn:
            context = MigrationContext.configure(conn)
            try:
                with Operations.context(context), context.begin_transaction(_per_migration=True):
                    mig.upgrade()
            except mig.Refused as refused:
                return refused
    finally:
        engine.dispose()
    return None


def test_the_before_figures_are_taken_inside_the_write_transaction(db: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """#1997: the before-figures were read before the migration's first write, outside its
    transaction, so another writer could land between them and the fill. Inside it, that writer
    waits until the migration has committed: the two sides count the same rows."""
    seeded(db)
    mig = load_migration()
    real = mig.figures
    other_writer: list[str] = []

    def then_another_writer(bind: object, *, minor: bool) -> dict[tuple[str, str, str], tuple[int, int | None]]:
        out = real(bind, minor=minor)
        if not minor:
            other = sqlite3.connect(db, timeout=0)
            try:
                other.execute("UPDATE transactions SET amount = amount - 1 WHERE id = 'tx-1'")
                other.commit()
                other_writer.append("landed")
            except sqlite3.OperationalError as exc:
                other_writer.append(str(exc))
            finally:
                other.close()
        return out

    monkeypatch.setattr(mig, "figures", then_another_writer)
    refused = _upgrade_in_process(db, mig)
    assert other_writer == ["database is locked"], f"a write landed between the before-figures and the fill: {refused}"
    assert refused is None


def test_a_fault_in_the_fills_own_sql_is_caught_by_a_control_that_does_not_use_it(
    db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1997: a computed column is filled with `minor_sql`, and its before-figure was taken with the
    same SQL, so a fault in that SQL agreed with itself. A twin ten times its Float must stop the
    migration, by column, and take every change back."""
    seeded(db)
    mig = load_migration()
    rule = mig.minor_sql
    monkeypatch.setattr(mig, "minor_sql", lambda value, currency: f"({rule(value, currency)} * 10)")
    refused = _upgrade_in_process(db, mig)
    assert refused is not None, "a twin ten times its Float went through"
    for name in ("net_worth_snapshots.total_balance", "crypto_wallets.balance_eur", "account_balance_snapshots.balance"):
        assert name in str(refused), str(refused)
    with sqlite3.connect(db) as conn:
        assert "amount_minor" not in {row[1] for row in conn.execute("PRAGMA table_info(transactions)")}


def test_the_rounded_rows_are_said_per_column(db: Path) -> None:
    """#1997: the control table counted the rows of a computed column the fill rounded, and nothing
    said so. The run now names the count per column, and says when there was none."""
    seeded(db)
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE net_worth_snapshots SET total_balance = 1000.005 WHERE rowid = 1")
        conn.execute("UPDATE net_worth_snapshots SET total_balance = -2.675 WHERE rowid = 2")
        conn.execute("UPDATE crypto_wallets SET balance_eur = 12.344 WHERE id = 'cw-1'")
        conn.commit()
    result = alembic(db, "upgrade", REVISION)
    said = result.stdout + result.stderr
    assert result.returncode == 0, said
    assert "rounded 3 value(s) off a whole minor unit" in said, said
    assert "net_worth_snapshots.total_balance: 2" in said and "crypto_wallets.balance_eur: 1" in said, said
    assert "1000.005" not in said and "2.675" not in said, "a count, never a value"


def test_a_run_that_rounded_nothing_says_so(db: Path) -> None:
    seeded(db)
    result = alembic(db, "upgrade", REVISION)
    assert result.returncode == 0, result.stderr or result.stdout
    assert "rounded nothing" in result.stdout + result.stderr, result.stdout + result.stderr


def test_downgrade_takes_back_everything_and_a_second_upgrade_matches_again(db: Path) -> None:
    def schema(conn: sqlite3.Connection) -> list[tuple[str, str, str]]:
        return sorted(conn.execute(
            "SELECT type, name, COALESCE(sql, '') FROM sqlite_master WHERE name NOT LIKE 'sqlite_%'"
        ).fetchall())

    seeded(db)
    with sqlite3.connect(db) as conn:
        schema_before = schema(conn)
        amounts_before = conn.execute("SELECT id, amount FROM transactions ORDER BY id").fetchall()

    for step in (("upgrade", REVISION), ("downgrade", BEFORE)):
        result = alembic(db, *step)
        assert result.returncode == 0, result.stderr or result.stdout
    with sqlite3.connect(db) as conn:
        assert schema(conn) == schema_before, "the downgrade left something of the upgrade behind"
        assert conn.execute("SELECT id, amount FROM transactions ORDER BY id").fetchall() == amounts_before
        assert conn.execute("SELECT COUNT(*) FROM app_settings WHERE key = 'BASE_CURRENCY'").fetchone() == (0,)
        fts = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE name LIKE 'transactions_fts_%' "
                                          "AND type = 'trigger' ORDER BY name")]
        assert fts == ["transactions_fts_ad", "transactions_fts_ai", "transactions_fts_au"]

    result = alembic(db, "upgrade", REVISION)
    assert result.returncode == 0, result.stderr or result.stdout
    with sqlite3.connect(db) as conn:
        rows = conn.execute("SELECT phase, kind, subject, currency, row_count, total_minor FROM money_migration_checks")
        by_phase: dict[str, set[tuple[object, ...]]] = {"before": set(), "after": set(), "rounded": set()}
        for phase, *rest in rows:
            by_phase[phase].add(tuple(rest))
        assert by_phase["before"] == by_phase["after"] and by_phase["after"]


# ── The rule itself ──────────────────────────────────────────────────────────────────────────────

#: Published ECB reference rates, units per euro, as the XML carries them (trailing zeros included).
ECB_QUOTES = ["1.0850", "163.20", "0.84600", "25.123", "7.4604", "11.2850", "395.18", "4.2985", "17423.45",
              "1458.61", "150.90", "34.9870", "1.6320", "0.94350", "1.4823", "21.3504", "8.9412", "1"]


@pytest.mark.parametrize("quote", ECB_QUOTES)
def test_every_published_quote_is_recovered_exactly_from_its_stored_inverse(quote: str) -> None:
    recovered = load_migration().ecb_quote(1.0 / float(quote))
    assert recovered is not None and Decimal(recovered) == Decimal(quote)
    assert 1.0 / float(recovered) == 1.0 / float(quote)


def test_quote_recovery_holds_for_every_shape_of_seven_digit_quote() -> None:
    mig = load_migration()
    misses = []
    for digits in range(1, 8):
        for exponent in range(-2, 6):
            for mantissa in (10 ** (digits - 1), 10 ** digits - 1, 7 * 10 ** (digits - 1) + 3 if digits > 1 else 7):
                quote = Decimal(mantissa).scaleb(exponent - (digits - 1))
                got = mig.ecb_quote(1.0 / float(quote))
                if got is None or Decimal(got) != quote:
                    misses.append(str(quote))
    assert misses == []


def test_the_triggers_rule_matches_decimal_half_away_on_every_half_cent_tie() -> None:
    """MEASURED, and kept: a plain `ROUND(x * 100)` gets 1.005 wrong; the two-step rule does not."""
    mig = load_migration()
    conn = sqlite3.connect(":memory:")
    two_step = mig.minor_sql("?", "'EUR'")
    plain_wrong = two_step_wrong = 0
    for k in range(-100_000, 100_000, 10):
        value = float(f"{(k + 5) / 1000:.3f}")
        expected = int((Decimal(repr(value)) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
        plain = conn.execute("SELECT CAST(ROUND(? * 100) AS INTEGER)", (value,)).fetchone()[0]
        ours = conn.execute(f"SELECT {two_step}", (value, value, value)).fetchone()[0]  # noqa: S608 — the rule's own SQL
        plain_wrong += plain != expected
        two_step_wrong += ours != expected
    assert plain_wrong > 0, "the measured difference that chose the two-step rule is gone"
    assert two_step_wrong == 0


def test_the_migration_never_rebuilds_a_table() -> None:
    """`batch_alter_table` on `transactions` loses the FTS5 triggers (migration 037)."""
    tree = ast.parse(migration_path().read_text(encoding="utf-8"))
    calls = {node.func.attr for node in ast.walk(tree) if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)}
    assert "batch_alter_table" not in calls


def test_the_exponents_are_app_core_money_s() -> None:
    if importlib.util.find_spec("app.core.money") is None:
        pytest.skip("app/core/money.py (#1846) is not in this tree yet; compare once it lands")
    money = importlib.import_module("app.core.money")

    names = ("exponent", "minor_exponent", "minor_unit_exponent", "currency_exponent", "decimals",
             "EXPONENTS", "CURRENCY_EXPONENTS", "MINOR_UNITS")
    found = [getattr(money, name) for name in names if hasattr(money, name)]
    assert found, "app.core.money holds no exponent lookup under a name this test knows; add its name here"
    lookup = found[0]
    mig = load_migration()
    codes = sorted(mig.ZERO_DECIMALS | mig.THREE_DECIMALS | {"EUR", "USD", "GBP", "CHF"})
    theirs = {code: (lookup(code) if callable(lookup) else lookup.get(code, 2)) for code in codes}
    assert theirs == {code: mig.exponent(code) for code in codes}


def test_the_quote_recovery_is_app_core_money_s() -> None:
    """One recovery, not two (#1848): `fx` reads a row without a quote through
    `money.quote_from_rate`, and it gives what this migration's frozen `ecb_quote` gave — on every
    shape of a published figure, and on rates no quote reads back as, where both give none."""
    money = importlib.import_module("app.core.money")
    mig = load_migration()
    quotes = [
        Decimal(mantissa).scaleb(shift - (digits - 1))
        for digits in range(1, 8)
        for shift in range(-4, 6)
        for mantissa in (10 ** (digits - 1), 10**digits - 1, 7 * 10 ** (digits - 1) + 3 if digits > 1 else 7)
    ]
    draw = random.Random(1848)
    rates = [1.0 / float(quote) for quote in quotes]
    rates += [0.9, 1.17, 1.0 / 3.0, math.pi, 1e-300, 5e-324, 58000.5, 1.0, 2.0, 0.0, -1.085, math.inf]
    rates += [draw.uniform(1e-4, 1e4) for _ in range(500)]
    differ = []
    for rate in rates:
        theirs = mig.ecb_quote(rate)
        if money.quote_from_rate(rate) != (None if theirs is None else Decimal(theirs)):
            differ.append(rate)
    assert differ == []
