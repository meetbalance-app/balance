"""backfill bea card-terminal merchant names

Revision ID: a72d8a128112
Revises: 579732738628
Create Date: 2026-06-27 15:56:09.316836

`refine_counterparty_name` now also extracts the merchant from a BEA/GEA card-terminal
line ("BEA, Apple Pay | <merchant>,PAS… | NR:…"). The earlier name backfill (579732738628)
ran before that, so installs already past it still show the raw "BEA, …" string as the
counterparty for hundreds/thousands of card payments. This re-applies the (now BEA-aware)
derivation to every row so existing installs get clean merchant names on `alembic upgrade
head`. Idempotent — already-clean names are left unchanged; only the ``,PAS<digits>``
card lines and remaining SEPA tags are rewritten.
"""
from __future__ import annotations

import json

import sqlalchemy as sa

from alembic import op
from app.services.sepa_remittance import refine_counterparty_name

revision: str = "a72d8a128112"
down_revision: str | None = "579732738628"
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
    # Data-only normalisation; the original raw card-terminal names are not restored.
    pass
