"""a transaction can be left out of the totals on its own — F13, the engine under #604

Revision ID: 3e8b5c1a9d42
Revises: f2b8c1d9e4a7
Create Date: 2026-09-24

WHY A FLAG ON THE ROW. The only way to keep one booking out of income, spending and cashflow was a
category marked *Exclude from totals* — a category made to mark one row. A loan paid out onto the
current account is the case #604 measured: EUR 25.000 counted as income, and the fix was two
actions on two screens. Her answer of 20 September 2026 puts the exclusion on the booking itself,
in the row menu, and makes it the second step after saving a debt.

WHAT IT DOES NOT TOUCH: the balance. The row stays on its account and in every balance and net-worth
walk; only the readers that already honour the category exclusion leave it out.

EXPAND-ONLY. One column, NOT NULL with a server default of false, so every existing row reads as
counted — exactly what it was — and old code that never writes it keeps working.

NO TABLE REBUILD, IN EITHER DIRECTION. A rebuilt `transactions` loses the FTS5 sync triggers and
search silently misses every row synced afterwards (`a820038179d6` says so, and
`test_fts5_triggers.py` caught this revision doing it with a `sa.false()` default, which makes
Alembic's batch mode rebuild). So: no batch, a literal default, and a plain `ALTER TABLE … ADD
COLUMN` / `DROP COLUMN` — SQLite has had the second since 3.35 (this box 3.50, production 3.46), and
neither touches a trigger.
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "3e8b5c1a9d42"
down_revision: str | None = "f2b8c1d9e4a7"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.add_column(
        "transactions",
        sa.Column("excluded_from_reports", sa.Boolean(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    op.drop_column("transactions", "excluded_from_reports")  # balance:allow-contract: the downgrade of this revision's own column
