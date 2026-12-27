"""Add is_fixed_cost to transactions

Revision ID: d4e5f6a7b8c9
Revises: c3d4e5f6a7b8
Create Date: 2026-06-15
"""

import sqlalchemy as sa

from alembic import op

revision = "d4e5f6a7b8c9"
down_revision = "c3d4e5f6a7b8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("transactions") as batch_op:
        batch_op.add_column(
            sa.Column("is_fixed_cost", sa.Boolean(), nullable=False, server_default="0")
        )
    op.create_index(
        "ix_transactions_is_fixed_cost", "transactions", ["is_fixed_cost"]
    )


def downgrade() -> None:
    op.drop_index("ix_transactions_is_fixed_cost", table_name="transactions")
    with op.batch_alter_table("transactions") as batch_op:
        batch_op.drop_column("is_fixed_cost")
