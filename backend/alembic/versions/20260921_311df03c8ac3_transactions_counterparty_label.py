"""transactions.counterparty_label — the reader's own name for the other party, beside the bank's

Revision ID: 311df03c8ac3
Revises: c847a1b2d3e4
Create Date: 2026-09-21

Owner's decision of 20 September 2026 (inventory, point 10, form B) for #1234: a bank row keeps
the counterparty text the bank gave it — rules, the memory and the model match on that — and the
reader may put their own name beside it. This column is that name. Display only: nothing reads it
to decide anything.

EXPAND-ONLY. One nullable column, no data moved: every existing row reads null, which is what
every existing row meant. A code-only rollback ignores the column.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "311df03c8ac3"
down_revision: str | None = "c847a1b2d3e4"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    with op.batch_alter_table("transactions") as batch_op:
        batch_op.add_column(
            sa.Column(
                "counterparty_label",
                sa.String(length=120),
                nullable=True,
                comment="The reader's own name for the counterparty, beside the bank's text (#1234).",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("transactions") as batch_op:
        batch_op.drop_column("counterparty_label")
