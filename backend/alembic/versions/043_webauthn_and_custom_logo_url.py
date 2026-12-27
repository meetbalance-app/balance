"""Add server-side WebAuthn tables and merchant custom logo URL.

Revision ID: 043_webauthn_and_custom_logo_url
Revises: 042_subscription_profiles
Create Date: 2026-06-10
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "043_webauthn_and_custom_logo_url"
down_revision = "042_subscription_profiles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("merchants") as batch_op:
        batch_op.add_column(sa.Column("custom_logo_url", sa.String(length=500), nullable=True))

    op.create_table(
        "auth_webauthn_credentials",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("credential_id", sa.String(length=512), nullable=False),
        sa.Column("credential_public_key", sa.LargeBinary(), nullable=False),
        sa.Column("sign_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("transports", sa.String(length=255), nullable=True),
        sa.Column("device_type", sa.String(length=32), nullable=True),
        sa.Column("backed_up", sa.Boolean(), nullable=False, server_default=sa.text("0")),
        sa.Column("last_used_at", sa.DateTime(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.ForeignKeyConstraint(["user_id"], ["auth_users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("credential_id", name="uq_auth_webauthn_credentials_credential_id"),
    )
    op.create_index(
        "ix_auth_webauthn_credentials_user_id",
        "auth_webauthn_credentials",
        ["user_id"],
    )

    op.create_table(
        "auth_webauthn_challenges",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("ceremony_type", sa.String(length=20), nullable=False),
        sa.Column("challenge", sa.String(length=255), nullable=False),
        sa.Column("rp_id", sa.String(length=255), nullable=False),
        sa.Column("origin", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint(
            "ceremony_type IN ('registration','authentication')",
            name="ck_auth_webauthn_challenges_type",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["auth_users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_auth_webauthn_challenges_user_id",
        "auth_webauthn_challenges",
        ["user_id"],
    )
    op.create_index(
        "ix_auth_webauthn_challenges_expires_at",
        "auth_webauthn_challenges",
        ["expires_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_auth_webauthn_challenges_expires_at", table_name="auth_webauthn_challenges")
    op.drop_index("ix_auth_webauthn_challenges_user_id", table_name="auth_webauthn_challenges")
    op.drop_table("auth_webauthn_challenges")

    op.drop_index("ix_auth_webauthn_credentials_user_id", table_name="auth_webauthn_credentials")
    op.drop_table("auth_webauthn_credentials")

    with op.batch_alter_table("merchants") as batch_op:
        batch_op.drop_column("custom_logo_url")
