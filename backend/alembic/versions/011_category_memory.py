"""Add category_memory table for counterparty-based auto-categorisation

Revision ID: 011
Revises: 010
Create Date: 2026-06-01

Stores associations between a counterparty key (a normalized IBAN or a
normalized counterparty name) and a category_id. Built from user overrides
and used by the categorisation engine as the heaviest signal after a manual
override / internal transfer.

Two kinds of keys:
  * ``key_kind='iban'`` — UPPER, spaces removed
  * ``key_kind='name'`` — lowercase, only [a-z0-9] kept

Per (key_kind, key_value, category_id) we keep hit_count + last_seen so
conflicts can be scored: with several categories for the same key the
highest hit_count wins, and on an equal count the most recent.
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "011"
down_revision: str | None = "010"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.create_table(
        "category_memory",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("key_kind", sa.String(length=10), nullable=False),
        sa.Column("key_value", sa.String(length=128), nullable=False),
        sa.Column(
            "category_id",
            sa.String(),
            sa.ForeignKey("categories.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("hit_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "last_seen",
            sa.DateTime(),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint(
            "key_kind", "key_value", "category_id", name="uq_category_memory_key_cat"
        ),
    )
    op.create_index(
        "ix_category_memory_lookup",
        "category_memory",
        ["key_kind", "key_value"],
    )


def downgrade() -> None:
    op.drop_index("ix_category_memory_lookup", table_name="category_memory")
    op.drop_table("category_memory")
