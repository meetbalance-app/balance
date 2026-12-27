"""slim category taxonomy to 8 spend 5 system

Reduce the top-level taxonomy from 19 to 13 (8 spend + 5 system). Transactions
keep their leaf category_id; only the display hierarchy changes — formerly
top-level categories are demoted to sub-categories, a new "Wonen" parent is
added, and a few top-levels are renamed.

All statements are idempotent UPDATEs / INSERT OR IGNORE: categories that do not
exist on a given install (e.g. the user-created Bouwdepot/Particulier/Verbouwing/
Buitengewoon) are simply not touched.

Revision ID: d7fc455d329a
Revises: 76bbd9e0331f
Create Date: 2026-06-26 11:02:49.055172

"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd7fc455d329a'
down_revision: str | None = '76bbd9e0331f'
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


# New top-level grouping introduced by this migration.
_WONEN_INSERT = (
    "INSERT OR IGNORE INTO categories "
    "(id, name, color, monthly_budget, icon, is_system, is_excluded_from_cashflow, "
    " is_archived, rollover_enabled, parent_id, created_at, updated_at) "
    "VALUES ('cat_wonen', 'Wonen', '#0ea5e9', 0, 'home', 0, 0, 0, 0, NULL, "
    "        CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
)

# Renames of categories kept as top-level (id -> new name).
_RENAMES = {
    "cat_shopping": "Shoppen",
    "cat_transport": "Vervoer",
    "cat_health": "Gezondheid & Verzorging",
    "cat_entertainment": "Vrije tijd",
    "cat_savings": "Sparen & Beleggen",
    "cat_clothing": "Kleding",
}

# Target parent for every category (None = top-level). The 8 spend + 5 system
# top-levels map to None; everything else becomes a sub-category. Two levels deep
# only (formerly grandchild Particulier/Verbouwing are flattened to their group).
_PARENTS = {
    # 8 spend top-levels
    "cat_groceries": None,
    "cat_dining": None,
    "cat_shopping": None,
    "cat_wonen": None,
    "cat_fixed_costs": None,
    "cat_transport": None,
    "cat_health": None,
    "cat_entertainment": None,
    # 5 system top-levels
    "cat_income": None,
    "cat_savings": None,
    "cat_internal": None,
    "cat_cash": None,
    "cat_uncategorized": None,
    # Shoppen
    "cat_clothing": "cat_shopping",
    # Wonen
    "cat_home": "cat_wonen",
    "cat_housing": "cat_wonen",
    "cat_energy": "cat_wonen",
    "cat_verbouwing": "cat_wonen",
    "cat_bouwdepot": "cat_wonen",
    # Vaste lasten
    "cat_insurance": "cat_fixed_costs",
    "cat_telecom": "cat_fixed_costs",
    "cat_subscriptions": "cat_fixed_costs",
    "cat_other_fixed_costs": "cat_fixed_costs",
    "cat_tax": "cat_fixed_costs",
    "cat_loans": "cat_fixed_costs",
    "cat_particulier": "cat_fixed_costs",
    # Gezondheid & Verzorging
    "cat_personal_care": "cat_health",
    # Vrije tijd
    "cat_travel": "cat_entertainment",
    "cat_sport": "cat_entertainment",
    "cat_other_entertainment": "cat_entertainment",
    "cat_education": "cat_entertainment",
    # Inkomsten
    "cat_salary": "cat_income",
    "cat_income_other": "cat_income",
    "cat_buitengewoon": "cat_income",
}


def upgrade() -> None:
    conn = op.get_bind()
    conn.execute(sa.text(_WONEN_INSERT))
    for cid, name in _RENAMES.items():
        conn.execute(
            sa.text("UPDATE categories SET name = :n, updated_at = CURRENT_TIMESTAMP WHERE id = :c"),
            {"n": name, "c": cid},
        )
    for cid, pid in _PARENTS.items():
        conn.execute(
            sa.text("UPDATE categories SET parent_id = :p, updated_at = CURRENT_TIMESTAMP WHERE id = :c"),
            {"p": pid, "c": cid},
        )


# Pre-slim parents (to restore on downgrade). Shipped defaults — user renames of
# top-levels (e.g. the custom "Fiets Lease") are not restorable and revert to the
# shipped default name.
_DOWN_PARENTS = {
    "cat_clothing": None,
    "cat_home": None,
    "cat_housing": "cat_fixed_costs",
    "cat_energy": "cat_fixed_costs",
    "cat_verbouwing": "cat_home",
    "cat_bouwdepot": None,
    "cat_tax": None,
    "cat_loans": None,
    "cat_particulier": "cat_loans",
    "cat_personal_care": None,
    "cat_education": None,
}
_DOWN_RENAMES = {
    "cat_shopping": "Online Shoppen",
    "cat_transport": "Auto & Transport",
    "cat_health": "Zorg & Gezondheid",
    "cat_entertainment": "Ontspanning",
    "cat_savings": "Sparen",
    "cat_clothing": "Kleding & Verzorging",
}


def downgrade() -> None:
    conn = op.get_bind()
    for cid, pid in _DOWN_PARENTS.items():
        conn.execute(
            sa.text("UPDATE categories SET parent_id = :p, updated_at = CURRENT_TIMESTAMP WHERE id = :c"),
            {"p": pid, "c": cid},
        )
    for cid, name in _DOWN_RENAMES.items():
        conn.execute(
            sa.text("UPDATE categories SET name = :n, updated_at = CURRENT_TIMESTAMP WHERE id = :c"),
            {"n": name, "c": cid},
        )
    # Re-home transactions off the removed parent before deleting it (defensive;
    # nothing should reference cat_wonen as a leaf since it never held txns).
    conn.execute(sa.text("UPDATE transactions SET category_id = 'cat_home' WHERE category_id = 'cat_wonen'"))
    conn.execute(sa.text("DELETE FROM categories WHERE id = 'cat_wonen'"))
