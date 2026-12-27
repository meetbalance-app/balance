"""manual_assets + manual_asset_valuations tables (F7)

Revision ID: j0e1f2a3b4c5
Revises: i9d0e1f2a3b4
Create Date: 2026-06-21 00:00:00
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "j0e1f2a3b4c5"
down_revision = "i9d0e1f2a3b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "manual_assets",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("kind", sa.String(30), nullable=False, server_default="other_asset"),
        sa.Column("current_value", sa.Float, nullable=False, server_default="0"),
        sa.Column("currency", sa.String(3), nullable=False, server_default="EUR"),
        sa.Column("notes", sa.String(2000), nullable=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.true()),
        sa.Column("last_valued", sa.DateTime, nullable=True),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime, server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_manual_assets_is_active", "manual_assets", ["is_active"])

    op.create_table(
        "manual_asset_valuations",
        sa.Column("id", sa.String, primary_key=True),
        sa.Column(
            "asset_id",
            sa.String,
            sa.ForeignKey("manual_assets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("as_of", sa.Date, nullable=False),
        sa.Column("value", sa.Float, nullable=False),
        sa.Column("source", sa.String(20), nullable=False, server_default="manual"),
        sa.Column("created_at", sa.DateTime, server_default=sa.func.now(), nullable=False),
    )
    op.create_index(
        "ix_manual_asset_valuations_asset_date",
        "manual_asset_valuations",
        ["asset_id", "as_of"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_manual_asset_valuations_asset_date", table_name="manual_asset_valuations"
    )
    op.drop_table("manual_asset_valuations")
    op.drop_index("ix_manual_assets_is_active", table_name="manual_assets")
    op.drop_table("manual_assets")
