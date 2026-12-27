"""the bank's pending status as a column of its own, kept by trigger (#2827, F1)

Revision ID: 6b1e4d9a2f37
Revises: 21d88ae1872a
Create Date: 2026-11-14

THE BALANCE WALK READ EVERY PAYLOAD. A row the bank has not booked moved no balance (#1743), and
`duplicate_pairs.moved_its_balance` found one by searching every row's stored payload text for a
pending status and reading the JSON where it matched, on every row of every balance walk. Measured on
an invented five-year ledger with bank-sized payloads: 11 of the first screen's 382 statements carried
it and took 1,474 of the 3,067 ms its reads took. The walk now reads `transactions.bank_pending`,
an integer in the row, and no payload.

WHAT IT ADDS, nothing else changed:
  - `transactions.bank_pending`, BOOLEAN NOT NULL DEFAULT 0: a plain `ALTER TABLE … ADD COLUMN`, which
    SQLite makes without rewriting a row (a batch is refused on this table, docs/rules/backend-architecture.md §8);
  - the fill: every row whose column differs from the rule gets the rule, in one UPDATE;
  - two triggers that keep it on every later write, an insert and an update of the payload or of the
    column itself (the ORM, a Core update, raw SQL, and the older code a rollback runs, which writes
    rows without naming the column).

THE RULE is `same_booking.is_pending` in SQL: the payload's `status`, in any case, is `PDNG` or `HOLD`;
no JSON, or JSON that is no object, is not pending. The walk's old filter said the same on every
payload the code writes (`tests/test_the_balance_walk_reads_no_payload.py` holds the column to
`is_pending` over every shape a payload takes). The text below is copied into
`app/models/transaction.py` for a database built by `create_all` (a migration imports no app code);
`tests/test_schema_matches_migrations.py` holds the two equal.

SAFE ON A LIVE LEDGER:
  - One transaction. Its first write is a row, as the money migration's is: the driver opens a
    transaction only before its first INSERT/UPDATE/DELETE, and an ALTER before it commits on its own.
    So a run that stops anywhere leaves the database as it was.
  - Idempotent and resumable all the same: the column is added only where it is missing, the triggers
    are dropped and made again, and the fill compares every row with the rule, so a run
    over any part of this migration's own state, or over rows older code wrote past it, ends exact.
  - Bounded memory: the fill is one SQL statement; no row comes into Python, and SQLite works through
    its page cache. It writes only the rows it changes, which are the pending ones; their pages sit in
    the write-ahead log until the commit, so on a ledger of nothing but pending rows the log grows to
    about the table's size (measured: 618 MB on an invented 661 MB ledger, 4.7 s).
  - SQLite only, as the money twins are: on another database the column is made without its triggers.
  - THE SAFETY POINT is the updater's: `scripts/apply_update.sh` writes the database copy before the
    pull and the migration, and `scripts/restore_pre_update_snapshot.sh` puts it back (pinned for this
    migration by `tests/test_migration_bank_pending.py`).

Expand-only: older code reads none of it, and its writes are followed by the triggers. The downgrade
takes the triggers and the column away again; the column holds nothing the payload does
not, so it loses nothing.
"""

import sqlalchemy as sa

from alembic import op

revision = "6b1e4d9a2f37"
down_revision = "21d88ae1872a"
branch_labels = None
depends_on = None

def rule(payload: str) -> str:
    """`same_booking.is_pending` of the payload column spelled `payload`, as 0 or 1. Python's
    `json.dumps` writes a number it cannot hold as `NaN` or `Infinity`, which strict JSON has not:
    the text is read with those words as 0, so such a payload still parses on every SQLite, and
    `json_valid` keeps text that is no JSON from making a write fail."""
    read = f"replace(replace({payload}, 'NaN', '0'), 'Infinity', '0')"
    return (
        f"CASE WHEN json_valid({read}) "
        f"THEN upper(coalesce(json_extract({read}, '$.status'), '')) IN ('HOLD', 'PDNG') ELSE 0 END"
    )


_PENDING = rule("NEW.raw_payload")
TRIGGERS = {
    "transactions_bank_pending_ins": (
        "CREATE TRIGGER transactions_bank_pending_ins AFTER INSERT ON transactions "  # noqa: S608 — module constants only
        f"WHEN NEW.bank_pending IS NOT ({_PENDING}) "
        f"BEGIN UPDATE transactions SET bank_pending = ({_PENDING}) WHERE id = NEW.id; END"
    ),
    "transactions_bank_pending_upd": (
        "CREATE TRIGGER transactions_bank_pending_upd "  # noqa: S608 — module constants only
        "AFTER UPDATE OF raw_payload, bank_pending ON transactions "
        f"WHEN NEW.bank_pending IS NOT ({_PENDING}) "
        f"BEGIN UPDATE transactions SET bank_pending = ({_PENDING}) WHERE id = NEW.id; END"
    ),
}
FILL = (
    f"UPDATE transactions SET bank_pending = ({rule('raw_payload')}) "  # noqa: S608 — module constants only
    f"WHERE bank_pending IS NOT ({rule('raw_payload')})"
)


def _has_column(conn: sa.Connection) -> bool:
    return any(row[1] == "bank_pending" for row in conn.execute(sa.text("PRAGMA table_xinfo(transactions)")))


def _open_the_transaction(conn: sa.Connection) -> None:
    """THE FIRST WRITE IS A ROW (module docstring): a write that changes nothing, so the ALTER joins it."""
    conn.execute(sa.text("UPDATE alembic_version SET version_num = version_num"))


def fill(conn: sa.Connection) -> int:
    """Give every row the rule's value where its column differs; how many rows that changed."""
    return conn.execute(sa.text(FILL)).rowcount


def add_bank_pending(conn: sa.Connection) -> int:
    """The column where missing, its fill, and its triggers made again; how many rows the fill changed.

    A trigger of either name is dropped before the fill, so one with other text can neither undo the
    fill as it fires nor stay behind; the two are made after it, inside the same transaction."""
    _open_the_transaction(conn)
    if not _has_column(conn):
        conn.execute(sa.text("ALTER TABLE transactions ADD COLUMN bank_pending BOOLEAN DEFAULT 0 NOT NULL"))
    for name in TRIGGERS:
        conn.execute(sa.text(f"DROP TRIGGER IF EXISTS {name}"))
    changed = fill(conn)
    for ddl in TRIGGERS.values():
        conn.execute(sa.text(ddl))
    return changed


def upgrade() -> None:
    changed = add_bank_pending(op.get_bind())
    print(f"[6b1e4d9a2f37] bank_pending: {changed} row(s) set from their payload")  # a count, never a row


def downgrade() -> None:
    conn = op.get_bind()
    _open_the_transaction(conn)
    for name in TRIGGERS:
        conn.execute(sa.text(f"DROP TRIGGER IF EXISTS {name}"))
    if _has_column(conn):
        conn.execute(sa.text("ALTER TABLE transactions DROP COLUMN bank_pending"))
