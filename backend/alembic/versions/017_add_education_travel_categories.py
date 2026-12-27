"""Add cat_education and cat_travel system categories.

Revision ID: 017
Revises: 016
Create Date: 2026-06-03

Adds Onderwijs & Cursussen and Reizen & Vakantie categories that are
referenced in the merchant dictionary but were missing from the database.
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "017"
down_revision: str = "016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "INSERT OR IGNORE INTO categories "
            "(id, name, color, monthly_budget, icon, is_system) VALUES "
            "('cat_education', 'Onderwijs & Cursussen', '#8b5cf6', 0.0,   'graduation-cap', 0),"
            "('cat_travel',    'Reizen & Vakantie',     '#f59e0b', 200.0, 'plane',          0)"
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "DELETE FROM categories WHERE id IN ('cat_education', 'cat_travel')"
        )
    )
