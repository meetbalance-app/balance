"""Create waitlist signups table for public landing page.

Revision ID: 049_waitlist_signups
Revises: 048_report_subscriptions
Create Date: 2026-06-11
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "049_waitlist_signups"
down_revision = "048_report_subscriptions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "waitlist_signups",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("email", sa.String(length=254), nullable=False),
        sa.Column("source", sa.String(length=64), nullable=True),
        sa.Column("user_agent", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email", name="uq_waitlist_signups_email"),
    )

    with op.batch_alter_table("waitlist_signups") as batch_op:
        batch_op.create_index(
            "ix_waitlist_signups_created_at",
            ["created_at"],
            unique=False,
        )


def downgrade() -> None:
    with op.batch_alter_table("waitlist_signups") as batch_op:
        batch_op.drop_index("ix_waitlist_signups_created_at")

    op.drop_table("waitlist_signups")
