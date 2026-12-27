"""transaction sepa mandate ref

Revision ID: d323fc53fa64
Revises: k1f2a3b4c5d6
Create Date: 2026-06-22 07:30:33.307829

Adds ``transactions.sepa_mandate_ref`` — the SEPA direct-debit mandate reference
("Machtiging") of a recurring direct debit, so a contract can be tracked across
payments. Backfills it from each row's stored ``raw_payload`` remittance text.
"""
from __future__ import annotations

import json
import re

import sqlalchemy as sa

from alembic import op

revision: str = 'd323fc53fa64'
down_revision: str | None = 'k1f2a3b4c5d6'
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

# Self-contained copy of the parser (migrations must not import app code, which can
# evolve). Mirrors recurring_expenses.extract_sepa_mandate_ref.
_MANDATE_REF_RE = re.compile(r"machtiging[:\s]*([A-Za-z0-9][A-Za-z0-9./-]{3,39})", re.IGNORECASE)


def _mandate_ref(raw_payload: object) -> str | None:
    if isinstance(raw_payload, str):
        try:
            raw_payload = json.loads(raw_payload)
        except (ValueError, TypeError):
            return None
    if not isinstance(raw_payload, dict):
        return None
    rem = raw_payload.get("remittance_information")
    text = " ".join(str(x) for x in rem) if isinstance(rem, list) else str(rem or "")
    match = _MANDATE_REF_RE.search(text)
    return match.group(1).strip() if match else None


def upgrade() -> None:
    with op.batch_alter_table("transactions") as batch:
        batch.add_column(sa.Column("sepa_mandate_ref", sa.String(), nullable=True))
    op.create_index(
        "ix_transactions_sepa_mandate_ref", "transactions", ["sepa_mandate_ref"]
    )

    # Backfill from existing raw_payload remittance text.
    conn = op.get_bind()
    rows = conn.execute(
        sa.text("SELECT id, raw_payload FROM transactions WHERE raw_payload IS NOT NULL")
    ).fetchall()
    for tid, payload in rows:
        ref = _mandate_ref(payload)
        if ref:
            conn.execute(
                sa.text("UPDATE transactions SET sepa_mandate_ref = :r WHERE id = :i"),
                {"r": ref, "i": tid},
            )


def downgrade() -> None:
    op.drop_index("ix_transactions_sepa_mandate_ref", table_name="transactions")
    with op.batch_alter_table("transactions") as batch:
        batch.drop_column("sepa_mandate_ref")
