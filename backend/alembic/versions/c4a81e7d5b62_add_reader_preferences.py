"""add reader_preferences

Revision ID: c4a81e7d5b62
Revises: b3f6d21c8a47
Create Date: 2026-08-30

A choice belongs to the reader, not to the browser.

Measured on 30 August 2026: this install held thirty server-side rows saying "I dismissed that"
and zero bytes saying "this is my board", so every dismissal already travelled between devices and
no choice did. Nobody drew that line; it fell out of where each feature happened to be built.
`recurring_tab_override.py` had even written the principle down ("so it survives page reloads and
device changes") without it ever reaching the layout.

One table, key/value, no user_id — Balance is single-user by design and the closest precedent
carries none either. The allowlist of keys and the size cap live in
`app/models/reader_preference.py`, beside the reasoning for where the line runs.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "c4a81e7d5b62"
down_revision = "b3f6d21c8a47"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "reader_preferences",
        sa.Column("key", sa.String(length=64), primary_key=True),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("reader_preferences")
