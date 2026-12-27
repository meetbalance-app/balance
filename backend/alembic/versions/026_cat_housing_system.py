"""Promote cat_housing to system category (is_system = 1).

System categories cannot be archived or deleted via the API.

Revision ID: 026
Revises: 025
Create Date: 2026-06-04
"""

from __future__ import annotations

from alembic import op

revision: str = "026"
down_revision: str | None = "025"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.execute(
        "UPDATE categories SET is_system = 1 WHERE id = 'cat_housing'"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE categories SET is_system = 0 WHERE id = 'cat_housing'"
    )
