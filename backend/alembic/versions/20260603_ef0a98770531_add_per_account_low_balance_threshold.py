"""add per-account low_balance_threshold

Revision ID: ef0a98770531
Revises: 018
Create Date: 2026-06-03

"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "ef0a98770531"
down_revision: str | None = "018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("accounts") as batch_op:
        batch_op.add_column(
            sa.Column(
                "low_balance_threshold",
                sa.Float(),
                nullable=True,
                comment="Per-account low-balance alert drempel (EUR). NULL = globale instelling gebruiken.",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("accounts") as batch_op:
        batch_op.drop_column("low_balance_threshold")
