"""
Repair balance-history snapshots that counted a soft-merged duplicate (#164).

WHY A SCRIPT AND NOT JUST THE FILTER

``backfill_account_balance_snapshots`` reconstructs history backwards from each
account's CURRENT balance::

    balance(D-1) = balance(D) - (amounts booked on D)

Until the accompanying patch, its transaction query did not exclude soft-merged
duplicates. A duplicate keeps its ``amount`` — the merge only sets ``duplicate_of_id`` —
so that amount was subtracted a second time, and because the walk is cumulative **every
snapshot dated before the duplicate's booking date** is off by it.

The filter stops new damage. It cannot repair what is already stored, because the
backfill never overwrites an existing snapshot (``if day not in existing_dates``). Hence
this one-off pass.

WHAT IT DOES

For each account, it recomputes what every stored snapshot in the affected window SHOULD
be — the same backwards walk as the sync's backfill, over the rows
``duplicate_pairs.moved_its_balance`` keeps (a merged copy is out; a row the reader hid on a
linked account is in, because the bank's balance still holds it: #1345, and here since #1566) —
and rewrites only the rows that differ AND are safe to rewrite (see the provenance guard below).
The current balance is authoritative and untouched: it comes from the bank.

Only accounts that actually have a soft-merged duplicate are considered, so on an install
that never merged anything this is a no-op that touches nothing.

The same pass runs automatically once per install, as a data migration
(``20260726_repair_duplicate_damaged_snapshots``). This script stays for the case the
migration deliberately does not cover: a window wider than the default via ``--days``.
The normal user never needs to run it.

THE PROVENANCE GUARD — READ BEFORE WIDENING IT

``account_balance_snapshots`` has no column saying where a row came from, and two write
paths produce byte-identical rows:

* ``sync_service`` writes TODAY's row from the balance the bank reported — an
  **observation**, a fact;
* ``backfill_account_balance_snapshots`` fills gaps by walking backwards — an
  **inference**.

This pass replaces a stored balance with the inference. On a reconstructed row that is a
repair. On an OBSERVED row it would overwrite a fact with a guess, and the two legitimately
disagree whenever the ledger does not fully explain the balance change: interest or fees
booked outside the transaction feed, bank corrections, a manual balance adjustment,
transactions deleted or re-synced after the snapshot was taken. In every one of those cases
the bank's figure is right and the reconstruction is wrong.

So a row is only rewritten when ``DATE(created_at) > snapshot_date`` — written strictly
after the day it describes, which only the backwards walk does. Rows written on their own
day (an observation), rows with an impossible or missing ``created_at``, are left alone.

This under-corrects on purpose. A damaged row with an unreadable ``created_at`` stays
damaged, and that is the trade we want: with money, silently keeping a wrong number is
recoverable — the operator can still run this script — while silently overwriting a right
one is not. **Do not widen this guard to "rewrite everything that differs" because a
support case turned up a row it skipped.** Widening it re-introduces exactly the failure it
exists to prevent, and the damage is invisible: the result still looks like a plausible
balance history. ``--include-observed`` exists for an operator who has established, for one
specific install, that the ledger does explain every movement.

SAFETY

Dry-run by default, printing every row it would change with its before and after. It
never commits without ``--apply``. Rewriting is idempotent: a second run finds nothing.

No backup is taken, by the same reasoning as the recolour pass — a snapshot is *derived*
data reconstructed from the current balance and the transaction ledger, both of which are
untouched. If a run went wrong, re-running after fixing the input repairs it.

Usage:
  cd /opt/balance/backend
  uv run python -m scripts.fix_balance_snapshots           # dry-run (default)
  uv run python -m scripts.fix_balance_snapshots --apply   # write the corrections
  uv run python -m scripts.fix_balance_snapshots --days 180   # widen the window
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal
from app.core.timezone import today_local
from app.models.account import Account
from app.models.account_balance_snapshot import AccountBalanceSnapshot
from app.models.transaction import Transaction
from app.services.duplicate_pairs import moved_its_balance

# Snapshots are compared as money. Anything at or below this is float noise from the
# repeated subtraction, not a real correction (money is Float by design — ADR-0003).
EPSILON = 0.005

DEFAULT_DAYS = 90


@dataclass(frozen=True)
class StoredSnapshot:
    """One stored row, reduced to what the walk needs. Plain data, no ORM."""

    id: int
    snapshot_date: date
    balance: float
    created_at: datetime | None


@dataclass(frozen=True)
class Correction:
    """A row the walk says is wrong, and what it should read instead."""

    snapshot_id: int
    snapshot_date: date
    old_balance: float
    new_balance: float

    @property
    def drift(self) -> float:
        return self.new_balance - self.old_balance


def as_date(value: object) -> date | None:
    """Coerce a ``snapshot_date`` to ``date``, whichever driver produced it.

    The ORM path hands back a real ``date``; the migration reads the same column over a raw
    connection, where SQLite returns the stored ISO string. Both callers go through here so
    the guard below never has to care which one it got.
    """
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value:
        try:
            return date.fromisoformat(value[:10])
        except ValueError:
            return None
    return None


def as_datetime(value: object) -> datetime | None:
    """Coerce a ``created_at`` to ``datetime``. Unparseable becomes ``None``.

    ``None`` is the safe answer: :func:`is_reconstructed` treats it as not-reconstructed, so
    a row whose provenance we cannot read is left alone rather than rewritten.
    """
    if isinstance(value, datetime):
        return value
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    return None


def is_reconstructed(row: StoredSnapshot) -> bool:
    """Was this row written by the backwards walk rather than observed on its own day?

    The only available signal is that the walk writes rows dated in the past, so its
    ``created_at`` falls strictly after ``snapshot_date``. Everything else — same-day
    (an observation), missing, or impossibly early — is treated as not-reconstructed and
    therefore untouchable. See the module docstring for why this errs toward skipping.

    ``created_at`` is a UTC ``CURRENT_TIMESTAMP`` while ``snapshot_date`` is an
    Amsterdam-local date, so the two disagree by an hour or two around midnight. That skew
    can only pull a row out of the "reconstructed" set, never into it: a row written just
    after local midnight reads as created *before* its own date. Under-correcting again.
    """
    return row.created_at is not None and row.created_at.date() > row.snapshot_date


def corrections_for_account(
    *,
    current_balance: float,
    today: date,
    start: date,
    day_deltas: Mapping[date, float],
    stored: Sequence[StoredSnapshot],
    include_observed: bool = False,
) -> list[Correction]:
    """The whole decision, as a pure function — no session, no I/O, no clock.

    Both callers use this: the async script below, and the data migration that runs it
    once per install over a sync connection. Keeping the walk and the guard in one place is
    the point; a second implementation would drift from this one exactly where it matters.
    """
    by_date = {row.snapshot_date: row for row in stored}
    corrections: list[Correction] = []

    balance = current_balance
    day = today
    while day >= start:
        row = by_date.get(day)
        # The walk continues either way — the guard decides only whether we WRITE.
        if (
            row is not None
            and abs(row.balance - balance) > EPSILON
            and (include_observed or is_reconstructed(row))
        ):
            corrections.append(
                Correction(
                    snapshot_id=row.id,
                    snapshot_date=day,
                    old_balance=row.balance,
                    new_balance=balance,
                )
            )
        balance -= day_deltas.get(day, 0.0)
        day -= timedelta(days=1)

    return corrections


async def fix_balance_snapshots(
    session: AsyncSession,
    *,
    apply: bool,
    days: int = DEFAULT_DAYS,
    include_observed: bool = False,
    log: Callable[[str], None] = print,
) -> dict[str, object]:
    """Core logic (session injected for testing). Never commits on a dry-run."""
    today = today_local()
    start = today - timedelta(days=days)

    # Only accounts that actually carry a soft-merged duplicate in the window can have a
    # damaged history. On an install that never merged, this returns nothing.
    affected = (
        (
            await session.execute(
                select(Transaction.account_id)
                .where(
                    Transaction.duplicate_of_id.is_not(None),
                    Transaction.booking_date > start,
                )
                .distinct()
            )
        )
        .scalars()
        .all()
    )

    if not affected:
        log(f"\nNo soft-merged duplicates booked in the last {days} days — nothing to repair.\n")
        return {"accounts": 0, "rows_changed": 0, "rows_protected": 0, "applied": False}

    accounts = (
        await session.execute(
            # An unmeasured balance is not an anchor to walk backwards from (#412) — the same
            # reasoning the sync applies before it backfills ninety days from one figure.
            select(Account.id, Account.balance, Account.name).where(
                Account.id.in_(affected),
                or_(
                    Account.balance_source.is_(None),
                    Account.balance_source != "absent",
                ),
            )
        )
    ).all()

    total_changed = 0
    total_protected = 0
    per_account: list[tuple[str, str, int, float]] = []

    for account_id, current_balance, account_name in accounts:
        # The corrected walk: the rows the sync's backfill walks (#1345). `duplicate_of_id IS
        # NULL` alone left out a row the reader hid on a linked account, which the bank's balance
        # still holds, and --apply rewrote every reconstructed day before it (#1566).
        tx_rows = await session.execute(
            select(Transaction.booking_date, Transaction.amount).where(
                Transaction.account_id == account_id,
                Transaction.booking_date > start,
                moved_its_balance(),
            )
        )
        day_deltas: dict[date, float] = {}
        for booking_date, amount in tx_rows.all():
            day_deltas[booking_date] = day_deltas.get(booking_date, 0.0) + (amount or 0.0)

        rows = (
            (
                await session.execute(
                    select(AccountBalanceSnapshot).where(
                        AccountBalanceSnapshot.account_id == account_id,
                        AccountBalanceSnapshot.snapshot_date >= start,
                    )
                )
            )
            .scalars()
            .all()
        )
        by_id = {row.id: row for row in rows}
        stored = [
            StoredSnapshot(
                id=row.id,
                snapshot_date=row.snapshot_date,
                balance=row.balance or 0.0,
                created_at=row.created_at,
            )
            for row in rows
        ]

        corrections = corrections_for_account(
            current_balance=current_balance or 0.0,
            today=today,
            start=start,
            day_deltas=day_deltas,
            stored=stored,
            include_observed=include_observed,
        )
        # How many differing rows the guard held back — reported so a suspiciously large
        # number is visible rather than silently absorbed.
        widened = corrections_for_account(
            current_balance=current_balance or 0.0,
            today=today,
            start=start,
            day_deltas=day_deltas,
            stored=stored,
            include_observed=True,
        )
        protected = len(widened) - len(corrections)
        total_protected += protected

        if corrections:
            log(f"  {account_name or account_id} ({account_id}) — {len(corrections)} snapshot(s):")
            for correction in corrections[:4]:  # a sample per account keeps the preview readable
                log(
                    f"    {correction.snapshot_date}  {correction.old_balance:>12,.2f} -> "
                    f"{correction.new_balance:>12,.2f}   ({correction.drift:+,.2f})"
                )
            if len(corrections) > 4:
                log(f"    … and {len(corrections) - 4} more")
            per_account.append(
                (
                    account_id,
                    account_name or "",
                    len(corrections),
                    max(abs(c.drift) for c in corrections),
                )
            )
            total_changed += len(corrections)

        if protected:
            log(
                f"    ({protected} differing row(s) left alone — observed on their own day, "
                f"not reconstructed)"
            )

        if apply:
            for correction in corrections:
                by_id[correction.snapshot_id].balance = correction.new_balance

    log("")
    if not total_changed:
        log("Every stored snapshot already matches the corrected reconstruction.\n")
    else:
        log(
            f"{len(per_account)} account(s) · {total_changed} snapshot(s) to correct · "
            f"largest single drift {max(w for *_, w in per_account):,.2f}\n"
        )

    if apply and total_changed:
        await session.commit()
        log("Applied.\n")
    elif total_changed:
        log("DRY RUN — nothing written. Re-run with --apply to write these corrections.\n")

    return {
        "accounts": len(per_account),
        "rows_changed": total_changed,
        "rows_protected": total_protected,
        "applied": apply and bool(total_changed),
    }


async def _main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="write the corrections (default is a dry-run preview)",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=DEFAULT_DAYS,
        help="how far back to check; must be at least as wide as the backfill window "
        f"(default {DEFAULT_DAYS})",
    )
    parser.add_argument(
        "--include-observed",
        action="store_true",
        help="also rewrite snapshots that were observed on their own day. UNSAFE unless you "
        "have established that the transaction ledger explains every balance movement on "
        "this install — see the provenance guard in this module's docstring.",
    )
    args = parser.parse_args()

    async with AsyncSessionLocal() as session:
        await fix_balance_snapshots(
            session,
            apply=args.apply,
            days=args.days,
            include_observed=args.include_observed,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
