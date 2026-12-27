"""hide an envelope from the Budgets screen, without archiving its category

Revision ID: a3f8b21c4d97
Revises: d5c9a2f71e84
Create Date: 2026-09-08

The Budgets screen gains a way to put an envelope aside (designer's V5, 8 September 2026). One
column, and the whole design is in what it does NOT do.

NOT `is_archived`, AND THE DIFFERENCE IS THE POINT. Archiving takes a category out of every
selection list in the product. Hiding takes an envelope out of ONE SCREEN: it gets no
`budget_envelopes` row for the month, so it is outside budgeted, spent, available, what it still
needs, the four gauges, the foot and all four filters -- and the category stays choosable
everywhere else, on a transaction, in a picker, in a report.

THE CASE THAT DECIDES IT is hers: *Wedding*. It is over, its balance is not empty, and a late
invoice can still land on it next week. If hiding took it out of every picker, that invoice could
not be filed against it. That is a trap, so hiding does not reach the picker.

THE BALANCE IS KEPT, NOT SPENT. Hiding writes nothing to any envelope; it only stops new ones being
made. What the category last held is still on its last row, which is what the screen's hidden line
shows and what bringing it back restores.

Expand-only: one column with a server default of false, so every existing row reads false and old
code that never writes it is unaffected. The server default is what lets the column be added to a
live table without a backfill pass.
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "a3f8b21c4d97"
down_revision: str | None = "d5c9a2f71e84"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.add_column(
        "categories",
        sa.Column(
            "is_hidden_from_budgets",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("categories", "is_hidden_from_budgets")
