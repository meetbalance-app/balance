"""Add is_own_account column to accounts table

Revision ID: 004
Revises: 003
Create Date: 2026-06-01
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "004"
down_revision: str | None = "003"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column(
        "accounts",
        sa.Column(
            "is_own_account",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("1"),
        ),
    )


def downgrade() -> None:
    op.drop_column("accounts", "is_own_account")
