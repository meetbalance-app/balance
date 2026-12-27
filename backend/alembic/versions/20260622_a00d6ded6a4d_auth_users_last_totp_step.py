"""auth_users last_totp_step

Revision ID: a00d6ded6a4d
Revises: d323fc53fa64
Create Date: 2026-06-22 18:47:32.797542

"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a00d6ded6a4d'
down_revision: str | None = 'd323fc53fa64'
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    with op.batch_alter_table("auth_users") as batch_op:
        batch_op.add_column(sa.Column("last_totp_step", sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("auth_users") as batch_op:
        batch_op.drop_column("last_totp_step")
