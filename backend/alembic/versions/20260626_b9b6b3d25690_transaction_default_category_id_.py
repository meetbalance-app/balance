"""transaction default_category_id + categorization_confidence

Adds two columns to transactions:
- default_category_id: the engine's auto-assigned category, frozen once the user
  manually overrides, so an override is reversible ("reset to default").
- categorization_confidence: confidence of the auto-categorisation (for a per-row
  confidence indicator).

Backfills default_category_id = category_id for existing NON-manual rows (their
current category is the auto one). Manual rows can't recover their lost auto value
and stay NULL (no reset target — acceptable for pre-existing overrides).

Revision ID: b9b6b3d25690
Revises: d7fc455d329a
Create Date: 2026-06-26 14:00:46.859743

"""
from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision: str = 'b9b6b3d25690'
down_revision: str | None = 'd7fc455d329a'
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    with op.batch_alter_table("transactions") as batch:
        batch.add_column(sa.Column("default_category_id", sa.String(), nullable=True))
        batch.add_column(sa.Column("categorization_confidence", sa.Float(), nullable=True))
    op.execute(
        "UPDATE transactions SET default_category_id = category_id "
        "WHERE is_manual_override = 0 AND category_id IS NOT NULL"
    )


def downgrade() -> None:
    with op.batch_alter_table("transactions") as batch:
        batch.drop_column("categorization_confidence")
        batch.drop_column("default_category_id")
