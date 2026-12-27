"""add amount_min and amount_max to rules

Revision ID: h8c9d0e1f2a3
Revises: g7b8c9d0e1f2
Create Date: 2026-06-18
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "h8c9d0e1f2a3"
down_revision = "g7b8c9d0e1f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("rules", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "amount_min",
                sa.Float(),
                nullable=True,
                comment="Optional lower bound (inclusive) on transaction amount. Negative for expenses.",
            )
        )
        batch_op.add_column(
            sa.Column(
                "amount_max",
                sa.Float(),
                nullable=True,
                comment="Optional upper bound (inclusive) on transaction amount. Negative for expenses.",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("rules", schema=None) as batch_op:
        batch_op.drop_column("amount_max")
        batch_op.drop_column("amount_min")
