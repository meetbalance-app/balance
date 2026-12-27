"""Fix missing server_default on created_at/updated_at for crypto_wallets and investment_snapshots.

Migration 020 created both tables without server_default=func.now() on the
timestamp columns. SQLite rejects inserts because the column is NOT NULL but
has no default. This migration recreates the columns with the correct default.

Revision ID: 023
Revises: 022
Create Date: 2026-06-04
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "023"
down_revision: str | None = "022"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    with op.batch_alter_table("crypto_wallets") as batch_op:
        batch_op.alter_column(
            "created_at",
            existing_type=sa.DateTime(),
            server_default=sa.func.now(),
            nullable=False,
        )
        batch_op.alter_column(
            "updated_at",
            existing_type=sa.DateTime(),
            server_default=sa.func.now(),
            nullable=False,
        )

    with op.batch_alter_table("investment_snapshots") as batch_op:
        batch_op.alter_column(
            "created_at",
            existing_type=sa.DateTime(),
            server_default=sa.func.now(),
            nullable=False,
        )
        batch_op.alter_column(
            "updated_at",
            existing_type=sa.DateTime(),
            server_default=sa.func.now(),
            nullable=False,
        )


def downgrade() -> None:
    with op.batch_alter_table("crypto_wallets") as batch_op:
        batch_op.alter_column(
            "created_at",
            existing_type=sa.DateTime(),
            server_default=None,
            nullable=False,
        )
        batch_op.alter_column(
            "updated_at",
            existing_type=sa.DateTime(),
            server_default=None,
            nullable=False,
        )

    with op.batch_alter_table("investment_snapshots") as batch_op:
        batch_op.alter_column(
            "created_at",
            existing_type=sa.DateTime(),
            server_default=None,
            nullable=False,
        )
        batch_op.alter_column(
            "updated_at",
            existing_type=sa.DateTime(),
            server_default=None,
            nullable=False,
        )
