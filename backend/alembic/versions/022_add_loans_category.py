"""Add cat_loans category (Leningen & Aflossingen).

Revision ID: 022
Revises: 021
Create Date: 2026-06-04
"""

from __future__ import annotations

import sqlalchemy as sa  # noqa: F401

from alembic import op

revision = "022"
down_revision = "021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        INSERT OR IGNORE INTO categories
            (id, name, color, monthly_budget, icon, is_system, is_excluded_from_cashflow, is_archived)
        VALUES
            ('cat_loans', 'Leningen & Aflossingen', '#dc2626', 0.0, 'credit-card', 0, 0, 0)
        """
    )
    op.execute(
        """
        INSERT OR IGNORE INTO rules
            (pattern, match_field, category_id, priority, is_active)
        VALUES
            ('aflossing|lening|krediet|schuld|hypotheek\\s*aflossing|persoonlijke\\s*lening|studieschuld|drp\\b',
             'description', 'cat_loans', 80, 1)
        """
    )


def downgrade() -> None:
    op.execute("DELETE FROM rules WHERE category_id = 'cat_loans'")
    op.execute("DELETE FROM categories WHERE id = 'cat_loans'")
