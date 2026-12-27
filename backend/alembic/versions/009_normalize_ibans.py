"""Normalize IBANs in accounts + transactions (uppercase, strip whitespace)

Revision ID: 009
Revises: 008
Create Date: 2026-06-01

Idempotent: UPPER + REPLACE-strip yields the same value for rows already
normalized, so a second run is a no-op. Item 2.4.

Conflict detection: if normalization would lead to duplicate accounts.iban,
the migration fails explicitly. The operator must then clean up by hand first.
"""
from __future__ import annotations

from alembic import op

revision: str = "009"
down_revision: str | None = "008"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    conn = op.get_bind()

    # Detect duplicate IBANs that would result from normalization.
    duplicates = conn.exec_driver_sql(
        """
        SELECT UPPER(REPLACE(iban, ' ', '')) AS norm, COUNT(*) AS n
        FROM accounts
        WHERE iban IS NOT NULL
        GROUP BY norm
        HAVING n > 1
        """
    ).fetchall()
    if duplicates:
        details = ", ".join(f"{row[0]} (x{row[1]})" for row in duplicates)
        raise RuntimeError(
            f"IBAN normalization would create duplicate accounts.iban: {details}. "
            "Run scripts/normalize_ibans.py and resolve conflicts before migrating."
        )

    conn.exec_driver_sql(
        "UPDATE accounts SET iban = UPPER(REPLACE(iban, ' ', '')) "
        "WHERE iban IS NOT NULL AND iban != UPPER(REPLACE(iban, ' ', ''))"
    )
    conn.exec_driver_sql(
        "UPDATE transactions SET counterparty_iban = UPPER(REPLACE(counterparty_iban, ' ', '')) "
        "WHERE counterparty_iban IS NOT NULL "
        "AND counterparty_iban != UPPER(REPLACE(counterparty_iban, ' ', ''))"
    )


def downgrade() -> None:
    # No reversible downgrade — the historical formatting (lower case/spaces)
    # cannot be reconstructed.
    pass
