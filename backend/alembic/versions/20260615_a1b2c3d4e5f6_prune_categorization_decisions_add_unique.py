"""Prune categorization_decisions to latest per transaction + add unique constraint.

Every recategorize_all() was inserting a new row per transaction instead of
replacing the existing one. This caused unbounded growth (326k rows for 24k
transactions = 13x bloat) and made summarize_metrics progressively slower.

This migration:
1. Deletes all but the most recent decision row per transaction_id
2. Adds a UNIQUE constraint on transaction_id so future inserts replace correctly

Revision ID: a1b2c3d4e5f6
Revises: 215f4a597b37
Create Date: 2026-06-15
"""
from __future__ import annotations

from alembic import op

revision: str = "a1b2c3d4e5f6"
down_revision: str | None = "215f4a597b37"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Step 1: Delete duplicate rows, keeping only the most recent per transaction_id.
    # We keep the row with the highest decided_at (latest retrain result).
    op.execute(
        """
        DELETE FROM categorization_decisions
        WHERE id NOT IN (
            SELECT id FROM categorization_decisions AS d1
            WHERE decided_at = (
                SELECT MAX(d2.decided_at)
                FROM categorization_decisions AS d2
                WHERE d2.transaction_id = d1.transaction_id
            )
        )
        """
    )

    # Step 2: Add UNIQUE constraint on transaction_id via batch_alter_table
    # (required for SQLite — cannot ALTER COLUMN without table recreation).
    with op.batch_alter_table("categorization_decisions") as batch_op:
        batch_op.create_unique_constraint(
            "uq_categorization_decisions_transaction", ["transaction_id"]
        )


def downgrade() -> None:
    with op.batch_alter_table("categorization_decisions") as batch_op:
        batch_op.drop_constraint("uq_categorization_decisions_transaction", type_="unique")
