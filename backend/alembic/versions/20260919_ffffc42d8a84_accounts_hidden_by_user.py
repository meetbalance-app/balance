"""accounts.hidden_by_user — the reader's word, apart from the bank's

Revision ID: ffffc42d8a84
Revises: a1f0c3e9b2d4
Create Date: 2026-09-19

`is_active` carried two meanings (#579): "the bank still returns this account", which the sync
sets back to True on every run, and "the reader does not want to see it", which the Hide button
wrote into the same column — so hiding never survived the next sync. This column is the second
meaning on its own. The sync never touches it; `GET /accounts` filters on both.

EXPAND-ONLY. One nullable-with-default column, no data moved: every existing row reads false,
which is what every existing row meant. A code-only rollback ignores the column.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "ffffc42d8a84"
down_revision: str | None = "a1f0c3e9b2d4"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    with op.batch_alter_table("accounts") as batch_op:
        batch_op.add_column(
            sa.Column(
                "hidden_by_user",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
                comment="The reader hid this account; a sync never clears it (#579).",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("accounts") as batch_op:
        batch_op.drop_column("hidden_by_user")
