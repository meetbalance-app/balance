"""Create founding_surveys table for anonymous willingness-to-pay data.

Revision ID: founding_surveys
Revises: a72d8a128112
Create Date: 2026-07-16
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "founding_surveys"
down_revision = "a72d8a128112"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "founding_surveys",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("amount", sa.Integer(), nullable=False),
        sa.Column("locale", sa.String(length=8), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.PrimaryKeyConstraint("id"),
    )

    with op.batch_alter_table("founding_surveys") as batch_op:
        batch_op.create_index(
            "ix_founding_surveys_created_at",
            ["created_at"],
            unique=False,
        )


def downgrade() -> None:
    with op.batch_alter_table("founding_surveys") as batch_op:
        batch_op.drop_index("ix_founding_surveys_created_at")

    op.drop_table("founding_surveys")
