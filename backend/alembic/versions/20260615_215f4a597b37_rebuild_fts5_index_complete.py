"""rebuild_fts5_index_complete

Revision ID: 215f4a597b37
Revises: 03e5446f21be
Create Date: 2026-06-15 15:09:25.442096

The FTS5 index (transactions_fts) was found to contain only ~25% of all
transactions. Root cause: migration 032 rebuilt the table correctly but
subsequent bulk imports bypassed the INSERT trigger (direct bulk inserts
without going through the ORM, or imports pre-dating the FTS5 migration).

This migration does a full unconditional rebuild of the FTS5 index to
ensure 100% of transactions are searchable.
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '215f4a597b37'
down_revision: str | None = '03e5446f21be'
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    # Full rebuild: clear and repopulate from the transactions table.
    # Using FTS5 'delete-all' command is cleanest but requires content= table config.
    # Direct DELETE + re-INSERT is reliable for a content table.
    op.execute(sa.text("DELETE FROM transactions_fts"))
    op.execute(sa.text("""
        INSERT INTO transactions_fts(id, description, counterparty_name, counterparty_iban)
        SELECT id,
               COALESCE(description, ''),
               COALESCE(counterparty_name, ''),
               COALESCE(counterparty_iban, '')
        FROM transactions
    """))


def downgrade() -> None:
    # Downgrade just rebuilds again — no data is lost, only the index.
    op.execute(sa.text("DELETE FROM transactions_fts"))
    op.execute(sa.text("""
        INSERT INTO transactions_fts(id, description, counterparty_name, counterparty_iban)
        SELECT id,
               COALESCE(description, ''),
               COALESCE(counterparty_name, ''),
               COALESCE(counterparty_iban, '')
        FROM transactions
    """))
