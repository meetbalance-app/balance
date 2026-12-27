"""019_merchant_logo_cache

Voegt logo_cached en logo_fetch_failed toe aan de merchants-tabel.

Revision ID: 019
Revises: 018
Create Date: 2026-06-03
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "019"
down_revision = "018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("merchants") as batch_op:
        batch_op.add_column(
            sa.Column("logo_cached", sa.Boolean(), nullable=False, server_default="0")
        )
        batch_op.add_column(
            sa.Column("logo_fetch_failed", sa.Boolean(), nullable=False, server_default="0")
        )


def downgrade() -> None:
    with op.batch_alter_table("merchants") as batch_op:
        batch_op.drop_column("logo_fetch_failed")
        batch_op.drop_column("logo_cached")
