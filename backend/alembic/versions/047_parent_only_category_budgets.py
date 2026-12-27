"""Clear budgets on child categories to enforce parent-only budgeting.

Revision ID: 047_parent_only_category_budgets
Revises: 046_dashboard_alert_acknowledgements
Create Date: 2026-06-10
"""
from __future__ import annotations

from alembic import op

revision = "047_parent_only_category_budgets"
down_revision = "046_dashboard_alert_acknowledgements"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        UPDATE categories
        SET monthly_budget = 0.0
        WHERE parent_id IS NOT NULL
          AND monthly_budget != 0.0
        """
    )


def downgrade() -> None:
    # Destructive data change: prior child-budget values are intentionally not restored.
    pass
