"""A pattern is evidence, and a booking dated ahead is not evidence yet (#911).

`detect_recurring_expenses` bounded its window at one end only — `booking_date >= window_start`
with nothing above it — so a forward-dated row became the group's `last_tx` and two derived fields
read it as fact:

  * `is_active` is `(today - last_tx.booking_date).days <= 2 * median_interval`. With a last date in
    the future that difference is NEGATIVE, so the group reads as freshly paid on a payment nobody
    has made.
  * `next_expected_date` is `last_tx.booking_date + median_interval`, so it jumps a whole cadence.
    The forecast admits a bill only while `next_expected <= month_end` (`bill_still_due`, #1608),
    and safe-to-spend uses the same test for `upcoming_bills` — the total it SUBTRACTS from the
    buffer. A bill that jumps past month-end therefore leaves that total, and the card's own comment
    says what that means: a lower bill total is MORE room to spend.

WHY THE ROW IS ORDINARY, not a fixture contrivance. `sync_service` takes `booking_date` or falls
back to the provider's VALUE date when the booking date is absent, and `enable_banking` deliberately
does not send `date_to` (some providers shrink the window when it is present), so a pending entry
dated forward arrives and is stored. A statement import aimed at a synced account carries whatever
the file says. On a demo instance every subscription is booked on the 8th of the current month, so
before the 8th they are all future-dated at once.

THE SECOND TEST IS THE ONE THAT KEEPS THE BOUND HONEST: `today` is the CALLER's reference, not the
wall clock, so a report answering about a finished period must still see every row inside it.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
import time_machine
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.recurring_expenses import detect_recurring_expenses
from tests.test_engine import _account, _txn

REFERENCE = date(2026, 6, 3)
IBAN = "NL11FLIX0000000099"


async def _seed(db: AsyncSession, *, with_future: bool) -> None:
    acc = _account(1, "NL00TEST0000000099")
    db.add(acc)
    await db.flush()
    # Four settled monthly charges, the last on 10 May — three weeks before the reference.
    for i, month in enumerate([2, 3, 4, 5], start=1):
        db.add(
            _txn(
                f"rec{i}",
                acc.id,
                amount=-12.99,
                booking_date=date(2026, month, 10),
                counterparty_iban=IBAN,
                counterparty_name="Streaming BV",
            )
        )
    if with_future:
        # The June charge, already booked by the bank but not yet debited: 10 June, a week ahead.
        db.add(
            _txn(
                "rec_ahead",
                acc.id,
                amount=-12.99,
                booking_date=date(2026, 6, 10),
                counterparty_iban=IBAN,
                counterparty_name="Streaming BV",
            )
        )
    await db.flush()


@pytest.mark.asyncio
async def test_a_charge_booked_ahead_is_not_the_last_payment(db_session: AsyncSession) -> None:
    await _seed(db_session, with_future=True)

    groups = await detect_recurring_expenses(db_session, reference=REFERENCE)
    group = next(g for g in groups if g.counterparty_iban == IBAN)

    assert group.last_date == date(2026, 5, 10), (
        f"a charge dated 10 June became the last payment on 3 June: {group.last_date}"
    )
    # THE FIGURE THAT REACHES A READER. With the future row as `last_tx` this becomes 10 July —
    # past the end of June — and the bill leaves both the forecast's upcoming list and
    # safe-to-spend's bill total, so the card reads EUR 12,99 more room than there is.
    assert group.next_expected_date is not None
    assert group.next_expected_date.month == 6, (
        f"the next charge was projected past month-end: {group.next_expected_date}"
    )


@pytest.mark.asyncio
async def test_the_same_group_without_the_future_row_reads_identically(
    db_session: AsyncSession
) -> None:
    """THE CONTROL. Without it, a bound that dropped the group entirely would also pass above."""
    await _seed(db_session, with_future=False)

    groups = await detect_recurring_expenses(db_session, reference=REFERENCE)
    group = next(g for g in groups if g.counterparty_iban == IBAN)

    assert group.last_date == date(2026, 5, 10)
    assert group.is_active is True
    assert group.occurrences == 4, f"the settled history must be untouched: {group.occurrences}"


@pytest.mark.asyncio
async def test_a_reference_in_the_past_still_sees_its_own_period(db_session: AsyncSession) -> None:
    """The bound is the CALLER's reference, never the wall clock.

    A report answers about a period that has finished, and passes that period's end as `reference`.
    Every row inside it must still be counted — the failure this repository has hit before is a
    bound that clips a period which has already elapsed.
    """
    await _seed(db_session, with_future=True)

    # Asked as of 30 June, the 10 June charge HAS happened and must count.
    groups = await detect_recurring_expenses(db_session, reference=date(2026, 6, 30))
    group = next(g for g in groups if g.counterparty_iban == IBAN)

    assert group.last_date == date(2026, 6, 10), (
        f"a row inside the period being asked about was dropped: {group.last_date}"
    )
    assert group.occurrences == 5


@pytest.mark.asyncio
async def test_a_group_that_exists_only_ahead_is_not_a_pattern_yet(
    db_session: AsyncSession
) -> None:
    """The one case where the bound REMOVES rather than repairs, stated rather than discovered.

    A first direct debit that exists only as a forward-dated row is no longer reported until it
    books. That is the cost of "a pattern is evidence", and it is the honest side of the trade: the
    alternative is a subscription list built from money that has not moved.
    """
    acc = _account(2, "NL00TEST0000000098")
    db_session.add(acc)
    await db_session.flush()
    # FOUR of them, monthly, all ahead. Two would have proved nothing: the detector needs three
    # occurrences before it calls anything a pattern, so a two-row fixture is refused for a reason
    # that has nothing to do with the bound — and the first version of this test passed on the old
    # code for exactly that reason.
    for i, days in enumerate([7, 37, 67, 97], start=1):
        db_session.add(
            _txn(
                f"ahead{i}",
                acc.id,
                amount=-40.00,
                booking_date=REFERENCE + timedelta(days=days),
                counterparty_iban="NL11AHED0000000001",
                counterparty_name="Nieuwe Aanbieder",
            )
        )
    await db_session.flush()

    groups = await detect_recurring_expenses(db_session, reference=REFERENCE)
    assert [g for g in groups if g.counterparty_iban == "NL11AHED0000000001"] == []


@pytest.mark.asyncio
@time_machine.travel("2026-06-05 12:00:00", tick=False)
async def test_safe_to_spend_keeps_the_bill_the_bank_booked_ahead(
    client, db_session: AsyncSession
) -> None:
    """THE FIGURE THIS CHANGE EXISTS FOR, measured through the endpoint a reader actually reads.

    `safe_to_spend = buffer - upcoming_bills`, so a bill that falls out of `upcoming_bills` makes
    the card say there is MORE room — the card's own comment says so in as many words. A charge the
    bank has already booked for later this month is exactly the case: unbounded, it became the
    group's last payment and `next_expected_date` jumped past month-end, so the bill vanished from
    the very list it belongs in.

    This endpoint takes no reference — it asks `today_local()` itself — so the clock is pinned to
    the 5th, where a charge three days ahead is still this month's. It skipped itself from the 13th
    on, so most days nothing guarded the bill (#2013).
    """
    from app.core.timezone import today_local

    today = today_local()

    acc = _account(3, "NL00TEST0000000097")
    db_session.add(acc)
    await db_session.flush()

    # Three settled monthly charges, then this month's — booked by the bank for a few days' time.
    for i, months_back in enumerate([3, 2, 1], start=1):
        month_total = today.year * 12 + (today.month - 1) - months_back
        year, month = divmod(month_total, 12)
        db_session.add(
            _txn(
                f"sts{i}",
                acc.id,
                amount=-49.50,
                booking_date=date(year, month + 1, min(today.day + 3, 28)),
                counterparty_iban="NL11BILL0000000001",
                counterparty_name="Energieleverancier",
            )
        )
    db_session.add(
        _txn(
            "sts_ahead",
            acc.id,
            amount=-49.50,
            booking_date=today + timedelta(days=3),
            counterparty_iban="NL11BILL0000000001",
            counterparty_name="Energieleverancier",
        )
    )
    await db_session.flush()

    body = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    names = [b["label"] for b in body.get("bills", [])]
    assert "Energieleverancier" in names, (
        "a bill the bank has already booked for later this month left the upcoming list, so "
        f"safe-to-spend reads EUR 49,50 too high: {names}"
    )
