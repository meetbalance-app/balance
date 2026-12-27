"""drop rule_suggestion_dismissals — nothing has read or written it since #1313

Revision ID: 0e946cf7605d
Revises: ed9f2d47b0b5
Create Date: 2026-10-01

#1320. #1313 (in v0.3.0) took away the row prompt that wrote this table; since then nothing reads or
writes it but the reset "forget what Balance learned", which emptied it. It could not go in the same
deploy: the code before it still read the table, and the updater's code-only rollback would have put
that code back on a schema without it (`scripts/check_migration_expand_only.py`).

ONE RELEASE LATER, CHECKED RATHER THAN HOPED. An update fetches `main`, so "one release later" is not
a moment an installation passes by itself: one last migrated before #1313 could jump straight here in
one pull, with the code that still reads the table as its rollback target. `upgrade_floor` names the
first revision written after #1313's change, `7c4e2a9f1b36` (v0.3.0 carries it): a database that
comes from before it was last run by code that reads the table, and `alembic/env.py` refuses such a
run before its first migration, with `upgrade_floor_refusal`. Refused here instead, the migrations
before this one would already have run, each committed on its own. A new database has no earlier
code to roll back to and passes, as does every database v0.3.0 or later ran on.

WHAT THE FLOOR DOES NOT COVER. Every version from the floor up to this one still empties the table in
the reset (`forget_learning`); the line goes in the same change as this drop, as #1320 planned it. So
when an update that ran this migration fails at a later step and its code is rolled back, "forget
what Balance learned" and "clear all filing" stop with `no such table` before they change anything,
until an update gets through (measured on v0.3.0 and on the main before this change). No floor
reaches that, because no version that has run is without the line.

The downgrade puts the table back as `e5f6a7b8c9d0` made it, empty.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0e946cf7605d"
down_revision: str | None = "ed9f2d47b0b5"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

upgrade_floor = "7c4e2a9f1b36"
upgrade_floor_refusal = (
    "This database was last updated by a Balance older than v0.3.0, which still reads a table this\n"
    "version removes, so the update stopped before its first migration: the database is unchanged.\n"
    "Update to v0.3.0 first and let it bring the database to v0.3.0, then update again\n"
    '(docs/self-hosting/updating.md, "An update that asks for v0.3.0 first").'
)


def upgrade() -> None:
    op.drop_table("rule_suggestion_dismissals")  # balance:allow-contract readers gone since #1313 (v0.3.0); refused from before it by upgrade_floor


def downgrade() -> None:
    op.create_table(
        "rule_suggestion_dismissals",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("counterparty_name", sa.String(256), nullable=False, unique=True),
        sa.Column("dismissed_at", sa.DateTime, nullable=False),
    )
