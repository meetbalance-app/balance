"""Add user lock flag and feedback quarantine status.

Revision ID: 037_feedback_quarantine_and_user_locks
Revises: 036_categorization_governance
Create Date: 2026-06-09
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "037_feedback_quarantine_and_user_locks"
down_revision = "036_categorization_governance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("transactions") as batch_op:
        batch_op.add_column(
            sa.Column(
                "is_locked_by_user",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )

    with op.batch_alter_table("categorization_feedback") as batch_op:
        batch_op.add_column(
            sa.Column(
                "status",
                sa.String(length=16),
                nullable=False,
                server_default="pending",
            )
        )
        batch_op.add_column(sa.Column("reviewed_at", sa.DateTime(), nullable=True))
        batch_op.create_check_constraint(
            "ck_categorization_feedback_status",
            "status IN ('pending','approved','rejected')",
        )
        batch_op.create_index("ix_categorization_feedback_status", ["status"])


def downgrade() -> None:
    with op.batch_alter_table("categorization_feedback") as batch_op:
        batch_op.drop_index("ix_categorization_feedback_status")
        batch_op.drop_constraint("ck_categorization_feedback_status", type_="check")
        batch_op.drop_column("reviewed_at")
        batch_op.drop_column("status")

    with op.batch_alter_table("transactions") as batch_op:
        batch_op.drop_column("is_locked_by_user")
