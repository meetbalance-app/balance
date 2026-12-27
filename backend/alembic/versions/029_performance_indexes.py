"""Add missing performance indexes

Revision ID: 029
Revises: 028
Create Date: 2026-06-05

Fixes identified in the 2026-06-05 codebase audit:
- P1: ix_transactions_transaction_date — SpendPulse does a full table scan
  without this index (SCAN transactions instead of SEARCH using index).
- P3: ix_transactions_date_internal — Dashboard GROUP BY queries use a TEMP
  B-TREE; a composite (booking_date, is_internal_transfer) index lets SQLite
  avoid the extra sort step for the most common aggregation pattern.
"""
from __future__ import annotations

from alembic import op

# revision identifiers, used by Alembic.
revision = "029"
down_revision = "028"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # P1 — SpendPulse heatmap: queries by transaction_date
    op.create_index(
        "ix_transactions_transaction_date",
        "transactions",
        ["transaction_date"],
        unique=False,
    )

    # P3 — Dashboard aggregates: most queries filter by both booking_date range
    # and is_internal_transfer = 0. The composite index lets SQLite use a range
    # scan on booking_date while filtering internal transfers cheaply.
    op.create_index(
        "ix_transactions_date_internal",
        "transactions",
        ["booking_date", "is_internal_transfer"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_transactions_date_internal", table_name="transactions")
    op.drop_index("ix_transactions_transaction_date", table_name="transactions")
