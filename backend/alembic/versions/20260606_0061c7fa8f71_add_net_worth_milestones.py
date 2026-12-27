"""add_net_worth_milestones

Revision ID: 0061c7fa8f71
Revises: 032
Create Date: 2026-06-06 10:55:00.702701

"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '0061c7fa8f71'
down_revision: str | None = '032'
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "net_worth_milestones",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("date", sa.Date, nullable=False),
        sa.Column("label", sa.String(120), nullable=False),
        sa.Column("icon", sa.String(40), nullable=True),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("net_worth_milestones")
