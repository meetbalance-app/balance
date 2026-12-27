"""account_hide_periods — every period an account counted in no total, kept

Revision ID: 77dbe0b419fe
Revises: 0e946cf7605d
Create Date: 2026-10-04

#1974. `accounts.hidden_on` (ed9f2d47b0b5) keeps only the first day an account was hidden: a restore
and a second hide write nothing, and a switch-off no day at all. So an account hidden, restored and
hidden again stayed inside the stored net-worth days written while it counted again, and the change
over such a day read as a loss nobody made.

WHAT IT ADDS. `account_hide_periods`: one row per period an account counted in no total, hidden by
the reader or switched off (`Account.counts_in_totals`), with the local day it left (`hidden_on`)
and the day it counted again (`restored_on`, NULL while it still counts in none). The application
opens and closes them on every flush that moves either flag (`app/models/account_hide_period.py`);
the history reads them (`net_worth_history`).

WHAT IT CARRIES OVER from `accounts.hidden_on`, the one day on file:
- an account hidden now on a day on file: a period open since that day, so it leaves the stored
  days before it, as it did;
- one restored since, from a hide on a day on file or from one made before that column (the mark
  `HIDE_DAY_NOT_ON_FILE`): a period from that day to the day of this migration. Nothing kept the
  day it came back, so the stored days up to now are read as written, as they were; from today on
  a second hide takes it off the days that held it.
Nothing else has a day. An account hidden before that column, hidden again after a restore from
such a hide, or switched off has no period and is taken off no stored day, as before; its next
restore writes a period from the mark.

THE FIRST WRITE IS A ROW, as in ed9f2d47b0b5: the driver opens a transaction only before its first
INSERT/UPDATE/DELETE, so the table and its index would not go back with a failed backfill, and the
next run would fail on a table already there. A write that changes nothing opens it
(`test_migration_account_hide_periods.py`).

EXPAND-ONLY. A new table; nothing that was read goes. The code before it never names the table and
reads `accounts.hidden_on`, which this code still writes, so a code-only rollback reads the stored
days as it did.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op
from app.core.timezone import today_local

# revision identifiers, used by Alembic.
revision: str = "77dbe0b419fe"
down_revision: str | None = "0e946cf7605d"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

#: `HIDE_DAY_NOT_ON_FILE` (`date.min`) as SQLite holds a `Date`.
_NOT_ON_FILE = "0001-01-01"


def upgrade() -> None:
    # Opens the transaction the table, its index and the backfill join (module docstring).
    op.execute("UPDATE alembic_version SET version_num = version_num")
    op.create_table(
        "account_hide_periods",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "account_id",
            sa.String(),
            sa.ForeignKey("accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("hidden_on", sa.Date(), nullable=False),
        sa.Column("restored_on", sa.Date(), nullable=True),
    )
    op.create_index(
        "ix_account_hide_periods_account_id", "account_hide_periods", ["account_id"]
    )
    op.execute(
        sa.text(
            "INSERT INTO account_hide_periods (account_id, hidden_on, restored_on)"
            " SELECT id, hidden_on, NULL FROM accounts"
            " WHERE hidden_by_user = 1 AND hidden_on > :not_on_file"
        ).bindparams(not_on_file=_NOT_ON_FILE)
    )
    op.execute(
        sa.text(
            "INSERT INTO account_hide_periods (account_id, hidden_on, restored_on)"
            " SELECT id, hidden_on, :today FROM accounts"
            " WHERE hidden_by_user = 0 AND hidden_on IS NOT NULL"
        ).bindparams(today=today_local().isoformat())
    )


def downgrade() -> None:
    op.execute("UPDATE alembic_version SET version_num = version_num")
    op.drop_index("ix_account_hide_periods_account_id", table_name="account_hide_periods")
    op.drop_table("account_hide_periods")  # balance:allow-contract: the downgrade of this revision's own table
