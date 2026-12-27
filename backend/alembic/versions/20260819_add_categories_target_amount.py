"""add categories.target_amount

Revision ID: e2b6f04a91c7
Revises: d1a7c3f28b40
Create Date: 2026-08-19

What an envelope should HOLD by month end, as opposed to what gets PUT IN (#408). The two questions
only come apart where money carries over, which is why `monthly_budget` passed for a target until
rollover categories existed.

Its own column rather than reusing `monthly_budget`, for two reasons that are both defects rather
than preferences: that column is silently zeroed when a category is reparented, so a user-typed
target would vanish without a warning; and it doubles as the envelope-existence gate
(`monthly_budget > 0`), which would make a target of ZERO — a real setting, meaning "this should
hold nothing" — unrepresentable.

Additive and NOT backfilled. NULL means no target is set, and the trailing-median suggestion applies
exactly as before, so an install that never sets one sees no change.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "e2b6f04a91c7"
down_revision = "d1a7c3f28b40"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("categories", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "target_amount",
                sa.Float(),
                nullable=True,
                comment="What this envelope should HOLD by the end of the month, in EUR -- a "
                "different question from `monthly_budget`, which is what gets PUT IN. They diverge "
                "the moment a category rolls over: a target of 600 means top it up to 600, while a "
                "monthly_budget of 600 adds 600 on top of whatever carried in. NULL means no target "
                "and the trailing-median suggestion applies as before. Not settable on a "
                "subcategory, which has no envelope to fill (#408).",
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("categories", schema=None) as batch_op:
        batch_op.drop_column("target_amount")
