"""A computed column's twin is the integer its own trigger gives the same Float (#1878, #1847).

Migration `4f7a2c9e1b85` rounds a computed column's value off a whole minor unit once, half away
from zero (#1878). Its triggers, and `verify_money_migration` row by row, hold the rule
`ROUND(ROUND(x * 10^e, 6))`, whose inner ROUND takes a value less than half a millionth of a minor
unit under a half for the half: 12.344999996 is 1235 cents by it and 1234 by `Decimal` rounded
once. A fill by `Decimal` alone passed its own control table, then read red in the verifier on a
correct migration, and its twin moved on the next firing of a trigger over the same Float.

The expected integers are written out by hand, not computed with either rule.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from scripts import verify_money_migration
from tests.alembic_template import database_at
from tests.test_money_minor_migration import BEFORE, REVISION, alembic, seed

#: (table, column, rowid, the Float, its twin), each less than half a millionth of a minor unit
#: under a half: just under a half cent on both signs, a half-cent tie that float arithmetic put a
#: few ulps under the half (0.3 x 41.15, 3 x 1.115), a currency borrowed from the owning account
#: (KWD, three decimals), and the last snapshot of a month (rowids 2 and 4), a control figure of
#: its own.
JUST_UNDER_A_HALF: list[tuple[str, str, int, float, int]] = [
    ("net_worth_snapshots", "total_balance", 1, 0.3 * 41.15, 1235),
    ("net_worth_snapshots", "total_balance", 2, 12.344999996, 1235),
    ("net_worth_snapshots", "total_balance", 3, 31.004999999999995, 3101),
    ("net_worth_snapshots", "total_balance", 4, -12.344999996, -1235),
    ("crypto_wallets", "balance_eur", 1, 12.344999996, 1235),
    ("account_balance_snapshots", "balance", 1, 3 * 1.115, 335),
    ("account_balance_snapshots", "balance", 3, 1.2344999996, 1235),
]
EXPECTED_TWINS = [twin for *_, twin in JUST_UNDER_A_HALF]


def twins(conn: sqlite3.Connection) -> list[int | None]:
    return [
        conn.execute(f"SELECT {column}_minor FROM {table} WHERE rowid = ?", (rowid,)).fetchone()[0]  # noqa: S608 — test data
        for table, column, rowid, _value, _twin in JUST_UNDER_A_HALF
    ]


def test_a_computed_value_just_under_a_half_takes_its_triggers_integer(tmp_path: Path) -> None:
    db = tmp_path / "ledger.db"
    database_at(db, BEFORE)  # the run's template: the same upgrade, built once
    with sqlite3.connect(db) as conn:
        seed(conn)
        for table, column, rowid, value, _twin in JUST_UNDER_A_HALF:
            conn.execute(f"UPDATE {table} SET {column} = ? WHERE rowid = ?", (value, rowid))  # noqa: S608 — test data
        conn.commit()

    result = alembic(db, "upgrade", REVISION)
    assert result.returncode == 0, result.stderr or result.stdout
    with sqlite3.connect(db) as conn:
        assert twins(conn) == EXPECTED_TWINS, "the fill rounded otherwise than its triggers"

    report = verify_money_migration.verify(db, unchanged=True)
    assert report.row_mismatch == {}, "a twin is not what the triggers' rule gives its Float"
    assert report.ok

    # Every trigger that reaches these rows fires again over the same Floats: no twin may move.
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE app_settings SET value = value WHERE key = 'BASE_CURRENCY'")
        conn.execute("UPDATE accounts SET currency = currency WHERE id IN ('acc-eur', 'acc-kwd')")
        conn.commit()
        assert twins(conn) == EXPECTED_TWINS
