"""Add cat_housing (Rent & Mortgage) under cat_fixed_costs.

Adds cat_housing as a sub-category of cat_fixed_costs and updates the
existing hypotheek/huur categorisation rule to target it instead of the
parent container.

Revision ID: 025
Revises: 024
Create Date: 2026-06-04
"""

from __future__ import annotations

from alembic import op

revision: str = "025"
down_revision: str | None = "024"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    # ── 1. Add cat_housing category ───────────────────────────────────────────
    op.execute(
        """
        INSERT OR IGNORE INTO categories
            (id, name, color, monthly_budget, icon, is_system, parent_id,
             is_excluded_from_cashflow, is_archived)
        VALUES
            ('cat_housing', 'Huur & Hypotheek', '#1d4ed8', 1000.0, 'key-round',
             0, 'cat_fixed_costs', 0, 0)
        """
    )

    # ── 2. Update categorisation rule: huur/hypotheek → cat_housing ───────────
    # Also remove 'rent' from the pattern — it matches Dutch 'rente' (interest)
    # which causes false positives on many unrelated transactions.
    op.execute(
        """
        UPDATE rules
        SET category_id = 'cat_housing',
            pattern     = 'hypotheek|huur|mortgage'
        WHERE pattern LIKE '%hypotheek%'
          AND pattern LIKE '%huur%'
        """
    )

    # ── 3. Move only genuinely matching transactions to cat_housing ───────────
    # Use the same pattern to avoid incorrectly moving unrelated fixed-cost
    # transactions (e.g. energy, insurance, subscriptions) that happened to sit
    # on cat_fixed_costs.
    op.execute(
        """
        UPDATE transactions
        SET category_id = 'cat_housing'
        WHERE category_id = 'cat_fixed_costs'
          AND (description REGEXP '(?i)hypotheek|huur|mortgage'
               OR counterparty_name REGEXP '(?i)hypotheek|huur|mortgage')
        """
    )


def downgrade() -> None:
    # Restore rule target to cat_fixed_costs
    op.execute(
        """
        UPDATE rules
        SET category_id = 'cat_fixed_costs'
        WHERE category_id = 'cat_housing'
          AND pattern LIKE '%hypotheek%'
        """
    )

    # Move transactions back to cat_other_fixed_costs (the container was emptied
    # by migration 021, so this is the safest target)
    op.execute(
        """
        UPDATE transactions
        SET category_id = 'cat_other_fixed_costs'
        WHERE category_id = 'cat_housing'
        """
    )

    # Remove the category
    op.execute("DELETE FROM categories WHERE id = 'cat_housing'")
