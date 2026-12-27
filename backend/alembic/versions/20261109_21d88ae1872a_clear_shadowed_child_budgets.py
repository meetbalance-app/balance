"""clear the legacy budgets on subcategories under a budgeted parent (#2187, point 6)

Revision ID: 21d88ae1872a
Revises: 3d29d02c7a03
Create Date: 2026-11-09

ONE BUDGET PER BRANCH ARRIVED AFTER THE ROWS DID. Before the category routes refused it
(`categories._budget_already_in_this_branch`), a subcategory could carry a budget under a parent that
carried one too. On a live install, 7 September 2026, two of ten budgeted categories sat that way.
Everything that counts a budget already reads the parent alone: the board drops the child
(`budget_envelopes._without_budgeted_descendants`, the parent wins), the dashboard gives it no
ceiling, the alerts follow the board, and the close takes its rows in place carrying nothing. Only
the category screen still showed the figure, a budget that counts nowhere. The owner's ruling A of
12 October 2026: clear them with a one-time data migration, the update's database copy taken first,
no screen line.

WHICH ROWS: the ones the board drops for this reason, and only those whose clearing moves no row of
the board. A row is cleared when it carries a budget (`monthly_budget > 0`, the board's own test),
its parent is a row of the board (a budget above zero, not archived, not put aside, and not itself
under such a parent), and it has no subcategory of its own. The row's own archived or put-aside state
does not matter: either way the parent wins.

  - A budgeted child under a parent that is put aside or archived is a board row of its own, and
    keeps its budget: clearing it would take it off the board.
  - Older data's depth, a budgeted child holding a budgeted grandchild under a budgeted root, is
    left whole: the board leaves out an unbudgeted row that held money only under a parent on the
    board (`budget_rollover`'s holders), so a cleared grandchild would become a row of its own, and
    a cleared child would lift its grandchild onto the board. Measured in the test before this
    rule was added: the grandchild's 12.00 of spend left the root's row for a row of its own, and
    Ready to assign moved by 15.00.
  - A target is not a budget, and is left alone.

A cleared row with envelope rows becomes an unbudgeted category that has held money, and the board
leaves such a row out under a parent on the board (`budget_rollover`'s holders), so the board, Ready
to assign and every total read the same after as before (pinned by
`tests/test_migration_clear_shadowed_child_budgets.py`). Its envelope rows are not touched; the
close already treats them by their status, not by the budget.

THE SAFETY POINT is the updater's: `scripts/apply_update.sh` writes the database copy before the pull
and the migration and stops the update when it cannot (no copy, no migration), and
`scripts/restore_pre_update_snapshot.sh` puts it back.

ONE-WAY. The downgrade changes nothing, for the reason `20260726_repair_duplicate_damaged_snapshots`
gives: putting the cleared figures back would mean storing them only to restore a budget that counted
nowhere, which is a table and a failure mode for no benefit. The way back is the copy above.

Idempotent: a second run finds no row, because a cleared row no longer carries a budget and nothing
here changes which rows have children or which parents are budgeted. Expand-only: no schema is
written; the minor-unit twin follows the column through its trigger.
"""

import sqlalchemy as sa

from alembic import op

revision = "21d88ae1872a"
down_revision = "3d29d02c7a03"
branch_labels = None
depends_on = None

# The board's test for a budget on every level: the stored figure above zero (#1849), and for the
# parent and the grandparent the two conditions under which the board can show them; a parent with
# a grandparent that passes is itself dropped from the board, and its child is left alone.
_SHADOWED = sa.text(
    "SELECT child.id FROM categories AS child "
    "JOIN categories AS parent ON parent.id = child.parent_id "
    "WHERE child.monthly_budget > 0 "
    "AND parent.monthly_budget > 0 "
    "AND parent.is_archived = 0 "
    "AND parent.is_hidden_from_budgets = 0 "
    "AND NOT EXISTS (SELECT 1 FROM categories AS grandparent WHERE grandparent.id = parent.parent_id "
    "AND grandparent.monthly_budget > 0 AND grandparent.is_archived = 0 "
    "AND grandparent.is_hidden_from_budgets = 0) "
    "AND NOT EXISTS (SELECT 1 FROM categories AS grandchild WHERE grandchild.parent_id = child.id) "
    "ORDER BY child.id"
)


def clear_shadowed_child_budgets(conn: sa.Connection) -> list[str]:
    """Clear every budget the board drops under a budgeted parent; the ids it cleared, sorted.

    The rows are chosen first and written after, so the choice reads the database as it was.
    """
    ids = [row[0] for row in conn.execute(_SHADOWED)]
    if ids:
        conn.execute(
            sa.text("UPDATE categories SET monthly_budget = 0 WHERE id IN :ids").bindparams(
                sa.bindparam("ids", expanding=True)
            ),
            {"ids": ids},
        )
    return ids


def upgrade() -> None:
    cleared = clear_shadowed_child_budgets(op.get_bind())
    # A count, no ids, names or amounts: this line can reach a log.
    print(f"[21d88ae1872a] cleared {len(cleared)} subcategory budget(s) under a budgeted parent.")


def downgrade() -> None:
    """Intentionally a no-op: one-way, see the module docstring. Restore the update's copy instead."""
