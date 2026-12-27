"""Add recurring_tab_overrides table.

Revision ID: 20260605_recurring_tab_overrides
Revises: 029
Create Date: 2026-06-05
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "20260605_recurring_tab_overrides"
down_revision = "029"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "recurring_tab_overrides",
        sa.Column("key_kind", sa.String(10), nullable=False),
        sa.Column("key_value", sa.String(256), nullable=False),
        sa.Column("tab", sa.String(32), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("key_kind", "key_value"),
    )


def downgrade() -> None:
    op.drop_table("recurring_tab_overrides")
