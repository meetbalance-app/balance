"""a transfer row knows which hand-kept account it moved

Revision ID: d4e6f8a0b2c4
Revises: c3d5e7f9a1b2
Create Date: 2026-09-15

`transactions.moved_manual_account_id` (#1196). The one-sided transfer pass adjusts a manual
account's balance by a transfer booked on a linked account and marks the row internal — and
nothing recorded WHICH manual account it moved. The card says "moved by a transfer" and the reader
could not see which transfers: on 15 September 2026 fourteen arrived after two weeks without bank
data, and only a database query showed them. The pass writes this column from now on, so the
account can list what moved it since the stand the reader stated.

BACKFILL BY IBAN, the pass's first and exact tier: a one-sided internal row (`is_internal_transfer`
and no counterpart) whose counterparty IBAN is a manual account's IBAN moved that account. The
pass's name and free-text tiers are not replayed here — a guess written into history would be
worse than a null, and a null reads as "not recorded" on the screen.

EXPAND-ONLY. One nullable column with an index; old code never writes it and cannot fail against
this schema.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d4e6f8a0b2c4"
down_revision: str | None = "c3d5e7f9a1b2"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    with op.batch_alter_table("transactions", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "moved_manual_account_id",
                sa.String(),
                nullable=True,
                comment="The hand-kept account the one-sided transfer pass moved by this row's "
                "amount; null on a row that moved nothing, and on a pair.",
            )
        )
    op.create_index(
        "ix_transactions_moved_manual_account_id", "transactions", ["moved_manual_account_id"], unique=False
    )
    # The IBAN tier of the pass, replayed over history: whitespace stripped and upper-cased on
    # both sides, the way `transfer_matcher._normalize_iban` reads them.
    op.execute(
        sa.text(
            """
            UPDATE transactions
            SET moved_manual_account_id = (
                SELECT a.id FROM accounts a
                WHERE a.is_manual = 1
                  AND a.iban IS NOT NULL
                  AND UPPER(REPLACE(a.iban, ' ', '')) = UPPER(REPLACE(transactions.counterparty_iban, ' ', ''))
                LIMIT 1
            )
            WHERE is_internal_transfer = 1
              AND matched_transfer_id IS NULL
              AND moved_manual_account_id IS NULL
              AND counterparty_iban IS NOT NULL
            """
        )
    )


def downgrade() -> None:
    op.drop_index("ix_transactions_moved_manual_account_id", table_name="transactions")
    with op.batch_alter_table("transactions", schema=None) as batch_op:
        batch_op.drop_column("moved_manual_account_id")
