"""Add report archive table for generated PDF snapshots.

Revision ID: 035_report_archives
Revises: 034_add_scenarios_foundation
Create Date: 2026-06-09
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "035_report_archives"
down_revision = "034_add_scenarios_foundation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "report_archives",
        sa.Column("id", sa.String(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("auth_users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("storage_path", sa.String(length=700), nullable=False),
        sa.Column("is_scenario", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("scenario_name", sa.String(length=255), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
    )
    op.create_index(
        "ix_report_archives_user_created",
        "report_archives",
        ["user_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_report_archives_user_created", table_name="report_archives")
    op.drop_table("report_archives")
