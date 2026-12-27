"""a reader-chosen order for the board, and a seventh target kind

Revision ID: c8e2d4a91f36
Revises: a3f8b21c4d97
Create Date: 2026-09-09

TWO CHANGES IN ONE REVISION, and that is on purpose rather than for convenience. Both land on
`categories`, and both need SQLite's batch mode -- which reflects the table, builds a new one,
copies the rows and swaps it. Two revisions would rebuild the same table twice for one deploy; one
`batch_alter_table` does it once.

WHY THE ORDER COLUMN. When Ready to assign cannot cover everything, the fill order is the
priority, and the right one funds in the order the money is NEEDED, falling back on the reader's own
category order only to break a tie -- which means the reader has to be able to set that order.
Balance fills in "board order", which the designer's
section 6 states as the rule, and the board is ordered by `Category.name.asc()`. So the priority
when the pot runs short is the ALPHABET: Boodschappen beats Huur because B comes before H, and there
is nothing anywhere to change it with. Nobody chose that and no reader can predict it.

`sort_order` is NULL for every existing row, and that is the whole of its migration story: the board
sorts on `(sort_order, name)` with NULLs last, so a database that has never been reordered lists in
exactly the order it lists in today. Nothing moves until a reader moves it.

WHY `weeklyRefill`. The six kinds pair a cadence with a behaviour, but only for the month: `monthly`
sets aside X every month and `refill` tops the balance up TO X. Weekly has only the set-aside half,
so the commonest envelope there is -- groceries -- cannot be expressed: 100 each week, with what
is left over counting toward next week. Under `weekly` that leftover compounds instead.

THE CHECK IS WRITTEN OUT HERE RATHER THAN IMPORTED, which is the rule the previous revision
established: `app.models.category.TARGET_TYPES` builds the same constraint for a fresh database, but
a migration is a historical record. Importing the constant would let an eighth kind added next year
silently change what THIS revision did.

EXPAND-ONLY. One nullable column, and one CHECK strictly wider than the one it replaces -- every
value the old constraint accepted, the new one accepts. Old code never writes `sort_order` and never
writes `weeklyRefill`, so nothing it does can fail against this schema.

FOLLOWED BY d4b7c0e2591a (10 September 2026), which widens the same CHECK again for `yearlySetAside`
and adds the snooze month and the due day. Noted here because a chain that only records its
predecessors has to be read backwards to be understood.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "c8e2d4a91f36"
down_revision: str | None = "a3f8b21c4d97"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

_CONSTRAINT = "ck_categories_target_type"
_OLD_CHECK = (
    "target_type IS NULL OR target_type IN "
    "('monthly', 'refill', 'weekly', 'byDate', 'yearly', 'balance')"
)
_NEW_CHECK = (
    "target_type IS NULL OR target_type IN "
    "('monthly', 'refill', 'weekly', 'weeklyRefill', 'byDate', 'yearly', 'balance')"
)


def upgrade() -> None:
    with op.batch_alter_table("categories") as batch_op:
        batch_op.add_column(sa.Column("sort_order", sa.Integer(), nullable=True))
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
    # THE DOWNGRADE CAN FAIL, and it should. A row already saved as `weeklyRefill` cannot satisfy
    # the old constraint, and silently rewriting somebody's target kind to make a rollback tidy
    # would change what their envelope asks for every month. Rolling back past this revision on a
    # database that has used the new kind is a decision, not a formality.
    with op.batch_alter_table("categories") as batch_op:
        batch_op.drop_constraint(_CONSTRAINT, type_="check")
        batch_op.create_check_constraint(_CONSTRAINT, _OLD_CHECK)
        batch_op.drop_column("sort_order")
