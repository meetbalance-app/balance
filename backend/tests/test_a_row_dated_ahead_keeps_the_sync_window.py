"""A row dated ahead does not move the incremental sync window past days it never fetched (IMP-5).

`sync_all_accounts` starts each incremental run at `max(Transaction.booking_date) - 7 days` over EVERY
row of the account (sync_service.py, `latest_booking_result`), and `_resolve_transaction_window`
clamps a start after today to today. A row dated ahead is ordinary: the bank lists a scheduled
standing order (`SCHD`, stored as a booking, docs/enable-banking-api.md) or a hold dated ahead
(same_booking.py: "a hold dated ahead is still unbooked"), or the reader types an expected payment.
With one such row 14 days ahead, the run asks the bank for today only: the bookings between the last
sync and yesterday are never fetched.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from tests.test_sync_incremental_window import IBAN, _provider, _run, _txn


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("row_id", "payload"),
    [
        ("ref-standing-order", {"status": "SCHD"}),
        ("ref-hold-ahead", {"status": "HOLD"}),
        ("ref-booked-ahead", {"status": "BOOK"}),
        ("manual_rent_ahead", None),
        ("imp_misread_date", None),
    ],
    ids=["scheduled-bank-row", "hold-dated-ahead", "booked-row-dated-ahead", "hand-typed-row",
         "imported-row"],
)
async def test_a_row_dated_ahead_does_not_skip_the_days_since_the_last_sync(
    db_session: AsyncSession, row_id: str, payload: dict | None
) -> None:
    db_session.add(Account(id="acc-window", iban=IBAN, name="Rekening", balance=1.0, currency="EUR",
                           is_active=True, is_manual=False))
    last_sync_booking = today_local() - timedelta(days=10)
    latest = _txn("ref-latest", last_sync_booking)
    latest.raw_payload = {"status": "BOOK"}
    db_session.add(latest)
    ahead = _txn(row_id, today_local() + timedelta(days=14))
    ahead.raw_payload = payload
    db_session.add(ahead)
    await db_session.commit()
    provider, windows = _provider()

    await _run(db_session, provider)

    asked_from = windows[0][1]
    right = last_sync_booking - timedelta(days=7)
    assert asked_from == right, (
        f"the run asked the bank from {asked_from} (today is {today_local()}): the bookings from "
        f"{last_sync_booking} up to yesterday are never fetched (or a backfill was asked for); right is "
        f"from {right}: the newest booking the bank sent minus the 7-day overlap"
    )
