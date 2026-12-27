"""Add report subscription persistence for scheduled report delivery.

Revision ID: 048_report_subscriptions
Revises: 047_parent_only_category_budgets
Create Date: 2026-06-11
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "048_report_subscriptions"
down_revision = "047_parent_only_category_budgets"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "report_subscriptions",
        sa.Column("id", sa.String(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("recipient_email", sa.String(length=254), nullable=False),
        sa.Column(
            "report_format",
            sa.String(length=16),
            nullable=False,
            server_default=sa.text("'pdf'"),
        ),
        sa.Column(
            "locale",
            sa.String(length=8),
            nullable=False,
            server_default=sa.text("'nl'"),
        ),
        sa.Column(
            "day_of_month",
            sa.Integer(),
            nullable=False,
            server_default=sa.text("1"),
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("1"),
        ),
        sa.Column("last_sent_at", sa.DateTime(), nullable=True),
        sa.Column("last_sent_period", sa.String(length=7), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "day_of_month >= 1 AND day_of_month <= 31",
            name="ck_report_subscriptions_day_of_month",
        ),
        sa.CheckConstraint(
            "report_format IN ('pdf')",
            name="ck_report_subscriptions_format",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["auth_users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )

    with op.batch_alter_table("report_subscriptions") as batch_op:
        batch_op.create_index(
            "ix_report_subscriptions_user_active",
            ["user_id", "is_active"],
            unique=False,
        )


def downgrade() -> None:
    with op.batch_alter_table("report_subscriptions") as batch_op:
        batch_op.drop_index("ix_report_subscriptions_user_active")

    op.drop_table("report_subscriptions")
