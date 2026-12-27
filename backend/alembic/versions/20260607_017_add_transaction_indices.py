"""Add performance indices on transactions table.

Revision ID: 017_transaction_indices
Revises: 016_recurring_override
Create Date: 2026-06-07
"""
from __future__ import annotations

from alembic import op

revision = "017_transaction_indices"
down_revision = "016_recurring_override"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_transactions_booking_date "
        "ON transactions (booking_date)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_transactions_category_id "
        "ON transactions (category_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_transactions_is_internal_transfer "
        "ON transactions (is_internal_transfer)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_transactions_counterparty_iban "
        "ON transactions (counterparty_iban)"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_transactions_booking_date")
    op.execute("DROP INDEX IF EXISTS ix_transactions_category_id")
    op.execute("DROP INDEX IF EXISTS ix_transactions_is_internal_transfer")
    op.execute("DROP INDEX IF EXISTS ix_transactions_counterparty_iban")
