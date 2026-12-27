"""A soft-merged duplicate must not shift the reconstructed balance history (#164).

`backfill_account_balance_snapshots` walks backwards from the account's CURRENT balance:

    balance(D-1) = balance(D) - (amounts booked on D)

A soft-merged duplicate keeps its `amount` — the merge only sets `duplicate_of_id`
(`api/v1/endpoints/transactions.py`) — so if the backfill's transaction query does not
exclude it, that amount is subtracted once too often. Because the walk is cumulative the
damage is not one day: **every snapshot dated before the duplicate's booking date is off
by the duplicate's amount**.

It is also sticky. The backfill never overwrites an existing snapshot, so re-running it
does not repair a history that was written wrong. That is why this test exists rather
than a note in a backlog: the window in which a fix is cheap closes the moment real
installs accumulate snapshots.

The sibling half of this finding — `GET /dashboard/daily-spend` — already excludes
duplicates (`api/v1/endpoints/dashboard.py`). This asserts the backfill does too.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import now_utc, today_local
from app.models.account import Account
from app.models.account_balance_snapshot import AccountBalanceSnapshot
from app.models.transaction import Transaction
from app.services.sync_service import backfill_account_balance_snapshots


async def _snapshots(session: AsyncSession, account_id: str) -> dict[date, float]:
    rows = await session.execute(
        select(AccountBalanceSnapshot.snapshot_date, AccountBalanceSnapshot.balance).where(
            AccountBalanceSnapshot.account_id == account_id
        )
    )
    return dict(rows.all())


@pytest.mark.asyncio
async def test_soft_merged_duplicate_does_not_shift_reconstructed_history(
    db_session: AsyncSession,
) -> None:
    """The duplicate's amount must be counted once, not twice.

    Two identical -40.00 rows five days ago, one of them soft-merged into the other.
    The bank's current balance already reflects a single -40.00, so the reconstruction
    must show 100.00 before that day — not 140.00.
    """
    today = today_local()
    booked = today - timedelta(days=5)

    db_session.add(
        Account(
            id="dup_a",
            iban="NL91TEST0000000091",
            name="Duplicate history",
            balance=60.0,
            currency="EUR",
            is_active=True,
        )
    )
    # The kept row and its soft-merged twin. Same amount, same day — the shape the
    # duplicate-suspects detector produces.
    db_session.add(
        Transaction(
            id="dup_keep",
            account_id="dup_a",
            booking_date=booked,
            amount=-40.0,
            currency="EUR",
        )
    )
    db_session.add(
        Transaction(
            id="dup_hidden",
            account_id="dup_a",
            booking_date=booked,
            amount=-40.0,
            currency="EUR",
            duplicate_of_id="dup_keep",
        )
    )
    await db_session.flush()

    await backfill_account_balance_snapshots(db_session, account_ids=["dup_a"], days=10)
    await db_session.flush()

    snapshots = await _snapshots(db_session, "dup_a")

    # On and after the booking day the balance is the bank's own figure.
    assert snapshots[today] == pytest.approx(60.0)
    assert snapshots[booked] == pytest.approx(60.0)

    # The day BEFORE it, the single -40.00 is added back exactly once.
    assert snapshots[booked - timedelta(days=1)] == pytest.approx(100.0), (
        "the soft-merged duplicate was subtracted a second time — the reconstruction "
        "reads 140.00 instead of 100.00"
    )

    # And the error would be cumulative, so assert the whole tail, not just the edge.
    for extra in range(2, 6):
        day = booked - timedelta(days=extra)
        assert snapshots[day] == pytest.approx(100.0), (
            f"snapshot {day} is off too — the walk is cumulative, so every day before "
            f"the duplicate carries the same error"
        )


@pytest.mark.asyncio
async def test_a_genuine_second_transaction_still_counts_twice(
    db_session: AsyncSession,
) -> None:
    """The guard against over-correcting: only `duplicate_of_id` rows are excluded.

    Same shape as above but the twin is NOT marked as a duplicate, so both are real and
    both must be subtracted. Without this, a fix that filtered too broadly would look
    correct to the test above while quietly losing real money from the history.
    """
    today = today_local()
    booked = today - timedelta(days=5)

    db_session.add(
        Account(
            id="real_a",
            iban="NL92TEST0000000092",
            name="Two real debits",
            balance=20.0,
            currency="EUR",
            is_active=True,
        )
    )
    db_session.add(
        Transaction(
            id="real_1", account_id="real_a", booking_date=booked, amount=-40.0, currency="EUR"
        )
    )
    db_session.add(
        Transaction(
            id="real_2", account_id="real_a", booking_date=booked, amount=-40.0, currency="EUR"
        )
    )
    await db_session.flush()

    await backfill_account_balance_snapshots(db_session, account_ids=["real_a"], days=10)
    await db_session.flush()

    snapshots = await _snapshots(db_session, "real_a")
    assert snapshots[booked - timedelta(days=1)] == pytest.approx(100.0), (
        "both debits are genuine, so both must be added back"
    )


@pytest.mark.asyncio
async def test_correction_pass_repairs_history_already_written(
    db_session: AsyncSession,
) -> None:
    """The filter stops new damage; this proves the one-off pass heals the old.

    The backfill never overwrites an existing snapshot, so a history written before the
    fix stays wrong forever without a correction pass. This sets up exactly that state —
    snapshots that counted the duplicate twice — and asserts `fix_balance_snapshots`
    rewrites them to the corrected reconstruction.

    Independent of the STOP-area patch: the damaged rows are written directly, so this
    passes today and keeps passing after.
    """
    from scripts.fix_balance_snapshots import fix_balance_snapshots

    today = today_local()
    booked = today - timedelta(days=3)

    db_session.add(
        Account(
            id="heal_a",
            iban="NL93TEST0000000093",
            name="Damaged history",
            balance=60.0,
            currency="EUR",
            is_active=True,
        )
    )
    db_session.add(
        Transaction(
            id="heal_keep", account_id="heal_a", booking_date=booked, amount=-40.0, currency="EUR"
        )
    )
    db_session.add(
        Transaction(
            id="heal_hidden",
            account_id="heal_a",
            booking_date=booked,
            amount=-40.0,
            currency="EUR",
            duplicate_of_id="heal_keep",
        )
    )
    # The damaged state: the duplicate was subtracted twice, so every day before the
    # booking date reads 140.00 where it should read 100.00. The pass only rewrites rows
    # written after the day they describe (its provenance guard), so the stamp is set here
    # from the same clock as `today` rather than left to SQLite's own CURRENT_TIMESTAMP.
    stamped = now_utc()
    for offset in range(0, 8):
        day = today - timedelta(days=offset)
        db_session.add(
            AccountBalanceSnapshot(
                account_id="heal_a",
                snapshot_date=day,
                balance=60.0 if day >= booked else 140.0,
                created_at=stamped,
            )
        )
    await db_session.flush()

    summary = await fix_balance_snapshots(db_session, apply=True, days=10, log=lambda _m: None)
    await db_session.flush()

    assert summary["rows_changed"] > 0, "the pass found nothing to repair"

    healed = await _snapshots(db_session, "heal_a")
    assert healed[today] == pytest.approx(60.0), "the current balance is authoritative — untouched"
    assert healed[booked] == pytest.approx(60.0)
    for offset in range(1, 5):
        day = booked - timedelta(days=offset)
        assert healed[day] == pytest.approx(100.0), f"snapshot {day} was not repaired"

    # Idempotent: a second run finds nothing.
    again = await fix_balance_snapshots(db_session, apply=True, days=10, log=lambda _m: None)
    assert again["rows_changed"] == 0, "re-running changed rows again — the pass is not idempotent"


@pytest.mark.asyncio
async def test_correction_pass_counts_a_row_the_reader_hid_on_a_linked_account(
    db_session: AsyncSession,
) -> None:
    """The pass walks the rows the backfill walks (`moved_its_balance`, #1345; #1566).

    A row the reader hid as its own survivor on a LINKED account is still inside the bank's
    balance, so a history that counts it is right and must be left alone. With `duplicate_of_id IS
    NULL` as its filter the pass walked the row out and, with --apply, rewrote every reconstructed
    day before it to a figure the bank never had: 60.00 where 100.00 is right.
    """
    from scripts.fix_balance_snapshots import fix_balance_snapshots

    today = today_local()
    booked = today - timedelta(days=3)

    db_session.add(
        Account(
            id="hid_a",
            iban="NL94TEST0000000094",
            name="Linked, one row hidden",
            balance=60.0,
            currency="EUR",
            is_active=True,
        )
    )
    db_session.add(
        Transaction(
            id="hid_row",
            account_id="hid_a",
            booking_date=booked,
            amount=-40.0,
            currency="EUR",
            duplicate_of_id="hid_row",  # hidden by the reader: its own survivor (#1234)
        )
    )
    stamped = now_utc()
    for offset in range(0, 8):
        day = today - timedelta(days=offset)
        db_session.add(
            AccountBalanceSnapshot(
                account_id="hid_a",
                snapshot_date=day,
                balance=60.0 if day >= booked else 100.0,
                created_at=stamped,
            )
        )
    await db_session.flush()

    summary = await fix_balance_snapshots(db_session, apply=True, days=10, log=lambda _m: None)
    await db_session.flush()

    assert summary["rows_changed"] == 0, "a history the bank's balance explains was rewritten"
    history = await _snapshots(db_session, "hid_a")
    for offset in range(1, 5):
        day = booked - timedelta(days=offset)
        assert history[day] == pytest.approx(100.0), f"snapshot {day} was rewritten"
