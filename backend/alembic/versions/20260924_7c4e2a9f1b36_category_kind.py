"""a category says whether it is income — one column instead of five derivations (#1042)

Revision ID: 7c4e2a9f1b36
Revises: 3e8b5c1a9d42
Create Date: 2026-09-24

WHY A COLUMN. "Income" was derived in five places, each its own way: the sign guard and the
suggestion route asked for `cat_income` and its children, the envelope average asked the same
thing in its own query, the repair script a third time, the copilot tested an id prefix, and the
lexicon kept a set of two ids. They agreed on the shipped tree and nowhere else. Now the category
carries it and the four that read the tree read the column; the lexicon's two ids describe its own
static targets and a test pins them to it.

WHAT IT HOLDS. `income` for `cat_income` and everything under it, `expense` for the rest — the
same split the five made, so no figure moves. After this revision the ORM keeps it (a listener on
every flush, in `app/models/category.py`); here the existing rows are backfilled from the tree.
The backfill walks the tree recursively even though the API allows one level, so a database that
was nested deeper before that rule gets the same answer the listener would give it.

NO TABLE REBUILD. A literal default and a plain `ALTER TABLE … ADD COLUMN` / `DROP COLUMN`, as in
`3e8b5c1a9d42`: SQLite has had the second since 3.35.

EXPAND-ONLY. One column with a server default, so code that never writes it keeps working.
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "7c4e2a9f1b36"
down_revision: str | None = "3e8b5c1a9d42"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.add_column(
        "categories",
        sa.Column("kind", sa.String(16), nullable=False, server_default="expense"),
    )
    op.execute(
        sa.text(
            """
            WITH RECURSIVE income(id) AS (
                SELECT id FROM categories WHERE id = 'cat_income'
                UNION
                SELECT c.id FROM categories c JOIN income i ON c.parent_id = i.id
            )
            UPDATE categories SET kind = 'income' WHERE id IN (SELECT id FROM income)
            """
        )
    )


def downgrade() -> None:
    op.drop_column("categories", "kind")  # balance:allow-contract: the downgrade of this revision's own column
