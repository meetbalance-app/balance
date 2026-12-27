"""add accounts.account_kind_source

Revision ID: c9e4a2b17d38
Revises: b8d3f1c0a29e
Create Date: 2026-08-18
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "c9e4a2b17d38"
down_revision = "b8d3f1c0a29e"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("accounts", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "account_kind_source",
                sa.String(length=16),
                nullable=True,
                comment="HOW `manual_account_kind` was decided: 'bank' (the provider sent an ISO "
                "20022 cash_account_type), 'name' (guessed from the account name), or 'user' "
                "(chosen by hand). NULL means unknown — an account typed before this column "
                "existed, which cannot be reconstructed and is therefore shown without a "
                "provenance line rather than with a guessed one. Exists because the error is not "
                "symmetric: a card standing as a payment account is counted as spendable money, "
                "and a guessed kind is the only case a reader needs to check (#413).",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("accounts", schema=None) as batch_op:
        batch_op.drop_column("account_kind_source")
