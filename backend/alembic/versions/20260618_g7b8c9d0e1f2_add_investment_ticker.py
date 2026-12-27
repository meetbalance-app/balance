"""add ticker_symbol and isin to investments

Revision ID: g7b8c9d0e1f2
Revises: f6a7b8c9d0e1
Create Date: 2026-06-18
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "g7b8c9d0e1f2"
down_revision = "f6a7b8c9d0e1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("investments", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "ticker_symbol",
                sa.String(20),
                nullable=True,
                comment="Exchange ticker, e.g. 'VWRL.AS' or 'BTC-EUR'. Used for automatic price sync.",
            )
        )
        batch_op.add_column(
            sa.Column(
                "isin",
                sa.String(12),
                nullable=True,
                comment="ISO 6166 ISIN code, e.g. 'IE00B3RBWM25'. Optional identifier alongside ticker.",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("investments", schema=None) as batch_op:
        batch_op.drop_column("isin")
        batch_op.drop_column("ticker_symbol")
