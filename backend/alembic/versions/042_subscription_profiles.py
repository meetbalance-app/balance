"""Add transaction subscription flag and subscription profile metadata.

Revision ID: 042_subscription_profiles
Revises: 041_notification_channels
Create Date: 2026-06-10
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "042_subscription_profiles"
down_revision = "041_notification_channels"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("transactions") as batch_op:
        batch_op.add_column(
            sa.Column(
                "is_subscription",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("0"),
            )
        )
        batch_op.create_index("ix_transactions_is_subscription", ["is_subscription"])

    op.create_table(
        "subscription_profiles",
        sa.Column("key_kind", sa.String(length=10), nullable=False),
        sa.Column("key_value", sa.String(length=256), nullable=False),
        sa.Column("contract_end_date", sa.Date(), nullable=True),
        sa.Column("notice_period_days", sa.Integer(), nullable=True),
        sa.Column("billing_cycle", sa.String(length=16), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "notice_period_days IS NULL OR notice_period_days >= 0",
            name="ck_subscription_profiles_notice_period",
        ),
        sa.CheckConstraint(
            "billing_cycle IS NULL OR billing_cycle IN ('weekly','monthly','quarterly','yearly','unknown')",
            name="ck_subscription_profiles_billing_cycle",
        ),
        sa.CheckConstraint(
            "status IN ('active','paused','pending_cancel','canceled')",
            name="ck_subscription_profiles_status",
        ),
        sa.PrimaryKeyConstraint("key_kind", "key_value"),
    )


def downgrade() -> None:
    op.drop_table("subscription_profiles")

    with op.batch_alter_table("transactions") as batch_op:
        batch_op.drop_index("ix_transactions_is_subscription")
        batch_op.drop_column("is_subscription")
