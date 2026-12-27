"""Migration 032 — Fix FTS5 triggers: only fire on text columns, handle NULLs.

The original triggers in 030 fired on ALL updates to transactions (including
category_id changes), and used raw NULL values in the FTS5 'delete' command
which causes 'SQL logic error' when description/counterparty columns are NULL.

Fixes:
- UPDATE trigger now uses AFTER UPDATE OF description, counterparty_name,
  counterparty_iban so category_id-only updates don't touch FTS.
- INSERT, UPDATE and DELETE triggers use COALESCE to map NULL -> '' for
  indexed columns, so the 'delete' content always matches the indexed content.
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "032"
down_revision = "031"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Drop old triggers
    op.execute(sa.text("DROP TRIGGER IF EXISTS transactions_fts_ai"))
    op.execute(sa.text("DROP TRIGGER IF EXISTS transactions_fts_ad"))
    op.execute(sa.text("DROP TRIGGER IF EXISTS transactions_fts_au"))

    # Rebuild FTS table from scratch (clean slate, with COALESCE)
    op.execute(sa.text("DELETE FROM transactions_fts"))
    op.execute(sa.text("""
        INSERT INTO transactions_fts(id, description, counterparty_name, counterparty_iban)
        SELECT id,
               COALESCE(description, ''),
               COALESCE(counterparty_name, ''),
               COALESCE(counterparty_iban, '')
        FROM transactions
    """))

    # INSERT trigger — map NULLs to ''
    op.execute(sa.text("""
        CREATE TRIGGER transactions_fts_ai
        AFTER INSERT ON transactions BEGIN
            INSERT INTO transactions_fts(id, description, counterparty_name, counterparty_iban)
            VALUES (
                new.id,
                COALESCE(new.description, ''),
                COALESCE(new.counterparty_name, ''),
                COALESCE(new.counterparty_iban, '')
            );
        END
    """))

    # DELETE trigger
    op.execute(sa.text("""
        CREATE TRIGGER transactions_fts_ad
        AFTER DELETE ON transactions BEGIN
            INSERT INTO transactions_fts(transactions_fts, id, description, counterparty_name, counterparty_iban)
            VALUES (
                'delete',
                old.id,
                COALESCE(old.description, ''),
                COALESCE(old.counterparty_name, ''),
                COALESCE(old.counterparty_iban, '')
            );
        END
    """))

    # UPDATE trigger — only fires when text columns change, uses COALESCE
    op.execute(sa.text("""
        CREATE TRIGGER transactions_fts_au
        AFTER UPDATE OF description, counterparty_name, counterparty_iban ON transactions BEGIN
            INSERT INTO transactions_fts(transactions_fts, id, description, counterparty_name, counterparty_iban)
            VALUES (
                'delete',
                old.id,
                COALESCE(old.description, ''),
                COALESCE(old.counterparty_name, ''),
                COALESCE(old.counterparty_iban, '')
            );
            INSERT INTO transactions_fts(id, description, counterparty_name, counterparty_iban)
            VALUES (
                new.id,
                COALESCE(new.description, ''),
                COALESCE(new.counterparty_name, ''),
                COALESCE(new.counterparty_iban, '')
            );
        END
    """))


def downgrade() -> None:
    op.execute(sa.text("DROP TRIGGER IF EXISTS transactions_fts_au"))
    op.execute(sa.text("DROP TRIGGER IF EXISTS transactions_fts_ad"))
    op.execute(sa.text("DROP TRIGGER IF EXISTS transactions_fts_ai"))
    op.execute(sa.text("DELETE FROM transactions_fts"))
    op.execute(sa.text("""
        INSERT INTO transactions_fts(id, description, counterparty_name, counterparty_iban)
        SELECT id, description, counterparty_name, counterparty_iban FROM transactions
    """))
    # Recreate old (buggy) triggers from 030
    op.execute(sa.text("""
        CREATE TRIGGER transactions_fts_ai
        AFTER INSERT ON transactions BEGIN
            INSERT INTO transactions_fts(id, description, counterparty_name, counterparty_iban)
            VALUES (new.id, new.description, new.counterparty_name, new.counterparty_iban);
        END
    """))
    op.execute(sa.text("""
        CREATE TRIGGER transactions_fts_ad
        AFTER DELETE ON transactions BEGIN
            INSERT INTO transactions_fts(transactions_fts, id, description, counterparty_name, counterparty_iban)
            VALUES ('delete', old.id, old.description, old.counterparty_name, old.counterparty_iban);
        END
    """))
    op.execute(sa.text("""
        CREATE TRIGGER transactions_fts_au
        AFTER UPDATE ON transactions BEGIN
            INSERT INTO transactions_fts(transactions_fts, id, description, counterparty_name, counterparty_iban)
            VALUES ('delete', old.id, old.description, old.counterparty_name, old.counterparty_iban);
            INSERT INTO transactions_fts(id, description, counterparty_name, counterparty_iban)
            VALUES (new.id, new.description, new.counterparty_name, new.counterparty_iban);
        END
    """))
