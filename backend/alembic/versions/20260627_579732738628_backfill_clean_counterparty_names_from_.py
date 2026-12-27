"""backfill clean counterparty names from sepa remittance

Revision ID: 579732738628
Revises: ac35b27a0af9
Create Date: 2026-06-27 15:41:56.790985

#9 makes the sync derive clean counterparty names (un-truncated structured ``Naam:``;
the ``via <payment rail>`` tag stripped). This one-time data migration applies the same
derivation to rows that were stored BEFORE #9, so an existing install with transaction
history gets the clean names automatically on ``alembic upgrade head`` — not only on a
future re-sync. Idempotent: re-running on already-clean names changes nothing.

Imports only the pure ``refine_counterparty_name`` helper (regex-only, no DB/app deps).
Runs after the FTS-trigger fix (ac35b27a0af9), so the per-row UPDATEs index cleanly.
"""
from __future__ import annotations

import json

import sqlalchemy as sa

from alembic import op
from app.services.sepa_remittance import refine_counterparty_name

revision: str = "579732738628"
down_revision: str | None = "ac35b27a0af9"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    conn = op.get_bind()
    rows = conn.execute(
        sa.text("SELECT id, counterparty_name, description, raw_payload FROM transactions")
    ).fetchall()

    updates: list[dict[str, str]] = []
    for row in rows:
        old = row.counterparty_name
        remittance = None
        if row.raw_payload:
            try:
                payload = json.loads(row.raw_payload) if isinstance(row.raw_payload, str) else row.raw_payload
                remittance = (payload or {}).get("remittance_information")
            except (json.JSONDecodeError, TypeError):
                remittance = None
        new = refine_counterparty_name(old, remittance, row.description)
        if new and new != old:
            updates.append({"new": new, "id": row.id})

    if updates:
        conn.execute(
            sa.text("UPDATE transactions SET counterparty_name = :new WHERE id = :id"),
            updates,
        )


def downgrade() -> None:
    # Data-only normalisation; the original (truncated/tagged) names are not restored.
    pass
