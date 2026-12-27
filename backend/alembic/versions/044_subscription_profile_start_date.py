"""Add start_date to subscription profile metadata.

Revision ID: 044_subscription_profile_start_date
Revises: 043_webauthn_and_custom_logo_url
Create Date: 2026-06-10
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "044_subscription_profile_start_date"
down_revision = "043_webauthn_and_custom_logo_url"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("subscription_profiles") as batch_op:
        batch_op.add_column(sa.Column("start_date", sa.Date(), nullable=True))
        batch_op.create_check_constraint(
            "ck_subscription_profiles_start_before_end",
            "start_date IS NULL OR contract_end_date IS NULL OR start_date <= contract_end_date",
        )


def downgrade() -> None:
    with op.batch_alter_table("subscription_profiles") as batch_op:
        batch_op.drop_constraint("ck_subscription_profiles_start_before_end", type_="check")
        batch_op.drop_column("start_date")
