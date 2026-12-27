"""import_runs.undone_at — the moment an undo of the run last hid a row

Revision ID: d4e7f1a2b3c9
Revises: 6b1e9d0c4f27
Create Date: 2026-09-21

Her rule of 21 September 2026 for #1041: in Possible duplicates → Hidden, what an import undo hid
stands under one head per import — the file's name and the date of the undo — instead of a reason
on every row. The file's name the run already had; the date is this column, set by the undo route
each time it hides at least one row.

EXPAND-ONLY. One nullable column, no data moved: every existing run reads null, which is what every
existing run meant — a run undone before the column existed has no date, and its rows keep reading
"hidden by you" as they did. A code-only rollback ignores the column.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d4e7f1a2b3c9"
down_revision: str | None = "6b1e9d0c4f27"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    with op.batch_alter_table("import_runs") as batch_op:
        batch_op.add_column(
            sa.Column(
                "undone_at",
                sa.DateTime(),
                nullable=True,
                comment="When an undo of this run last hid a row (#1041); null while the run stands.",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("import_runs") as batch_op:
        batch_op.drop_column("undone_at")
