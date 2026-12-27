"""import_runs, and transactions.import_run_id — the stamp every statement import leaves

Revision ID: 6b1e9d0c4f27
Revises: 311df03c8ac3
Create Date: 2026-09-21

Owner's decision of 20 September 2026 (inventory, point 6, form A) for #1041: a row knew it came
from a statement only by its id prefix, and a wrong file on the wrong account had no way back
short of a database copy. `import_runs` is one row per import — when, which file, which account,
how many rows; never an amount, never a counterparty — and `transactions.import_run_id` points
each imported row at its run, so a run can be undone from the app in ADR-0013's form.

EXPAND-ONLY. One new table, one nullable column with its index, no data moved: every existing row
reads null, which is what every existing row meant — a row imported before the stamp carries no
run and is not undoable from the app. A code-only rollback ignores both.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "6b1e9d0c4f27"
down_revision: str | None = "311df03c8ac3"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.create_table(
        "import_runs",
        sa.Column("id", sa.String(length=40), primary_key=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("filename", sa.String(length=120), nullable=True),
        sa.Column(
            "account_id", sa.String(), sa.ForeignKey("accounts.id", ondelete="SET NULL"), nullable=True
        ),
        sa.Column("source_format", sa.String(length=24), nullable=False),
        sa.Column("imported", sa.Integer(), nullable=False, server_default="0"),
    )
    # The column without a named constraint, the way `duplicate_of_id` (a1d59e4c7b02) was added:
    # SQLite's batch mode refuses an unnamed foreign key, and the model declares the reference.
    with op.batch_alter_table("transactions", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "import_run_id",
                sa.String(length=40),
                nullable=True,
                comment="The statement import this row came from (#1041); null before the stamp existed.",
            )
        )
    op.create_index("ix_transactions_import_run_id", "transactions", ["import_run_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_transactions_import_run_id", table_name="transactions")
    with op.batch_alter_table("transactions", schema=None) as batch_op:
        batch_op.drop_column("import_run_id")
    op.drop_table("import_runs")
