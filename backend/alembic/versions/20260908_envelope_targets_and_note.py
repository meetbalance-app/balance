"""envelope target types, their date, and a note per envelope

Revision ID: d5c9a2f71e84
Revises: b7f4c1a90d33
Create Date: 2026-09-08

The Budgets screen gains six kinds of target (designer's spec §7): monthly, refill, weekly, byDate,
yearly and balance. Each reads the SAME `target_amount` differently — 500 means "assign 500 every
month" under `monthly` and "top up to 500" under `refill` — so the kind has to be stored beside the
amount. No value can tell those apart on its own.

THREE COLUMNS, AND DELIBERATELY NOT A FOURTH. `target_amount` already exists and already has the
right shape, so no amount column is added. Amounts stay `Float` (ADR-0003); the designer's handoff
asked for whole cents as integers and withdrew it once ADR-0003 was quoted back.

WHY NO TYPE IS GUESSED FOR EXISTING ROWS. Before this migration `target_amount` carried exactly one
of the six meanings — `refill`, "what this envelope should hold by the end of the month" — so
backfilling every row that has an amount with `target_type = 'refill'` would be defensible. It is
not done. A rule the reader never chose, applied silently to their money, is precisely what this
screen exists to make visible (designer, 8 September 2026). Those rows keep their amount, show an
em-dash in the target column, and the detail pane offers the amount already filled in with one
sentence: choose a type and it starts working.

THE CHECK IS WRITTEN OUT HERE RATHER THAN IMPORTED. `app.models.category.TARGET_TYPES` builds the
same constraint for a fresh database, but a migration is a historical record: importing a constant
would let a seventh type added next year silently change what THIS revision did. The two are held
together by a test that asks the live schema which values it accepts, not by a shared import.

Expand-only: three nullable columns and one CHECK that constrains only a column that did not exist a
moment ago. Old code never writes `target_type`, so the constraint cannot fire under a code-only
rollback.
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "d5c9a2f71e84"
down_revision: str | None = "b7f4c1a90d33"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

_CONSTRAINT = "ck_categories_target_type"
_CHECK = (
    "target_type IS NULL OR target_type IN "
    "('monthly', 'refill', 'weekly', 'byDate', 'yearly', 'balance')"
)


def upgrade() -> None:
    op.add_column("categories", sa.Column("target_type", sa.String(length=16), nullable=True))
    op.add_column("categories", sa.Column("target_date", sa.Date(), nullable=True))
    op.add_column("categories", sa.Column("note", sa.String(length=200), nullable=True))
    # SQLite cannot add a CHECK to a live table, so this rebuilds `categories`. Safe here: the
    # table carries one index and no foreign key (`parent_id` is a documented convention, not a
    # constraint), which is what makes batch mode's reflect-and-recreate lossless in this case.
    with op.batch_alter_table("categories") as batch_op:
        batch_op.create_check_constraint(_CONSTRAINT, _CHECK)


def downgrade() -> None:
    with op.batch_alter_table("categories") as batch_op:
        batch_op.drop_constraint(_CONSTRAINT, type_="check")
        batch_op.drop_column("note")
        batch_op.drop_column("target_date")
        batch_op.drop_column("target_type")
