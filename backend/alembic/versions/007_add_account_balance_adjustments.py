"""Add account_balance_adjustments audit table

Revision ID: 007
Revises: 006
Create Date: 2026-06-01
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "007"
down_revision: str | None = "006"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "account_balance_adjustments",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column(
            "account_id",
            sa.String(),
            sa.ForeignKey("accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("old_balance", sa.Float(), nullable=False),
        sa.Column("new_balance", sa.Float(), nullable=False),
        sa.Column("delta", sa.Float(), nullable=False),
        sa.Column("reason", sa.String(length=500), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index(
        "ix_account_balance_adjustments_account_id",
        "account_balance_adjustments",
        ["account_id"],
    )
    op.create_index(
        "ix_account_balance_adjustments_created_at",
        "account_balance_adjustments",
        ["created_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_account_balance_adjustments_created_at",
        table_name="account_balance_adjustments",
    )
    op.drop_index(
        "ix_account_balance_adjustments_account_id",
        table_name="account_balance_adjustments",
    )
    op.drop_table("account_balance_adjustments")
