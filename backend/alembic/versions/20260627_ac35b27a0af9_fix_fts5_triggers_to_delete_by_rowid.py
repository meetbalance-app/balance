"""fix fts5 triggers to delete by rowid

Revision ID: ac35b27a0af9
Revises: a820038179d6
Create Date: 2026-06-27 15:20:13.628400

``transactions_fts`` is a content-stored FTS5 table (``id UNINDEXED, description,
counterparty_name, counterparty_iban``). The triggers from migration 032 (restored by
a820038179d6) deleted via the FTS5 ``'delete'`` *special command*, which is only valid for
external-content tables and needs a rowid — so any UPDATE or DELETE of a text column raised
"SQL logic error". It was dormant because text columns rarely change on re-sync, but #9
(cleaning counterparty names) and any future text edit would break the write.

Fix: key the FTS rowid to ``transactions.rowid`` and use plain ``DELETE FROM … WHERE rowid``
(the correct delete for a content table). Rebuild so existing rows get the rowid mapping.
The search read path (``SELECT id FROM transactions_fts WHERE transactions_fts MATCH …``) is
unchanged — ``id`` stays a content column.
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "ac35b27a0af9"
down_revision: str | None = "a820038179d6"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

_TRIGGERS = ("transactions_fts_ai", "transactions_fts_ad", "transactions_fts_au")


def upgrade() -> None:
    conn = op.get_bind()
    has_fts = conn.execute(
        sa.text("SELECT count(*) FROM sqlite_master WHERE type='table' AND name='transactions_fts'")
    ).scalar()
    if not has_fts:
        return

    for trg in _TRIGGERS:
        op.execute(sa.text(f"DROP TRIGGER IF EXISTS {trg}"))

    # Rebuild keyed to the transactions rowid so DELETE-by-rowid works.
    op.execute(sa.text("DELETE FROM transactions_fts"))
    op.execute(
        sa.text(
            """
            INSERT INTO transactions_fts(rowid, id, description, counterparty_name, counterparty_iban)
            SELECT rowid, id,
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
                INSERT INTO transactions_fts(rowid, id, description, counterparty_name, counterparty_iban)
                VALUES (
                    new.rowid, new.id,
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
                DELETE FROM transactions_fts WHERE rowid = old.rowid;
            END
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE TRIGGER transactions_fts_au
            AFTER UPDATE OF description, counterparty_name, counterparty_iban ON transactions BEGIN
                DELETE FROM transactions_fts WHERE rowid = old.rowid;
                INSERT INTO transactions_fts(rowid, id, description, counterparty_name, counterparty_iban)
                VALUES (
                    new.rowid, new.id,
                    COALESCE(new.description, ''),
                    COALESCE(new.counterparty_name, ''),
                    COALESCE(new.counterparty_iban, '')
                );
            END
            """
        )
    )


def downgrade() -> None:
    # Reverting would restore the broken 'delete'-command triggers; instead just drop the
    # fixed triggers (they index identically to the restored set, so there's nothing to undo).
    for trg in reversed(_TRIGGERS):
        op.execute(sa.text(f"DROP TRIGGER IF EXISTS {trg}"))
