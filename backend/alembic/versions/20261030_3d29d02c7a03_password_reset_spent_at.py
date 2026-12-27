"""auth_password_reset_tokens.spent_at — a link that was spent, apart from one that was ended

Revision ID: 3d29d02c7a03
Revises: 3cf64308e8ee
Create Date: 2026-10-30

#2628. A spent `full` reset link resets 2FA, and its own token then opens the setup it leaves for
an hour where setup asks a setup token. `ended_at` cannot tell which links were spent: a revoke, a
newer link, a 2FA reset on the host, a new password or signing out everywhere end a link as well,
and none of those may open setup.

WHAT IT ADDS. `auth_password_reset_tokens.spent_at` (DATETIME, nullable, naive UTC like
`ended_at`), written only by a successful spend (`password_reset_service.spend`). The setup grant
reads it (`password_reset_service.opens_setup`). No backfill: a link spent before this revision
stays NULL and opens nothing, which is the safe reading.

NO `batch_alter_table`: `op.add_column` is a plain ALTER TABLE in SQLite and PostgreSQL.
`downgrade()` uses SQLite's own DROP COLUMN.

EXPAND-ONLY. One nullable column. The previous code never names it, so a code-only rollback runs as
before, and its setup asks the setup token after a reset as it did.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "3d29d02c7a03"
down_revision: str | None = "3cf64308e8ee"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.add_column("auth_password_reset_tokens", sa.Column("spent_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column("auth_password_reset_tokens", "spent_at")  # balance:allow-contract: the downgrade of this revision's own column
