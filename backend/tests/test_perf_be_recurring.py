"""Performance-refactor lock-in tests for recurring_expenses.

These cover the two optimizations in ``app.services.recurring_expenses``:

1. ``detect_recurring_expenses`` now column-selects only the fields it reads and
   hydrates ``raw_payload`` lazily (a second query) for rows without a persisted
   ``sepa_mandate_ref``. The structured-code SEPA fallback that lives in
   ``raw_payload`` must therefore still work — proven here by detecting a mandate
   from the FIRST payment.
2. ``_refresh_flags`` now diffs the target flag id-sets against the stored values
   and applies them with chunked bulk ``UPDATE`` statements. The returned
   ``*_transactions_updated`` counts must still equal the number of rows that
   actually FLIP (not the total that match), it must persist correctly, it must be
   idempotent, and it must handle more than the SQLite bound-parameter chunk size.
"""
from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services import recurring_expenses
from app.services.recurring_expenses import (
    _SQLITE_VAR_LIMIT,
    _refresh_flags,
    detect_recurring_expenses,
    invalidate_recurring_cache,
)


def _acc(session: AsyncSession) -> Account:
    acc = Account(
        id="acc_perf",
        iban="NL01PERF0000000001",
        name="Perf account",
        balance=1000.0,
        currency="EUR",
        is_active=True,
    )
    session.add(acc)
    return acc


@pytest.fixture(autouse=True)
def _clear_cache() -> None:
    # The detector caches per (reference, lookback) for 10 minutes; clear so each
    # test sees its own freshly-inserted data instead of a sibling test's result.
    invalidate_recurring_cache()


@pytest.mark.asyncio
async def test_detect_monthly_subscription(db_session: AsyncSession) -> None:
    """A stable monthly branded charge is detected as a recurring subscription."""
    _acc(db_session)
    today = date(2026, 6, 25)
    for i in range(6):
        db_session.add(
            Transaction(
                id=f"netflix_{i}",
                account_id="acc_perf",
                booking_date=today - timedelta(days=30 * (5 - i)),
                amount=-12.99,
                currency="EUR",
                counterparty_name="Netflix International B.V.",
                counterparty_iban="NL11NFLX0000000001",
                description="SEPA Incasso Netflix",
            )
        )
    await db_session.flush()

    groups = await detect_recurring_expenses(db_session, reference=today)
    netflix = [g for g in groups if "netflix" in (g.label or "").lower()]
    assert netflix, "Netflix subscription should be detected"
    assert netflix[0].is_subscription is True
    assert netflix[0].cadence == "monthly"


@pytest.mark.asyncio
async def test_detect_uses_raw_payload_fallback_when_no_mandate_ref(
    db_session: AsyncSession,
) -> None:
    """The lazy raw_payload hydration must preserve the SEPA structured-code fallback.

    The transaction has NO persisted ``sepa_mandate_ref`` (so the fast path is
    skipped) but a structured ``bank_transaction_code`` = SDD-CREDITOR inside
    ``raw_payload``. That marks it a recurring mandate, so it is detected from the
    very first payment (effective_min=1). If raw_payload were dropped by the
    column-select, this group would not be detected.
    """
    _acc(db_session)
    today = date(2026, 6, 25)
    db_session.add(
        Transaction(
            id="insurer_single",
            account_id="acc_perf",
            booking_date=today - timedelta(days=3),
            amount=-145.0,
            currency="EUR",
            counterparty_name="Zorgverzekeraar VGZ",
            counterparty_iban="NL22VGZZ0000000099",
            description="Maandpremie",
            sepa_mandate_ref=None,
            raw_payload={
                "bank_transaction_code": {"description": "SDD-CREDITOR"},
                "reference_number_schema": "SDDM",
                "remittance_information": ["Doorlopende incasso premie"],
            },
        )
    )
    await db_session.flush()

    groups = await detect_recurring_expenses(db_session, reference=today)
    matches = [g for g in groups if "vgz" in (g.label or "").lower()]
    assert matches, "single SDD mandate payment should be detected from raw_payload fallback"


@pytest.mark.asyncio
async def test_refresh_flags_count_semantics_and_idempotent(
    db_session: AsyncSession,
) -> None:
    """_refresh_flags persists flags, counts only the rows that flip, and is idempotent."""
    _acc(db_session)
    today = date(2026, 6, 25)
    for i in range(6):
        db_session.add(
            Transaction(
                id=f"spotify_{i}",
                account_id="acc_perf",
                booking_date=today - timedelta(days=30 * (5 - i)),
                amount=-10.99,
                currency="EUR",
                counterparty_name="Spotify AB",
                counterparty_iban="NL33SPOT0000000001",
                description="SEPA Incasso Spotify",
                is_subscription=False,
            )
        )
    # A non-recurring one-off that must stay un-flagged.
    db_session.add(
        Transaction(
            id="oneoff",
            account_id="acc_perf",
            booking_date=today - timedelta(days=2),
            amount=-3.50,
            currency="EUR",
            counterparty_name="Random Kiosk",
            description="koffie",
            is_subscription=False,
        )
    )
    await db_session.flush()

    stats = await _refresh_flags(db_session, reference=today)
    assert stats["subscription_transactions_updated"] == 6
    # Flags were actually written.
    flagged = (
        await db_session.execute(
            select(Transaction.id).where(Transaction.is_subscription.is_(True))
        )
    ).scalars().all()
    assert set(flagged) == {f"spotify_{i}" for i in range(6)}

    # Idempotent: a second pass flips nothing.
    invalidate_recurring_cache()
    stats2 = await _refresh_flags(db_session, reference=today)
    assert stats2["subscription_transactions_updated"] == 0
    assert stats2["fixed_cost_transactions_updated"] == 0
    assert stats2["subscription_groups"] == stats["subscription_groups"]


@pytest.mark.asyncio
async def test_refresh_flags_chunks_beyond_sqlite_var_limit(
    db_session: AsyncSession,
) -> None:
    """A flip set larger than the SQLite bound-parameter chunk must update every row.

    Each transaction has a unique counterparty (so none reaches the recurrence
    threshold) yet is pre-flagged ``is_subscription=True``. The detector therefore
    targets ``False`` for all of them, producing a single >900-id flip set that must
    be applied across multiple chunked bulk UPDATE statements.
    """
    _acc(db_session)
    today = date(2026, 6, 25)
    n = _SQLITE_VAR_LIMIT + 50  # forces at least two bulk-UPDATE chunks
    for i in range(n):
        db_session.add(
            Transaction(
                id=f"stale_{i}",
                account_id="acc_perf",
                booking_date=today - timedelta(days=i % 360),
                amount=-4.20,
                currency="EUR",
                counterparty_name=f"One-off merchant {i}",
                description="single purchase",
                is_subscription=True,  # stale flag that must be cleared
            )
        )
    await db_session.flush()

    stats = await _refresh_flags(db_session, reference=today)
    assert stats["subscription_transactions_updated"] == n

    remaining_flagged = (
        await db_session.execute(
            select(Transaction.id).where(Transaction.is_subscription.is_(True))
        )
    ).scalars().all()
    assert remaining_flagged == []


@pytest.mark.asyncio
async def test_a_detection_run_memoises_its_dates_and_keeps_none_after(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The date helpers answer from a memo during a run, the groups are the ones the helpers give
    without it, and a run that has stored its answer leaves the memo empty.

    A detection run asks the helpers the same dates over and over (`_by_day_of_month`,
    `_paid_days`); memoised, an uncached run on an invented five-year ledger took 707-778 ms
    instead of 1,511-1,640 ms, the same groups (perf audit, 13 November 2026).
    """
    _acc(db_session)
    today = date(2026, 6, 25)
    for i in range(8):
        month = date(2025, 11 + i, 1) if i < 2 else date(2026, i - 1, 1)
        for day, amount in ((3, -45.0), (20, -120.0)):  # two bills of one counterparty
            db_session.add(
                Transaction(
                    id=f"two_bills_{i}_{day}",
                    account_id="acc_perf",
                    booking_date=month.replace(day=day),
                    amount=amount,
                    currency="EUR",
                    counterparty_name="Gemeente Utrecht",
                    counterparty_iban="NL33GMNT0000000003",
                    description="Termijn",
                )
            )
    await db_session.flush()
    names = ("_months_on", "_nearest", "_paid_for")
    memos = tuple(getattr(recurring_expenses, name) for name in names)
    recurring_expenses._forget_dates()  # what another test's calls left: the hits below are this run's
    recurring_expenses.invalidate_recurring_cache()
    held: list[tuple[int, int]] = []
    forget = recurring_expenses._forget_dates

    def spy() -> None:
        held.append(
            (
                sum(memo.cache_info().currsize for memo in memos),
                sum(memo.cache_info().hits for memo in memos),
            )
        )
        forget()

    monkeypatch.setattr(recurring_expenses, "_forget_dates", spy)
    groups = await detect_recurring_expenses(db_session, reference=today)

    assert groups, "the two bills are detected"
    assert held, "the run emptied the memo once it had stored its answer"
    stored, hits = held[0]
    assert stored > 0 and hits > 0, "the run answered its dates from the memo"
    assert [memo.cache_info().currsize for memo in memos] == [0, 0, 0]

    # The same groups from the helpers as written, without a memo, in a run of their own.
    for name, memo in zip(names, memos, strict=True):
        monkeypatch.setattr(recurring_expenses, name, memo.__wrapped__)
    monkeypatch.setattr(recurring_expenses, "_forget_dates", lambda: None)
    recurring_expenses.invalidate_recurring_cache()
    plain = await detect_recurring_expenses(db_session, reference=today)
    assert repr(plain) == repr(groups)
