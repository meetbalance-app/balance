"""activity_events — one row per thing that happened

Revision ID: a1f0c3e9b2d4
Revises: 8bda7471009d
Create Date: 2026-09-19

The owner's ruling of 19 September 2026: a real activity log, nothing silly in it, no access log.
"Activiteitenlogboek" used to show the last two hundred lines of the backend's journal, and
measured on this install 9,246 of the 9,344 lines a day were access-log noise. Nine kinds of
event, written where they happen (`app/services/activity_log.py`), read with four filters
(`endpoints/activity.py`), pruned nightly past thirty days. Access rows stay in `login_audit`
and are merged in at read time — one table per truth.

The event is a key the screen translates, never a sentence; the detail holds counts, file names
and patterns — never an amount, never a counterparty. See the model for the redaction line.
"""

from __future__ import annotations

import sqlalchemy as sa

from alembic import op

revision = "a1f0c3e9b2d4"
down_revision = "8bda7471009d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "activity_events",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("occurred_at", sa.DateTime(), nullable=False),
        sa.Column("kind", sa.String(length=16), nullable=False),
        sa.Column("event", sa.String(length=48), nullable=False),
        sa.Column("detail_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("failed", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_activity_events_occurred", "activity_events", ["occurred_at"])
    op.create_index("ix_activity_events_kind_occurred", "activity_events", ["kind", "occurred_at"])


def downgrade() -> None:
    op.drop_index("ix_activity_events_kind_occurred", table_name="activity_events")
    op.drop_index("ix_activity_events_occurred", table_name="activity_events")
    op.drop_table("activity_events")
