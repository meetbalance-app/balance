"""a session row knows the app-id it was made under

Revision ID: c3d5e7f9a1b2
Revises: a9c1e7f30d2b
Create Date: 2026-09-15

`enable_banking_sessions.app_id` (#1104). Changing ENABLE_BANKING_APP_ID leaves every existing
session standing, and the next sync speaks to all of them with the new key. Whether Enable
Banking binds a session to the application it was created under is its answer to give — but
until the row said which app-id made it, the code could not even tell that a mismatch had
happened, let alone warn or close.

Nullable, and backfilled with the app-id configured when this migration runs: every row that
exists was made under it, because the setting had no history before today. An install without a
configured app-id (a placeholder, or none) has no sessions to backfill and leaves the column null.

EXPAND-ONLY. One nullable column; old code never writes it and cannot fail against this schema.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op
from app.core.config import eb_app_id_configured, get_settings

# revision identifiers, used by Alembic.
revision: str = "c3d5e7f9a1b2"
down_revision: str | None = "a9c1e7f30d2b"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    with op.batch_alter_table("enable_banking_sessions") as batch_op:
        batch_op.add_column(sa.Column("app_id", sa.String(length=128), nullable=True))
    app_id = get_settings().ENABLE_BANKING_APP_ID
    if eb_app_id_configured(app_id):
        op.execute(
            sa.text("UPDATE enable_banking_sessions SET app_id = :app_id WHERE app_id IS NULL").bindparams(
                app_id=app_id
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("enable_banking_sessions") as batch_op:
        batch_op.drop_column("app_id")
