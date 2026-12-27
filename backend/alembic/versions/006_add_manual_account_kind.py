"""Add manual_account_kind to accounts

Revision ID: 006
Revises: 005
Create Date: 2026-06-01
"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "006"
down_revision: str | None = "005"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column(
        "accounts",
        sa.Column("manual_account_kind", sa.String(length=20), nullable=True),
    )

    accounts = sa.table(
        "accounts",
        sa.column("name", sa.String()),
        sa.column("is_manual", sa.Boolean()),
        sa.column("manual_account_kind", sa.String()),
    )

    is_checking_name = sa.or_(
        sa.func.lower(accounts.c.name).like("%betaal%"),
        sa.func.lower(accounts.c.name).like("%checking%"),
    )

    op.execute(
        accounts.update()
        .where(
            sa.and_(
                accounts.c.manual_account_kind.is_(None),
                accounts.c.is_manual.is_(True),
            )
        )
        .values(
            manual_account_kind=sa.case(
                (is_checking_name, "checking"),
                else_="savings",
            )
        )
    )


def downgrade() -> None:
    op.drop_column("accounts", "manual_account_kind")
