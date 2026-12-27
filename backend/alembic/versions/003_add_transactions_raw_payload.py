"""Add raw_payload column to transactions table

Revision ID: 003
Revises: 002
Create Date: 2026-05-31
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "003"
down_revision: str | None = "002"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column(
        "transactions",
        sa.Column("raw_payload", sa.JSON(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("transactions", "raw_payload")
