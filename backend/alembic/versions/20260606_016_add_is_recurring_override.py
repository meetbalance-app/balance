"""add is_recurring_override to transactions

Revision ID: 016_recurring_override
Revises: 0061c7fa8f71
Create Date: 2026-06-06

"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "016_recurring_override"
down_revision = "0061c7fa8f71"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("transactions") as batch_op:
        batch_op.add_column(
            sa.Column("is_recurring_override", sa.Boolean(), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("transactions") as batch_op:
        batch_op.drop_column("is_recurring_override")
