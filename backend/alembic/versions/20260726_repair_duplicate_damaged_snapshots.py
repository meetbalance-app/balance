"""repair balance snapshots damaged by a soft-merged duplicate

Revision ID: f7b2c05d9e14
Revises: c4e1a90f27b6
Create Date: 2026-07-26

Runs the audit-52 correction pass once per install, so a self-hoster never has to know a
repair script exists.

THE DAMAGE

``backfill_account_balance_snapshots`` reconstructs history backwards from the account's
current balance::

    balance(D-1) = balance(D) - (amounts booked on D)

Its transaction query did not exclude soft-merged duplicates until #255. A duplicate keeps
its ``amount`` — merging only sets ``duplicate_of_id`` — so the amount was subtracted twice,
and because the walk is cumulative **every snapshot dated before the duplicate's booking
date** is off by it. The filter stops new damage; it cannot repair stored rows, because the
backfill never overwrites an existing snapshot. Hence this pass.

WHY A MIGRATION AND NOT A STARTUP HOOK

``alembic_version`` is the only per-install ledger this app has: a migration records that it
ran and is never asked again. A startup hook would re-derive "is there work?" on every boot,
which for this pass means repeating the whole backwards walk to conclude there is nothing to
do. Failure visibility decides it: a failing migration aborts ``apply_update.sh`` at its
``migrate`` stage and rolls back to the pre-update snapshot, whereas a failing startup hook
logs one warning and boots looking healthy. For a correction that rewrites money, loud is
the requirement.

WHAT IT WILL NOT TOUCH

The correction only rewrites rows the backwards walk itself wrote — ``DATE(created_at) >
snapshot_date``. A snapshot observed on its own day holds the balance the BANK reported, and
replacing that with a reconstruction would swap a fact for an inference wherever the ledger
does not fully explain the movement (interest, fees, bank corrections, manual adjustments).
The guard lives in ``scripts.fix_balance_snapshots.is_reconstructed`` with the full
reasoning, including why it must not be widened later.

Expand-only: a pure data UPDATE, no schema change. Idempotent — the walk is deterministic,
so a second run finds every row already correct. On an install that never merged a
duplicate it touches nothing, which is the common case.

Preview it on a live database, or widen the window, with:

    cd /opt/balance/backend && uv run python -m scripts.fix_balance_snapshots --days 180
"""

from __future__ import annotations

import logging
from datetime import timedelta

import sqlalchemy as sa

from alembic import op
from app.core.timezone import today_local
from scripts.fix_balance_snapshots import (
    DEFAULT_DAYS,
    StoredSnapshot,
    as_date,
    as_datetime,
    corrections_for_account,
)

# revision identifiers, used by Alembic.
revision = "f7b2c05d9e14"
down_revision = "c4e1a90f27b6"
branch_labels = None
depends_on = None

logger = logging.getLogger("alembic.runtime.migration")


def upgrade() -> None:
    conn = op.get_bind()
    today = today_local()
    start = today - timedelta(days=DEFAULT_DAYS)

    affected = [
        row[0]
        for row in conn.execute(
            sa.text(
                "SELECT DISTINCT account_id FROM transactions "
                "WHERE duplicate_of_id IS NOT NULL AND booking_date > :start"
            ),
            {"start": start.isoformat()},
        ).fetchall()
    ]

    # Say so either way. A correction that rewrites balances must never be the kind of step
    # that leaves no trace of having considered the question.
    if not affected:
        logger.info(
            "Balance-snapshot repair (audit-52): no soft-merged duplicates in the last "
            "%d days — nothing to repair.",
            DEFAULT_DAYS,
        )
        return

    total_rows = 0
    total_drift = 0.0
    total_protected = 0

    for account_id in affected:
        account = conn.execute(
            sa.text("SELECT balance, name FROM accounts WHERE id = :id"),
            {"id": account_id},
        ).fetchone()
        if account is None:
            continue
        current_balance = float(account[0] or 0.0)
        account_name = account[1] or account_id

        day_deltas: dict[object, float] = {}
        tx_rows = conn.execute(
            sa.text(
                "SELECT booking_date, amount FROM transactions "
                "WHERE account_id = :id AND booking_date > :start AND duplicate_of_id IS NULL"
            ),
            {"id": account_id, "start": start.isoformat()},
        ).fetchall()
        for booking_date, amount in tx_rows:
            booked = as_date(booking_date)
            if booked is None:
                continue
            day_deltas[booked] = day_deltas.get(booked, 0.0) + float(amount or 0.0)

        stored: list[StoredSnapshot] = []
        for snap_id, snap_date, balance, created_at in conn.execute(
            sa.text(
                "SELECT id, snapshot_date, balance, created_at FROM account_balance_snapshots "
                "WHERE account_id = :id AND snapshot_date >= :start"
            ),
            {"id": account_id, "start": start.isoformat()},
        ).fetchall():
            dated = as_date(snap_date)
            if dated is None:
                continue
            stored.append(
                StoredSnapshot(
                    id=int(snap_id),
                    snapshot_date=dated,
                    balance=float(balance or 0.0),
                    created_at=as_datetime(created_at),
                )
            )

        corrections = corrections_for_account(
            current_balance=current_balance,
            today=today,
            start=start,
            day_deltas=day_deltas,
            stored=stored,
        )
        # What the guard held back, so an unexpectedly large number is visible in the
        # upgrade log rather than absorbed in silence.
        widened = corrections_for_account(
            current_balance=current_balance,
            today=today,
            start=start,
            day_deltas=day_deltas,
            stored=stored,
            include_observed=True,
        )
        total_protected += len(widened) - len(corrections)

        for correction in corrections:
            conn.execute(
                sa.text("UPDATE account_balance_snapshots SET balance = :b WHERE id = :id"),
                {"b": correction.new_balance, "id": correction.snapshot_id},
            )

        if corrections:
            drift = sum(abs(c.drift) for c in corrections)
            total_rows += len(corrections)
            total_drift += drift
            logger.info(
                "Balance-snapshot repair (audit-52): %s — %d snapshot(s) corrected, "
                "total drift %.2f, largest %.2f.",
                account_name,
                len(corrections),
                drift,
                max(abs(c.drift) for c in corrections),
            )

    if total_rows:
        logger.info(
            "Balance-snapshot repair (audit-52): %d snapshot(s) across %d account(s), "
            "total drift %.2f.",
            total_rows,
            len(affected),
            total_drift,
        )
    else:
        logger.info(
            "Balance-snapshot repair (audit-52): %d account(s) carry a soft-merged duplicate "
            "but every stored snapshot already matches the corrected reconstruction.",
            len(affected),
        )

    if total_protected:
        logger.info(
            "Balance-snapshot repair (audit-52): %d differing snapshot(s) left untouched — "
            "observed on their own day, so the bank's figure wins over the reconstruction.",
            total_protected,
        )


def downgrade() -> None:
    """Intentionally a no-op.

    The rows this rewrote were wrong: they double-counted a transaction the user had already
    merged away. Restoring them would mean storing the pre-migration values purely to be able
    to put a known-incorrect balance history back, which is a table and a failure mode for no
    benefit. The corrected values are derived — the current balance and the transaction
    ledger are both untouched, so re-running ``upgrade`` reproduces this state exactly.
    """
