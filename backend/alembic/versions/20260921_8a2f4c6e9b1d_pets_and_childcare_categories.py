"""two leaves the places fixture points at: Huisdieren (top-level) and Kinderopvang (under Vaste lasten)

The owner's decisions of 21 September 2026: pets are a top-level category of their own — "vaste,
herkenbare uitgaven", not a corner of health — and childcare is a leaf under fixed costs. The
places fixture (Overture Maps + Foursquare chains) carries ~2,000 pet shops, vets and groomers and
~2,800 day-care centres under these two ids, so the ids have to exist before that fixture loads;
``merchant_fixture.py`` skips a category the database does not have, with a count in the log.

Idempotent ``INSERT OR IGNORE`` like every category seed since 017 (education, travel):
``is_system`` 0, budget 0, the tone comes from ``category_palette.ASSIGNMENT``. Expand-only.

Revision ID: 8a2f4c6e9b1d
Revises: d4e7f1a2b3c9
Create Date: 2026-09-21 14:20:00
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8a2f4c6e9b1d"
down_revision: str | None = "d4e7f1a2b3c9"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.execute(
        sa.text(
            "INSERT OR IGNORE INTO categories "
            "(id, name, color, monthly_budget, icon, is_system, is_excluded_from_cashflow, "
            " is_archived, rollover_enabled, parent_id, created_at, updated_at) VALUES "
            "('cat_pets',      'Huisdieren',   '#a16207', 0.0, 'paw-print', 0, 0, 0, 0, NULL, "
            "                  CURRENT_TIMESTAMP, CURRENT_TIMESTAMP),"
            "('cat_childcare', 'Kinderopvang', '#0891b2', 0.0, 'baby',      0, 0, 0, 0, 'cat_fixed_costs', "
            "                  CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
        )
    )


def downgrade() -> None:
    # A transaction or merchant on one of the two leaves would be orphaned by a plain delete;
    # move them to the parent (or Uncategorised for the top-level) first, then drop the rows.
    op.execute(sa.text("UPDATE transactions SET category_id = 'cat_uncategorized' WHERE category_id = 'cat_pets'"))
    op.execute(sa.text("UPDATE transactions SET category_id = 'cat_fixed_costs' WHERE category_id = 'cat_childcare'"))
    op.execute(sa.text("DELETE FROM merchant_aliases WHERE category_id IN ('cat_pets', 'cat_childcare')"))
    op.execute(sa.text("DELETE FROM merchants WHERE category_id IN ('cat_pets', 'cat_childcare')"))
    op.execute(sa.text("DELETE FROM categories WHERE id IN ('cat_pets', 'cat_childcare')"))
