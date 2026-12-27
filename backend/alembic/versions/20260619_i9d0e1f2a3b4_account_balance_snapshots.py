"""account_balance_snapshots table

Revision ID: i9d0e1f2a3b4
Revises: h8c9d0e1f2a3
Create Date: 2026-06-19 00:00:00
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "i9d0e1f2a3b4"
down_revision = "h8c9d0e1f2a3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "account_balance_snapshots",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column(
            "account_id",
            sa.String,
            sa.ForeignKey("accounts.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("snapshot_date", sa.Date, nullable=False),
        sa.Column("balance", sa.Float, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime,
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.UniqueConstraint(
            "account_id", "snapshot_date", name="uq_account_balance_snapshot_day"
        ),
    )
    op.create_index(
        "ix_account_balance_snapshots_account_date",
        "account_balance_snapshots",
        ["account_id", "snapshot_date"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_account_balance_snapshots_account_date",
        table_name="account_balance_snapshots",
    )
    op.drop_table("account_balance_snapshots")
