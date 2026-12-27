"""Add persisted dashboard alert acknowledgements.

Revision ID: 046_dashboard_alert_acknowledgements
Revises: 045_attachment_ocr_amount_candidates
Create Date: 2026-06-10
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "046_dashboard_alert_acknowledgements"
down_revision = "045_attachment_ocr_amount_candidates"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dashboard_alert_acknowledgements",
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("auth_users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("alert_id", sa.String(length=120), nullable=False),
        sa.Column("alert_fingerprint", sa.String(length=64), nullable=False),
        sa.Column("acknowledged_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.PrimaryKeyConstraint("user_id", "alert_id"),
    )
    op.create_index(
        "ix_dashboard_alert_ack_user_time",
        "dashboard_alert_acknowledgements",
        ["user_id", "acknowledged_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_dashboard_alert_ack_user_time",
        table_name="dashboard_alert_acknowledgements",
    )
    op.drop_table("dashboard_alert_acknowledgements")
