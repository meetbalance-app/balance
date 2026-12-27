"""Migration 030 — FTS5 virtual table for transactions full-text search (AB P2).

Create Date: 2026-06-05
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "030"
down_revision = "20260605_recurring_tab_overrides"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # FTS5 virtual table (non-content: stores id to avoid rowid mapping issues)
    op.execute(sa.text("""
        CREATE VIRTUAL TABLE IF NOT EXISTS transactions_fts USING fts5(
            id UNINDEXED,
            description,
            counterparty_name,
            counterparty_iban,
            tokenize='unicode61 remove_diacritics 1'
        )
    """))

    # Backfill from existing rows
    op.execute(sa.text("""
        INSERT INTO transactions_fts(id, description, counterparty_name, counterparty_iban)
        SELECT id, description, counterparty_name, counterparty_iban FROM transactions
    """))

    # INSERT trigger
    op.execute(sa.text("""
        CREATE TRIGGER IF NOT EXISTS transactions_fts_ai
        AFTER INSERT ON transactions BEGIN
            INSERT INTO transactions_fts(id, description, counterparty_name, counterparty_iban)
            VALUES (new.id, new.description, new.counterparty_name, new.counterparty_iban);
        END
    """))

    # DELETE trigger
    op.execute(sa.text("""
        CREATE TRIGGER IF NOT EXISTS transactions_fts_ad
        AFTER DELETE ON transactions BEGIN
            INSERT INTO transactions_fts(transactions_fts, id, description, counterparty_name, counterparty_iban)
            VALUES ('delete', old.id, old.description, old.counterparty_name, old.counterparty_iban);
        END
    """))

    # UPDATE trigger
    op.execute(sa.text("""
        CREATE TRIGGER IF NOT EXISTS transactions_fts_au
        AFTER UPDATE ON transactions BEGIN
            INSERT INTO transactions_fts(transactions_fts, id, description, counterparty_name, counterparty_iban)
            VALUES ('delete', old.id, old.description, old.counterparty_name, old.counterparty_iban);
            INSERT INTO transactions_fts(id, description, counterparty_name, counterparty_iban)
            VALUES (new.id, new.description, new.counterparty_name, new.counterparty_iban);
        END
    """))


def downgrade() -> None:
    op.execute(sa.text("DROP TRIGGER IF EXISTS transactions_fts_au"))
    op.execute(sa.text("DROP TRIGGER IF EXISTS transactions_fts_ad"))
    op.execute(sa.text("DROP TRIGGER IF EXISTS transactions_fts_ai"))
    op.execute(sa.text("DROP TABLE IF EXISTS transactions_fts"))
