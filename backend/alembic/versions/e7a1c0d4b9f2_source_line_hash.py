"""source_line_hash: the key a re-import cannot dodge (#794)

Revision ID: e7a1c0d4b9f2
Revises: c4a81e7d5b62
Create Date: 2026-09-05

Every duplicate defence the import had read fields the parser produces. A parser release between
two imports of one statement moved all of them at once — measured on a tester's ledger,
3 September 2026: 1,519 pairs from one PDF imported twice, one pair in 1,520 with equal names,
not a word from either defence.

The column holds sha256 over account, booking date, amount as a two-decimal string and the raw
source line (whitespace collapsed; the n-th identical line in one file carries ``#n``). The
partial unique index turns the check into a constraint: NULL for synced rows and for rows
imported before today, so those never collide.

Expand-only: a nullable column and an index. Existing rows are untouched.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = "e7a1c0d4b9f2"
down_revision = "c4a81e7d5b62"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "transactions",
        sa.Column("source_line_hash", sa.String(length=64), nullable=True),
    )
    op.create_index(
        "ux_transactions_account_source_line",
        "transactions",
        ["account_id", "source_line_hash"],
        unique=True,
        sqlite_where=sa.text("source_line_hash IS NOT NULL"),
    )


def downgrade() -> None:
    op.drop_index("ux_transactions_account_source_line", table_name="transactions")
    with op.batch_alter_table("transactions") as batch_op:
        batch_op.drop_column("source_line_hash")
