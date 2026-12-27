"""Add cat_income_other system category.

Revision ID: 012
Revises: 011
Create Date: 2026-06-01

Adds a default 'Overige Inkomsten' system category for positive transactions
that don't match any specific income rule. The dashboard already treats all
positive amounts as income regardless of category, so this only affects which
category-label the transaction carries.
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "012"
down_revision = "011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "INSERT OR IGNORE INTO categories "
            "(id, name, color, monthly_budget, icon, is_system) VALUES "
            "('cat_income_other', 'Overige Inkomsten',  '#22c55e', 0.0,   'trending-up',    1),"
            "('cat_shopping',     'Online Shoppen',     '#a855f7', 100.0, 'shopping-bag',   0),"
            "('cat_home',         'Huis & Tuin',        '#0ea5e9', 100.0, 'hammer',         0),"
            "('cat_personal_care','Persoonlijke Verzorging','#f43f5e', 50.0,'scissors',     0),"
            "('cat_cash',         'Geldopname',         '#a3a3a3', 0.0,   'banknote',       0)"
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "DELETE FROM categories WHERE id IN "
            "('cat_income_other','cat_shopping','cat_home','cat_personal_care','cat_cash')"
        )
    )
