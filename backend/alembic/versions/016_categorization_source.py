"""Add transactions.categorization_source

Revision ID: 016
Revises: 51e93baa61da
Create Date: 2026-06-03

"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = "016"
down_revision: str = "51e93baa61da"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("transactions") as batch_op:
        batch_op.add_column(
            sa.Column(
                "categorization_source",
                sa.String(32),
                nullable=True,
                comment="Bron van de categorisatie: rule/memory/dictionary/ml/manual/ob_hint",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("transactions") as batch_op:
        batch_op.drop_column("categorization_source")
