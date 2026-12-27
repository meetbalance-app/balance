"""`scripts.verify_money_migration` and `scripts.rehearse_money_migration` (#1847) on synthetic data.

The verifier must pass on a freshly migrated ledger without writing to it, and go red, by column
name and count only, on a twin written around the trigger, a tampered control table and a dropped
trigger. The rehearsal must leave the file it is given untouched, and print a verdict that holds no
row, account, name, IBAN or amount.
"""

from __future__ import annotations

import hashlib
import shutil
import sqlite3
import tempfile
from pathlib import Path

import pytest

from scripts import rehearse_money_migration, verify_money_migration
from tests.alembic_template import database_at
from tests.test_money_minor_migration import BEFORE, alembic, seed

#: v0.4.0's head: a ledger from before it goes there first, as an update must (#1911).
V040 = "5a3c9e7b1d24"

#: Strings the synthetic ledger holds that no output may repeat.
PRIVATE = ["acc-eur", "acc-usd", "NL00TEST", "Account 0", "1234.56", "123456", "5000.10", "cat-minor", "env-0"]


@pytest.fixture(scope="module")
def before_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    db = tmp_path_factory.mktemp("verify-money") / "before.db"
    database_at(db, BEFORE)  # the run's template: the same upgrade, built once
    with sqlite3.connect(db) as conn:
        seed(conn)
    return db


@pytest.fixture(scope="module")
def migrated_template(before_template: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    db = tmp_path_factory.mktemp("verify-money-head") / "head.db"
    shutil.copy(before_template, db)
    for target in (V040, "head"):
        result = alembic(db, "upgrade", target)
        assert result.returncode == 0, result.stderr or result.stdout
    return db


@pytest.fixture
def migrated(migrated_template: Path, tmp_path: Path) -> Path:
    db = tmp_path / "ledger.db"
    shutil.copy(migrated_template, db)
    return db


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run_verify(db: Path, capsys: pytest.CaptureFixture[str], *extra: str) -> tuple[int, str]:
    code = verify_money_migration.main(["--db", str(db), *extra])
    return code, capsys.readouterr().out


def test_a_freshly_migrated_ledger_passes_and_nothing_is_written(
    migrated: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = digest(migrated)
    code, out = run_verify(migrated, capsys, "--unchanged")

    assert code == 0, out
    assert out.startswith("verify_money_migration: PASS")
    assert "unchanged since the migration: 0 figure(s) differ" in out
    assert "0 whose minor value is not the rule's; 0 off a whole minor unit" in out
    # One of the migration's tables, with its row and its two triggers, went later (#1911).
    assert "rows: 168 in 28 money column(s)" in out, out
    assert "not checked: scenario_events.amount: a later migration dropped its table" in out
    assert "triggers: 67 of 67 present" in out
    assert "ECB quotes: 8 exact" in out
    assert digest(migrated) == before, "the verifier wrote to the database it only reads"
    assert sorted(p.name for p in migrated.parent.iterdir()) == ["ledger.db"], "it left -wal/-shm files behind"
    assert not [word for word in PRIVATE if word in out]


def test_a_twin_written_around_the_trigger_is_named_by_column(
    migrated: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with sqlite3.connect(migrated) as conn:
        # Only the twin changes, so no trigger fires: the shape of a write that bypassed the rule.
        conn.execute("UPDATE transactions SET amount_minor = amount_minor + 1 WHERE id = 'tx-2'")
    code, out = run_verify(migrated, capsys)

    assert code == 1
    assert "not the rule's: transactions.amount: 1 row(s)" in out
    assert "column: 1 (transactions.amount)" in out
    assert not [word for word in PRIVATE if word in out]


def test_a_tampered_control_table_is_caught_and_its_account_is_not_named(
    migrated: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with sqlite3.connect(migrated) as conn:
        conn.execute("UPDATE money_migration_checks SET total_minor = total_minor + 1 "
                     "WHERE phase = 'after' AND kind = 'account' AND subject = 'acc-eur'")
    code, out = run_verify(migrated, capsys, "--unchanged")

    assert code == 1
    assert "control table:" in out and "account: 1" in out
    assert not [word for word in PRIVATE if word in out]


def test_a_dropped_trigger_is_named(migrated: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with sqlite3.connect(migrated) as conn:
        conn.execute("DROP TRIGGER money_minor_transactions_amount_upd")
    code, out = run_verify(migrated, capsys)

    assert code == 1
    assert "missing: money_minor_transactions_amount_upd" in out


@pytest.mark.parametrize("table", ["investments", "crypto_wallets", "manual_assets"])
def test_a_money_table_no_migration_drops_fails_when_it_is_missing(
    migrated: Path, capsys: pytest.CaptureFixture[str], table: str
) -> None:
    """#2221, item 3: every missing table counted as one a later migration dropped, and passed."""
    with sqlite3.connect(migrated) as conn:
        conn.execute(f"DROP TABLE {table}")
    code, out = run_verify(migrated, capsys)

    assert code == 1, out
    assert out.startswith("verify_money_migration: FAIL")
    assert f"missing: {table}: no migration drops it" in out, out
    assert f"not checked: {table}." not in out


def test_the_rows_the_migration_rounded_are_counted_per_column(
    before_template: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """#1997: the control table counts the rows of a computed column the migration rounded (phase
    `rounded`, #1878), and the verifier left that phase out of what it prints."""
    db = tmp_path / "rounded.db"
    shutil.copy(before_template, db)
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE net_worth_snapshots SET total_balance = 1000.005 WHERE rowid = 1")
        conn.execute("UPDATE net_worth_snapshots SET total_balance = -2.675 WHERE rowid = 2")
        conn.execute("UPDATE crypto_wallets SET balance_eur = 12.344 WHERE id = 'cw-1'")
    for target in (V040, "head"):
        result = alembic(db, "upgrade", target)
        assert result.returncode == 0, result.stderr or result.stdout
    code, out = run_verify(db, capsys, "--unchanged")

    assert code == 0, out
    assert "rounded by the migration: 3 row(s) in the computed columns" in out, out
    assert "    rounded: net_worth_snapshots.total_balance: 2 row(s)" in out, out
    assert "    rounded: crypto_wallets.balance_eur: 1 row(s)" in out, out
    assert "investment_snapshots.value_eur" not in out, "a column with none is not listed"
    assert "1000.005" not in out and "2.675" not in out


def test_a_migration_that_rounded_nothing_says_so(migrated: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run_verify(migrated, capsys)
    assert code == 0, out
    assert "rounded by the migration: 0 row(s) in the computed columns" in out, out


def test_a_ledger_that_never_ran_the_migration_is_told_so(
    before_template: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "old.db"
    shutil.copy(before_template, db)
    code, out = run_verify(db, capsys)

    assert code == 2
    assert "never ran" in out


def _rehearsal_dirs() -> set[str]:
    return {p.name for p in Path(tempfile.gettempdir()).glob("balance-money-rehearsal-*")}


def test_the_rehearsal_passes_on_a_copy_and_leaves_the_original_alone(
    before_template: Path,
    tmp_path: Path,
    tmp_path_factory: pytest.TempPathFactory,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    # A temp directory of this test's own: another worker's rehearsal in the shared one is not a
    # copy this one left behind.
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path_factory.mktemp("rehearsal-tmp")))
    db = tmp_path / "production-copy.db"
    shutil.copy(before_template, db)
    original = digest(db)
    leftovers = _rehearsal_dirs()

    code = rehearse_money_migration.main([str(db)])
    out = capsys.readouterr().out

    assert code == 0, out
    assert "RESULT: PASS" in out
    assert "scan: 0 value(s) the migration would refuse" in out
    assert "derived-column values off a whole minor unit: 0" in out
    assert "verify after the upgrade: PASS" in out
    assert "downgrade and upgrade again: PASS" in out
    assert "run time:" in out and "upgrade to v0.4.0:" in out
    rows = {line.split()[0]: line.split()[1:] for line in out.splitlines() if line.startswith("  transactions.amount")
            or line.startswith("  accounts.balance")}
    assert rows == {"transactions.amount": ["8", "yes"], "accounts.balance": ["7", "yes"]}
    assert not [word for word in PRIVATE if word in out], "the rehearsal printed ledger data"
    assert digest(db) == original, "the rehearsal wrote to the file it was given"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["production-copy.db"]
    assert _rehearsal_dirs() == leftovers, "the copy of the ledger was left in the temp directory"


def test_the_rehearsal_names_a_stop_and_counts_the_derived_columns(
    before_template: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    db = tmp_path / "production-copy.db"
    shutil.copy(before_template, db)
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE net_worth_snapshots SET total_balance = total_balance + 0.004")
        conn.execute("UPDATE transactions SET amount = -12.345 WHERE id = 'tx-1'")

    code = rehearse_money_migration.main([str(db)])
    out = capsys.readouterr().out

    assert code == 1
    # A computed column off a cent is rounded since #1878: counted, not a stop; a stated amount is.
    assert "net_worth_snapshots.total_balance" not in out
    assert "transactions.amount: 1 row(s) not on a whole minor unit" in out
    assert "derived-column values off a whole minor unit: 6 (the migration rounds each once" in out
    assert "RESULT: FAIL" in out
    assert not [word for word in PRIVATE if word in out]


def test_the_rehearsal_names_the_money_table_a_copy_lacks(
    before_template: Path,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """#2242, item 1: the rehearsal printed FAIL after the upgrade and never said which table."""
    db = tmp_path / "production-copy.db"
    shutil.copy(before_template, db)
    real_verify = rehearse_money_migration.verify

    def verify_without_the_table(work: Path, **kwargs: bool) -> verify_money_migration.Report:
        # The scan stops a copy that lacks the table before the upgrade, so it goes missing after it.
        with sqlite3.connect(work) as conn:
            conn.execute("DROP TABLE IF EXISTS crypto_wallets")
        return real_verify(work, **kwargs)

    monkeypatch.setattr(rehearse_money_migration, "verify", verify_without_the_table)

    code = rehearse_money_migration.main([str(db)])
    out = capsys.readouterr().out

    assert code == 1, out
    assert "verify after the upgrade: FAIL" in out
    assert "missing: crypto_wallets: no migration drops it" in out, out
    assert not [word for word in PRIVATE if word in out]
