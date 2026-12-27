"""add accounts.settlement_iban

Revision ID: b8d3f1c0a29e
Revises: f7b2c05d9e14
Create Date: 2026-08-18
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "b8d3f1c0a29e"
down_revision = "f7b2c05d9e14"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("accounts", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "settlement_iban",
                sa.String(length=34),
                nullable=True,
                comment="For a credit card: the issuer's collection IBAN — the account the "
                "monthly settlement is paid TO. Enable Banking never sends it (it belongs to "
                "the issuer, not to the card), so it is entered by hand. Recording it is what "
                "lets the settlement be recognised as an internal transfer instead of counting "
                "the same spend twice (#410). NOT the card's own IBAN: `iban` is unique and the "
                "sync merges accounts by it, and two cards from one issuer share this value.",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("accounts", schema=None) as batch_op:
        batch_op.drop_column("settlement_iban")
