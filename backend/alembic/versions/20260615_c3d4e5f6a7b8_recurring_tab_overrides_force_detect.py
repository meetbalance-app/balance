"""recurring_tab_overrides: add force_detect and label columns

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-06-15

"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "c3d4e5f6a7b8"
down_revision = "b2c3d4e5f6a7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("recurring_tab_overrides") as batch_op:
        batch_op.add_column(
            sa.Column(
                "force_detect",
                sa.Boolean(),
                nullable=False,
                server_default=sa.text("0"),
            )
        )
        batch_op.add_column(
            sa.Column("label", sa.String(256), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("recurring_tab_overrides") as batch_op:
        batch_op.drop_column("label")
        batch_op.drop_column("force_detect")
