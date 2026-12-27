"""Add city_coordinates cache table for map geocoding.

Revision ID: 039_city_coordinates_cache
Revises: 038_receipt_ocr_pipeline
Create Date: 2026-06-10
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "039_city_coordinates_cache"
down_revision = "038_receipt_ocr_pipeline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "city_coordinates",
        sa.Column("city_key", sa.String(length=120), nullable=False),
        sa.Column("city_name", sa.String(length=120), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("country_code", sa.String(length=2), nullable=True),
        sa.Column("source", sa.String(length=32), nullable=True),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("city_key"),
    )

    op.create_index(
        "ix_city_coordinates_city_name",
        "city_coordinates",
        ["city_name"],
    )
    op.create_index(
        "ix_city_coordinates_updated_at",
        "city_coordinates",
        ["updated_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_city_coordinates_updated_at", table_name="city_coordinates")
    op.drop_index("ix_city_coordinates_city_name", table_name="city_coordinates")
    op.drop_table("city_coordinates")
