"""exchange_rate_history — every ECB publication, so a booking converts at its own day's rate

Revision ID: c3a1f7e5b208
Revises: 9b4f1e6a2c37
Create Date: 2026-09-27

#1642. `exchange_rates` holds one row per currency, the latest, so a transfer in another currency
to or from a hand-kept account was converted at whatever rate stood when it was converted, and a
move taken back a month later used that month's rate. This table keeps each publication the
refresh sees, one row per (currency, day); the rate lookup takes the last publication on or before
a booking's day.

EXPAND-ONLY. A new table, no data moved. The refresh fills it from its next run on (and once with
the ECB's ninety-day feed); old code never reads or writes it, so a code-only rollback ignores it.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c3a1f7e5b208"
down_revision: str | None = "9b4f1e6a2c37"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "exchange_rate_history",
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("rate", sa.Float(), nullable=False),
        sa.Column("source", sa.String(length=50), nullable=True),
        sa.PrimaryKeyConstraint("currency", "day"),
    )


def downgrade() -> None:
    op.drop_table("exchange_rate_history")
