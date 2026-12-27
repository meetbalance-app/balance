"""Add index on transactions.counterparty_name for income-sources aggregation.

Revision ID: 024
Revises: 023
Create Date: 2026-06-04
"""
from __future__ import annotations

from alembic import op

revision: str = "024"
down_revision: str | None = "023"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_transactions_counterparty_name",
        "transactions",
        ["counterparty_name"],
    )


def downgrade() -> None:
    op.drop_index("ix_transactions_counterparty_name", table_name="transactions")
