"""accounts.closed_on and accounts.counts_in — close an account, or leave it out of every figure

Revision ID: c4e81d2b7a90
Revises: 5a3c9e7b1d24
Create Date: 2026-10-06

F21 and F41 of #1078, the owner's decision of 4 October 2026, built to the designer's answer of
20 September: one list per object in the accounts panel, and on its row the account is closed or
counted in.

WHAT IT ADDS:
- `closed_on`: the last day the account was open. It counts in every figure up to and including
  that day and in none after it, and the sync no longer reads it. NULL while it is open, which is
  every account today; the reader sets it and clears it (a reopen).
- `counts_in`: false when the reader left the account out of every figure while it stays in the
  list. True for every account today, so every total reads as it did.

THE FIRST WRITE IS A ROW, as in ed9f2d47b0b5: the driver opens a transaction only before its first
INSERT/UPDATE/DELETE, so two ALTERs alone are not rolled back together. A write that changes nothing
opens it, and both columns arrive or neither does.

NO `batch_alter_table`: on `accounts` it rebuilds the table and the money twins' triggers on it and
on `account_balance_adjustments` then name a table that is gone. `op.add_column` is a plain ALTER
TABLE in SQLite, which takes a NOT NULL column with a constant default, and `downgrade()` uses
SQLite's own DROP COLUMN; neither rebuilds anything.

EXPAND-ONLY. Two columns with a value every existing row already holds; nothing that was read goes.
The code before it never names them, so a code-only rollback counts every account as it did before
this revision.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c4e81d2b7a90"
down_revision: str | None = "5a3c9e7b1d24"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    # Opens the transaction both ALTERs join (module docstring); it changes no row.
    op.execute("UPDATE alembic_version SET version_num = version_num")
    op.add_column("accounts", sa.Column("closed_on", sa.Date(), nullable=True))
    op.add_column(
        "accounts", sa.Column("counts_in", sa.Boolean(), nullable=False, server_default=sa.true())
    )


def downgrade() -> None:
    op.execute("UPDATE alembic_version SET version_num = version_num")
    op.drop_column("accounts", "counts_in")  # balance:allow-contract: the downgrade of this revision's own column
    op.drop_column("accounts", "closed_on")  # balance:allow-contract: the downgrade of this revision's own column
