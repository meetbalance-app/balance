"""app_settings table — DB-backed user settings overlay

Stores user-managed preferences that previously lived in ``.env``, so ``.env``
is reserved for secrets + bootstrap config. Loaded as an override layer over the
``.env``-derived Settings at startup (see app/services/settings_store.py).

Revision ID: b1c2d3e4f5a6
Revises: a00d6ded6a4d
Create Date: 2026-06-23
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "b1c2d3e4f5a6"
down_revision = "a00d6ded6a4d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(), primary_key=True, nullable=False),
        sa.Column("value", sa.Text(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("app_settings")
