"""a filing the reader chose not to have remembered says so (#1354)

Revision ID: c8d2e5f1a947
Revises: b7e3d9a1c5f2
Create Date: 2026-09-24

WHY A COLUMN. Filing a selection offers "remember" or not. `record_feedback` honoured the choice
at the moment of filing, but the choice was not stored anywhere, so the two bootstrap passes that
re-learn from the ledger (`bootstrap_from_overrides`, `bootstrap_from_consistent_history`) learned
from every hand-filed row — including the ones the reader said not to remember. The owner's ruling
of 24 September 2026: store the choice; the memory learns only from rows the reader approved.

WHAT IT HOLDS. True for a row the reader filed with "don't remember"; false for everything else,
which is what every existing row gets — before this there was no record, so none is claimed.

NO TABLE REBUILD. A literal default and a plain `ALTER TABLE … ADD COLUMN` / `DROP COLUMN`, as in
`3e8b5c1a9d42`: rebuilding `transactions` would drop its full-text triggers.

EXPAND-ONLY. One column with a server default, so code that never writes it keeps working.
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c8d2e5f1a947"
down_revision: str | None = "b7e3d9a1c5f2"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.add_column(
        "transactions",
        sa.Column("memory_declined", sa.Boolean(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("transactions", "memory_declined")  # balance:allow-contract: the downgrade of this revision's own column
