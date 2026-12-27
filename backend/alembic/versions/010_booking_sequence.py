"""Add transactions.booking_sequence for deterministic intra-day sort

Revision ID: 010
Revises: 009
Create Date: 2026-06-01

Item 2.8 — nullable INTEGER column. Filled later (in sync_service) when the
provider supplies a sequence/booking order. Sort:
ORDER BY booking_date DESC, COALESCE(booking_sequence, 0) DESC, id DESC.
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "010"
down_revision: str | None = "009"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    with op.batch_alter_table("transactions") as batch:
        batch.add_column(sa.Column("booking_sequence", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("transactions") as batch:
        batch.drop_column("booking_sequence")
