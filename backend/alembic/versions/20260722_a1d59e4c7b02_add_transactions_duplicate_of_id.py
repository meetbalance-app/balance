"""add transactions.duplicate_of_id

Revision ID: a1d59e4c7b02
Revises: waitlist_drop_user_agent
Create Date: 2026-07-22
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "a1d59e4c7b02"
down_revision = "waitlist_drop_user_agent"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("transactions", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "duplicate_of_id",
                sa.String(),
                nullable=True,
                comment="Losing row of a user-confirmed duplicate -> surviving transaction id. "
                "Non-null = soft-hidden: excluded from every figure/listing/detection and "
                "skipped by sync so the flag persists. Reversible (unmerge clears it).",
            )
        )
    op.create_index(
        "ix_transactions_duplicate_of_id", "transactions", ["duplicate_of_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_transactions_duplicate_of_id", table_name="transactions")
    with op.batch_alter_table("transactions", schema=None) as batch_op:
        batch_op.drop_column("duplicate_of_id")
