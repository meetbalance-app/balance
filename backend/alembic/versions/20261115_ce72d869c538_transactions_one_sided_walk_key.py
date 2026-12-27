"""transactions.one_sided_walk_key — a one-sided debit is walked again only when its inputs changed

Revision ID: ce72d869c538
Revises: 6b1e4d9a2f37
Create Date: 2026-11-15

#2924, APP-14. The transfer matcher walks every debit it flagged one-sided again on every run, so its
other leg pairs when it syncs a run later; on a ledger with thousands of them each run read them all
again, and nearly all of them found nothing again.

WHAT IT ADDS. `transactions.one_sided_walk_key` (VARCHAR(32), nullable, no default, no index): the
key of the walk that last found the debit no credit, a digest of what that walk read
(`transfer_matcher._walk_key`). NULL on every row the migration finds, so the first run after it
walks every one-sided debit as before and writes the key; no row is filled here.

NO `batch_alter_table`: on `transactions` it rebuilds the table and loses its triggers
(docs/rules/backend-architecture.md §8). `op.add_column` is a plain `ALTER TABLE … ADD COLUMN` on
SQLite and on PostgreSQL alike, and rewrites no row. `downgrade()` drops the column with the
database's own DROP COLUMN; it holds no amount and nothing the matcher cannot write again.

EXPAND-ONLY. One nullable column. The previous code never names it, so a code-only rollback walks
every one-sided debit, as it did. A key holds the digest of the matcher's own code, so a key that code
wrote never lets other code skip a walk; and it only ever says when a walk may be skipped, never what
it finds.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "ce72d869c538"
down_revision: str | None = "6b1e4d9a2f37"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.add_column("transactions", sa.Column("one_sided_walk_key", sa.String(32), nullable=True))


def downgrade() -> None:
    op.drop_column("transactions", "one_sided_walk_key")  # balance:allow-contract: the downgrade of this revision's own column
