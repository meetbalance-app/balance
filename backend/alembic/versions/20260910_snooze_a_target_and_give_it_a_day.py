"""a target can be skipped for one month, can carry a due day, and yearly gains its set-aside half

Revision ID: d4b7c0e2591a
Revises: c8e2d4a91f36
Create Date: 2026-09-10

THREE CHANGES IN ONE REVISION, and for the reason the revision before this one gives: all three
land on `categories`, and each needs SQLite's batch mode, which reflects the table, builds a new
one, copies the rows and swaps it. Three revisions would rebuild the same table three times for one
deploy.

WHY A SNOOZE COLUMN. A reader who moves money out of an envelope with a target, and does not mean
to put it back this month, needs to be able to skip that target for the month. Balance has no such
thing -- a target the
reader deliberately skips this month keeps asking, in the row's target column, in the fourth gauge,
in the "below target" filter and in auto-assign. Four surfaces, because all four read one figure
(`target_needed`), which is what makes this cheap to build and annoying to miss. The column holds a
MONTH KEY rather than a boolean, so a skip is spent when the month turns and nobody has to remember
to switch it back.

WHY A DUE DAY. A monthly or weekly target has a day it falls due -- the subscription on the 23rd,
the groceries on Saturday -- and ours carry a date only on the two dated kinds. It is also the field
a fill order by date would need: filling by when money is needed sorts on that day, and for our two
most-used kinds that date does not exist.
Nullable, and no existing behaviour reads it as anything but "not set".

WHY `yearlySetAside`. `yearly` computes like `byDate`: it tops the balance up towards X, so what is
already in the envelope counts. There is no way to say "put X aside every year regardless of what is
in there" -- the same half that was missing from `weekly` until `weeklyRefill` (revision
c8e2d4a91f36). The pair is complete on all three cadences after this.

THE CHECK IS WRITTEN OUT HERE RATHER THAN IMPORTED, which is the rule the two revisions before this
one established: `app.models.category.TARGET_TYPES` builds the same constraint for a fresh database,
but a migration is a historical record, and importing the constant would let a ninth kind added next
year silently change what THIS revision did.

EXPAND-ONLY. Two nullable columns, and one CHECK strictly wider than the one it replaces -- every
value the old constraint accepted, the new one accepts. Old code never writes either column and
never writes `yearlySetAside`, so nothing it does can fail against this schema.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "d4b7c0e2591a"
down_revision: str | None = "c8e2d4a91f36"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

_CONSTRAINT = "ck_categories_target_type"
_OLD_CHECK = (
    "target_type IS NULL OR target_type IN "
    "('monthly', 'refill', 'weekly', 'weeklyRefill', 'byDate', 'yearly', 'balance')"
)
_NEW_CHECK = (
    "target_type IS NULL OR target_type IN "
    "('monthly', 'refill', 'weekly', 'weeklyRefill', 'byDate', 'yearly', 'yearlySetAside', "
    "'balance')"
)


def upgrade() -> None:
    with op.batch_alter_table("categories") as batch_op:
        batch_op.add_column(sa.Column("target_snoozed_month", sa.String(length=7), nullable=True))
        batch_op.add_column(sa.Column("target_due_day", sa.Integer(), nullable=True))
        # Dropped only to be re-created two lines down, WIDER. Every value the old CHECK accepted
        # the new one accepts, so nothing that satisfied the schema before can fail it after --
        # which is the whole of what expand-only protects. The gate reads one call at a time and
        # cannot see that a drop and a create on the same constraint inside one batch are a single
        # widening, so the marker below says it. It sits ON the call because that is where the gate
        # looks: `_line_has_marker` scans the call's own line range, never the lines above it.
        batch_op.drop_constraint(  # balance:allow-contract: re-created wider on the next line
            _CONSTRAINT, type_="check"
        )
        batch_op.create_check_constraint(_CONSTRAINT, _NEW_CHECK)


def downgrade() -> None:
    # THE DOWNGRADE CAN FAIL, and it should -- the same reasoning as the revision before this one.
    # A row already saved as `yearlySetAside` cannot satisfy the old constraint, and silently
    # rewriting somebody's target kind to make a rollback tidy would change what their envelope asks
    # for every year.
    with op.batch_alter_table("categories") as batch_op:
        batch_op.drop_constraint(_CONSTRAINT, type_="check")
        batch_op.create_check_constraint(_CONSTRAINT, _OLD_CHECK)
        batch_op.drop_column("target_due_day")
        batch_op.drop_column("target_snoozed_month")
