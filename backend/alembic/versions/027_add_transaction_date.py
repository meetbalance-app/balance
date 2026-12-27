"""Add transaction_date column to transactions.

transaction_date is the actual moment-of-payment date from the bank
(can be a weekend); booking_date is always a weekday (bank clearing).
Use transaction_date for spending-pulse / heatmap views.

Existing rows are backfilled from raw_payload['transaction_date'] where present.

Revision ID: 027
Revises: 026
Create Date: 2026-06-04
"""

from __future__ import annotations

import json

import sqlalchemy as sa

from alembic import op

revision: str = "027"
down_revision: str | None = "026"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    with op.batch_alter_table("transactions") as batch_op:
        batch_op.add_column(
            sa.Column("transaction_date", sa.Date(), nullable=True)
        )

    # Backfill from raw_payload for existing rows
    conn = op.get_bind()
    rows = conn.execute(
        sa.text("SELECT id, raw_payload FROM transactions WHERE raw_payload IS NOT NULL")
    ).fetchall()

    updates: list[tuple[str, str]] = []
    for row_id, raw_payload_json in rows:
        try:
            payload = json.loads(raw_payload_json) if isinstance(raw_payload_json, str) else raw_payload_json
            txn_date = payload.get("transaction_date") if isinstance(payload, dict) else None
            if txn_date and isinstance(txn_date, str) and len(txn_date) >= 10:
                updates.append((txn_date[:10], row_id))
        except Exception:  # noqa: S112 — intentional best-effort skip
            continue

    if updates:
        conn.execute(
            sa.text("UPDATE transactions SET transaction_date = :d WHERE id = :id"),
            [{"d": d, "id": i} for d, i in updates],
        )


def downgrade() -> None:
    with op.batch_alter_table("transactions") as batch_op:
        batch_op.drop_column("transaction_date")
