"""auth_password_reset_tokens — the one-time tokens of a password-reset link

Revision ID: 3cf64308e8ee
Revises: 0e0bc04baecf
Create Date: 2026-10-26

Self-service password reset. On Balance Cloud the billing service knows the customer's address and
the app does not, so billing has the host mint a token (`scripts.password_reset_token`) and mails
the link; the app's public reset endpoints spend it. The table holds the sha256 of each token,
never the token: its scope (`password` or `full`), when it was made and when it expires, when it
ended (spent, replaced by a newer one, revoked) and how many wrong second factors it took.

EXPAND-ONLY. A new table; nothing that exists is read, altered or dropped. The code before it never
names it, so a code-only rollback runs as before with the table unused.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "3cf64308e8ee"
down_revision: str | None = "0e0bc04baecf"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "auth_password_reset_tokens",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("scope", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("ended_at", sa.DateTime(), nullable=True),
        sa.Column("failures", sa.Integer(), nullable=False, server_default="0"),
        sa.CheckConstraint("scope IN ('password','full')", name="ck_auth_password_reset_tokens_scope"),
        sa.UniqueConstraint("token_hash", name="uq_auth_password_reset_tokens_token_hash"),
    )


def downgrade() -> None:
    op.drop_table("auth_password_reset_tokens")  # balance:allow-contract: the downgrade of this revision's own table
