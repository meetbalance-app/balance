"""drop merchant logo columns

Revision ID: 07e9ac1f0624
Revises: b1c2d3e4f5a6
Create Date: 2026-06-24 07:23:04.051024

"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = '07e9ac1f0624'
down_revision: str | None = 'b1c2d3e4f5a6'
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    # Merchant logos were removed entirely — drop the now-unused logo columns.
    with op.batch_alter_table("merchants", schema=None) as batch_op:
        batch_op.drop_column("logo_fetch_failed")
        batch_op.drop_column("logo_cached")
        batch_op.drop_column("custom_logo_url")
        batch_op.drop_column("logo_url")


def downgrade() -> None:
    with op.batch_alter_table("merchants", schema=None) as batch_op:
        batch_op.add_column(sa.Column("logo_url", sa.String(length=500), nullable=True))
        batch_op.add_column(sa.Column("custom_logo_url", sa.String(length=500), nullable=True))
        batch_op.add_column(
            sa.Column("logo_cached", sa.Boolean(), nullable=False, server_default="0")
        )
        batch_op.add_column(
            sa.Column("logo_fetch_failed", sa.Boolean(), nullable=False, server_default="0")
        )
