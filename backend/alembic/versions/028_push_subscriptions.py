"""Migration 028 — push_subscriptions table (X8)."""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "028"
down_revision: str | None = "027"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "push_subscriptions",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("endpoint", sa.Text, unique=True, nullable=False),
        sa.Column("keys", sa.JSON, nullable=False),
        sa.Column("user_agent", sa.String(256), nullable=True),
        sa.Column("triggers", sa.String(256), nullable=False, server_default="budget,sync_error,token_expiry"),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime, nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("push_subscriptions")
