"""Drop the unused waitlist_signups.user_agent column (data minimisation).

Revision ID: waitlist_drop_user_agent
Revises: founding_surveys
Create Date: 2026-07-17
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "waitlist_drop_user_agent"
down_revision = "founding_surveys"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The waitlist endpoint stopped capturing user_agent (expand phase already shipped),
    # so the column is now unused and safe to drop. SQLite rebuilds the table via batch mode.
    with op.batch_alter_table("waitlist_signups") as batch_op:
        batch_op.drop_column("user_agent")  # balance:allow-contract user-agent no longer captured — data minimisation (2026-07-17)


def downgrade() -> None:
    with op.batch_alter_table("waitlist_signups") as batch_op:
        batch_op.add_column(sa.Column("user_agent", sa.String(length=255), nullable=True))
