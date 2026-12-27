"""accounts.sort_order — the order the reader put their accounts in

Revision ID: 9b4f1e6a2c37
Revises: 5d2f8a1c7e30
Create Date: 2026-09-25

F40 of #1078. The accounts panel sorted by name and nothing could change it, so the account a
reader opens every day stood wherever the alphabet put it. The designer's answer of 20 September
2026 gives every row of that panel a grip, and the order it sets has to outlive the browser.

The same shape as `categories.sort_order` (c8e2d4a91f36): NULL for every existing row, and
`GET /accounts` sorts on `(sort_order, name)` with NULLs last, so an install nobody has reordered
lists in exactly the order it lists in today. Nothing moves until the reader moves it. Order only:
no balance, total or figure reads this column.

EXPAND-ONLY. One nullable column, no data moved; old code never reads or writes it, so a code-only
rollback ignores it.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9b4f1e6a2c37"
down_revision: str | None = "5d2f8a1c7e30"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    with op.batch_alter_table("accounts") as batch_op:
        batch_op.add_column(sa.Column("sort_order", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("accounts") as batch_op:
        batch_op.drop_column("sort_order")
