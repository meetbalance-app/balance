"""rule_suggestion_dismissals table

Revision ID: e5f6a7b8c9d0
Revises: d4e5f6a7b8c9
Create Date: 2026-06-16 00:00:00
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "e5f6a7b8c9d0"
down_revision = "d4e5f6a7b8c9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rule_suggestion_dismissals",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("counterparty_name", sa.String(256), nullable=False, unique=True),
        sa.Column("dismissed_at", sa.DateTime, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("rule_suggestion_dismissals")
