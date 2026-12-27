"""Add savings_goal column to accounts.

Revision ID: 013
Revises: 012
Create Date: 2026-06-02

Adds an optional `savings_goal` (EUR) on accounts. Only meaningful for
manual accounts with `manual_account_kind = 'savings'`, but stored on all
rows for schema simplicity. Used by the dashboard to render progress
toward a target.
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "013"
down_revision = "012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("accounts") as batch:
        batch.add_column(sa.Column("savings_goal", sa.Float(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("accounts") as batch:
        batch.drop_column("savings_goal")
