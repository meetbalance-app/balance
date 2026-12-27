"""accounts.hidden_on and transactions.moved_manual_minor_units — two days in the past made right

Revision ID: ed9f2d47b0b5
Revises: 4f7a2c9e1b85
Create Date: 2026-10-01

#1743, points 2 and 4: two cases where a day in the past gave another figure than it should, each
for want of one fact nothing stored.

WHAT IT ADDS.
- `accounts.hidden_on` (DATE, nullable): the first local day the reader hid the account, written
  by the hide and kept by a restore and a second hide. A stored net-worth snapshot written before
  that day held the account, while every figure since leaves it out; the history now takes the
  account's balance on such a day back off it (`net_worth_history`). Point 2.
- `transactions.moved_manual_minor_units` (INTEGER, nullable): the row's amount as the one-sided
  transfer pass moved a hand-kept account by it, in whole minor units of that account's currency.
  A move in another currency was converted again when it was taken back, at the rate on file for
  the row's day by then; one read on its own booking day had been made at the day before's, and the
  difference stayed in the pot. Taking a move back, putting it back and handing it to a booking now
  read this figure (`transfer_matcher._moved_by`). Point 4. Not named `*_minor`: that suffix marks
  the 29 twins #1847's triggers write, and this column is no twin of a Float.

NO BACKFILL: every existing row reads NULL, and NULL is today's behaviour. Neither fact can be
recovered. No row says on which day an account was hidden (`updated_at` moves on every sync), so an
account hidden before this revision stays inside the stored days, as it does now. No row says at
which rate a pot was moved, and converting again now is exactly what the code still does for a move
with no figure kept, so writing that conversion down would only freeze a guess.

THE FIRST WRITE IS A ROW, as in 4f7a2c9e1b85 (measured there on 30 September 2026): the driver opens
a transaction only before its first INSERT/UPDATE/DELETE, so two ALTERs alone are not rolled back
together, and a failed second one left the first behind for the next run to fail on. A write that
changes nothing opens it, and both columns arrive or neither does
(`test_migration_hidden_on_and_kept_pot_moves.py`).

NO `batch_alter_table`: on `transactions` it rebuilds the table and loses the FTS5 triggers, and on
both tables the money twins' triggers; `op.add_column` is a plain ALTER TABLE in SQLite and rebuilds
nothing. `downgrade()` uses SQLite's own DROP COLUMN, which touches no trigger either.

EXPAND-ONLY. Two nullable columns, no data moved. The previous code never names them, so a
code-only rollback ignores them: it reads no hide day and converts every move again, as it did.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "ed9f2d47b0b5"
down_revision: str | None = "4f7a2c9e1b85"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    # Opens the transaction both ALTERs join (module docstring); it changes no row.
    op.execute("UPDATE alembic_version SET version_num = version_num")
    op.add_column("accounts", sa.Column("hidden_on", sa.Date(), nullable=True))
    op.add_column("transactions", sa.Column("moved_manual_minor_units", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.execute("UPDATE alembic_version SET version_num = version_num")
    op.drop_column("transactions", "moved_manual_minor_units")  # balance:allow-contract: the downgrade of this revision's own column
    op.drop_column("accounts", "hidden_on")  # balance:allow-contract: the downgrade of this revision's own column
