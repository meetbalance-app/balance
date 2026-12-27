"""Add notification_channels table for Apprise-based omnichannel delivery.

Revision ID: 041_notification_channels
Revises: 040_budget_envelopes
Create Date: 2026-06-10
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "041_notification_channels"
down_revision = "040_budget_envelopes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "notification_channels",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("channel_type", sa.String(length=32), nullable=False, server_default="apprise"),
        sa.Column("target_encrypted", sa.Text(), nullable=False),
        sa.Column(
            "triggers",
            sa.String(length=256),
            nullable=False,
            server_default="sync_error,token_expiry,daily_alerts",
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="1"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_notification_channels_is_active", "notification_channels", ["is_active"])


def downgrade() -> None:
    op.drop_index("ix_notification_channels_is_active", table_name="notification_channels")
    op.drop_table("notification_channels")
