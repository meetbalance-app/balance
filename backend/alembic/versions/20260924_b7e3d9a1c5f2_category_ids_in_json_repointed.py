"""split parts and saved report filters follow the four ids #1301 renamed away (#1357)

Revision ID: b7e3d9a1c5f2
Revises: 7c4e2a9f1b36
Create Date: 2026-09-24

WHAT #1301 MISSED. Revision `f2b8c1d9e4a7` carried the owner's Verbouwing, Bouwdepot and
Buitengewoon to the standard ids and merged Particulier into Overige Vaste Lasten: eleven columns
repointed, then the four old rows deleted. Three places hold a category id inside JSON and were not
among the eleven — a split transaction's parts (`transactions.splits`, summed per part by
`money_agg`), and the saved filters of a report and of its earlier versions
(`report_templates.config_json`, `report_template_versions.config_json`: an
`exclude_category_ids` list and a widget's `category_id`). On an install that had those ids, a
split part sums under a category that does not exist, and a saved exclusion is silently lifted.

WHAT THIS DOES. Walks those three columns and replaces each of the four old ids with the id its row
was carried to — the mapping `f2b8c1d9e4a7` used — ONLY when the old id no longer exists as a
category and the new one does. An install that never had them changes nothing, and a row that names
none of them is not rewritten.

WHAT IT CANNOT DO. `f2b8c1d9e4a7`'s `_carry_over` did not copy `target_due_day` and
`target_snoozed_month`; on an install that already ran it, the old row is gone and those two values
are only in a backup taken before the upgrade. `_carry_over` now copies them, for installs that
have not run it yet (the owner's ruling of 24 September 2026).

A FROZEN LIST. `app.services.category_holders` is the list as it stands now; a migration keeps its
own, as it stood when it was written.

Downgrade: nothing — the ids this replaces no longer exist, so putting them back would recreate
the dangling references this repairs.
"""
from __future__ import annotations

import json
from typing import Any

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b7e3d9a1c5f2"
down_revision: str | None = "7c4e2a9f1b36"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

#: the ids `f2b8c1d9e4a7` deleted -> where their rows went
MOVED: dict[str, str] = {
    "cat_verbouwing": "cat_renovation",
    "cat_bouwdepot": "cat_construction_deposit",
    "cat_buitengewoon": "cat_income_oneoff",
    "cat_particulier": "cat_other_fixed_costs",
}
#: (table, primary key, JSON column) — the category-id holders the eleven columns did not cover
JSON_HOLDERS: tuple[tuple[str, str, str], ...] = (
    ("transactions", "id", "splits"),
    ("report_templates", "id", "config_json"),
    ("report_template_versions", "id", "config_json"),
)


def _repoint(value: Any, mapping: dict[str, str]) -> Any:
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for key, item in value.items():
            if key == "category_id" and isinstance(item, str):
                out[key] = mapping.get(item, item)
            elif key.endswith("category_ids") and isinstance(item, list):
                out[key] = [mapping.get(x, x) if isinstance(x, str) else x for x in item]
            else:
                out[key] = _repoint(item, mapping)
        return out
    if isinstance(value, list):
        return [_repoint(item, mapping) for item in value]
    return value


def upgrade() -> None:
    bind = op.get_bind()
    existing = {row[0] for row in bind.execute(sa.text("SELECT id FROM categories"))}
    # An id that exists again (a reader made one by that id since) is theirs; leave it be.
    mapping = {old: new for old, new in MOVED.items() if old not in existing and new in existing}
    if not mapping:
        return
    for table, key, column in JSON_HOLDERS:
        rows = bind.execute(sa.text(
            f"SELECT {key}, {column} FROM {table} WHERE {column} IS NOT NULL"  # noqa: S608 — table and column come from the constant list above
        )).fetchall()
        for row_id, raw in rows:
            try:
                value = json.loads(raw) if isinstance(raw, str) else raw
            except ValueError:
                continue
            repointed = _repoint(value, mapping)
            if repointed != value:
                bind.execute(
                    sa.text(f"UPDATE {table} SET {column} = :value WHERE {key} = :id")  # noqa: S608 — table and column come from the constant list above
                    .bindparams(value=json.dumps(repointed), id=row_id)
                )


def downgrade() -> None:
    pass
