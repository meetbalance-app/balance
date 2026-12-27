"""Add Enable Banking session tables

Revision ID: 005
Revises: 004
Create Date: 2026-06-01
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "005"
down_revision: str | None = "004"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "enable_banking_sessions",
        sa.Column("session_id", sa.String(length=128), nullable=False),
        sa.Column("aspsp_name", sa.String(length=255), nullable=True),
        sa.Column("aspsp_country", sa.String(length=2), nullable=True),
        sa.Column("valid_until", sa.DateTime(), nullable=True),
        sa.Column("status", sa.String(length=50), nullable=True),
        sa.Column("authorized", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("closed", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("psu_type", sa.String(length=50), nullable=True),
        sa.Column("psu_id_hash", sa.String(length=255), nullable=True),
        sa.Column("raw_payload", sa.JSON(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("session_id"),
    )
    op.create_index(
        "ix_enable_banking_sessions_valid_until",
        "enable_banking_sessions",
        ["valid_until"],
    )

    op.create_table(
        "enable_banking_session_accounts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("session_id", sa.String(length=128), nullable=False),
        sa.Column("uid", sa.String(length=128), nullable=False),
        sa.Column("account_id", sa.String(length=128), nullable=True),
        sa.Column("name", sa.String(length=255), nullable=True),
        sa.Column("iban", sa.String(length=34), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column("raw_payload", sa.JSON(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["session_id"],
            ["enable_banking_sessions.session_id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "session_id",
            "uid",
            name="uq_enable_banking_session_account_uid",
        ),
    )
    op.create_index(
        "ix_enable_banking_session_accounts_session_id",
        "enable_banking_session_accounts",
        ["session_id"],
    )
    op.create_index(
        "ix_enable_banking_session_accounts_uid",
        "enable_banking_session_accounts",
        ["uid"],
    )
    op.create_index(
        "ix_enable_banking_session_accounts_iban",
        "enable_banking_session_accounts",
        ["iban"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_enable_banking_session_accounts_iban",
        table_name="enable_banking_session_accounts",
    )
    op.drop_index(
        "ix_enable_banking_session_accounts_uid",
        table_name="enable_banking_session_accounts",
    )
    op.drop_index(
        "ix_enable_banking_session_accounts_session_id",
        table_name="enable_banking_session_accounts",
    )
    op.drop_table("enable_banking_session_accounts")
    op.drop_index(
        "ix_enable_banking_sessions_valid_until",
        table_name="enable_banking_sessions",
    )
    op.drop_table("enable_banking_sessions")
