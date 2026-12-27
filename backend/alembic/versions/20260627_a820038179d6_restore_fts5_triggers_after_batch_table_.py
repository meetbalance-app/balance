"""restore fts5 triggers after batch table rebuild

Revision ID: a820038179d6
Revises: b9b6b3d25690
Create Date: 2026-06-27 13:22:16.882776

Migration 037's ``op.batch_alter_table("transactions")`` recreates the table on
SQLite (CREATE -> copy -> DROP -> rename), which silently dropped the
``transactions_fts_ai/_ad/_au`` sync triggers created in 032. Nothing recreated
them, so newly-synced transactions stopped being indexed for search. This
migration recreates the three triggers (verbatim from 032) and rebuilds the FTS
index so search is complete and stays in sync going forward.

NB: any FUTURE ``batch_alter_table("transactions")`` must re-create these triggers
in the same migration (or convert the FTS table to content='transactions'), or
search will silently regress again — guarded by test_fts5_triggers.py.
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "a820038179d6"
down_revision: str | None = "b9b6b3d25690"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

_TRIGGERS = ("transactions_fts_ai", "transactions_fts_ad", "transactions_fts_au")


def upgrade() -> None:
    conn = op.get_bind()
    has_fts = conn.execute(
        sa.text("SELECT count(*) FROM sqlite_master WHERE type='table' AND name='transactions_fts'")
    ).scalar()
    if not has_fts:
        # No FTS table on this install (FTS5 unavailable when 030 ran) — nothing to repair.
        return

    for trg in _TRIGGERS:
        op.execute(sa.text(f"DROP TRIGGER IF EXISTS {trg}"))

    # Rebuild the index from scratch so any rows synced while the triggers were
    # missing are picked up.
    op.execute(sa.text("DELETE FROM transactions_fts"))
    op.execute(
        sa.text(
            """
            INSERT INTO transactions_fts(id, description, counterparty_name, counterparty_iban)
            SELECT id,
                   COALESCE(description, ''),
                   COALESCE(counterparty_name, ''),
                   COALESCE(counterparty_iban, '')
            FROM transactions
            """
        )
    )

    op.execute(
        sa.text(
            """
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
            """
        )
    )
    op.execute(
        sa.text(
            """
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
            """
        )
    )
    op.execute(
        sa.text(
            """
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
            """
        )
    )


def downgrade() -> None:
    # Reverse of "create": drop the triggers again (returns to the post-037 state).
    for trg in reversed(_TRIGGERS):
        op.execute(sa.text(f"DROP TRIGGER IF EXISTS {trg}"))
