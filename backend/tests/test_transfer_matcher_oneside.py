"""Behavioural coverage for the internal-transfer matcher's ONE-SIDED pass and its manual-account
balance adjustment — paths that mutation testing found confirmed-genuine but untested (the
adversarial verify's standout finding: the money-mutating `adjust_manual_balances=True` path, the
sync default in production, had no test).

Every test asserts the correct outcome (flagged / not-flagged, and the exact resulting balance),
never the mutant's negation. As elsewhere, the two-way pair link is separate; here we assert the
one-sided classification via `is_internal_transfer` and the manual-account `balance`.
"""
from __future__ import annotations

from datetime import date, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services.net_worth import compute_net_worth_traced
from app.services.transfer_matcher import (
    hand_over_move,
    match_internal_transfers,
    reverse_manual_balance,
)

pytestmark = pytest.mark.asyncio

IBAN_CHK = "NL00ONECHK0000000001"
IBAN_SAV = "NL00ONESAV0000000002"
IBAN_BIZ = "NL00ONEBIZ0000000003"
IBAN_EXT = "NL99EXTERNAL0000000099"  # not an own account
_D = date(2026, 5, 10)
_W = 2

# The default creation stamp for accounts in this file: comfortably BEFORE `_D`, so a transfer
# booked on `_D` lands after its target account existed. Naive UTC, like every timestamp column
# in the app (`TimestampMixin`), and at midday so the local-date conversion is not the thing
# under test here — `tests/test_timezone_local_date.py` owns that edge.
_CREATED_BEFORE = datetime(2026, 1, 1, 12, 0)


def _acct(
    aid: str,
    iban: str,
    name: str | None,
    *,
    is_manual: bool = False,
    balance: float = 0.0,
    is_own: bool = True,
    is_active: bool = True,
    currency: str = "EUR",
    created_at: datetime = _CREATED_BEFORE,
) -> Account:
    """An account whose creation stamp is STATED, not inherited from the clock.

    `created_at` used to be left to the column's server default, i.e. the moment the test ran —
    which put every account's creation AFTER the 2026-05-10 transactions the tests book against
    it. That is the arrangement the balance adjustment is not supposed to act on, and it was the
    arrangement every one of these tests silently used. Stating a date before `_D` keeps each
    test asserting the thing it was written to assert; the boundary itself is exercised by the
    tests that pass `created_at` explicitly.
    """
    return Account(
        id=aid, iban=iban, name=name, balance=balance, currency=currency,
        is_active=is_active, is_manual=is_manual, is_own_account=is_own,
        created_at=created_at,
    )


def _txn(
    db: AsyncSession,
    tid: str,
    account_id: str,
    amount: float,
    *,
    cp_iban: str | None = None,
    cp_name: str | None = None,
    desc: str | None = None,
    booking: date = _D,
    is_manual_override: bool = False,
    is_internal_transfer: bool = False,
    currency: str = "EUR",
) -> None:
    db.add(Transaction(
        id=tid, account_id=account_id, booking_date=booking, value_date=booking,
        amount=amount, currency=currency, counterparty_iban=cp_iban, counterparty_name=cp_name,
        description=desc, is_internal_transfer=is_internal_transfer,
        is_manual_override=is_manual_override,
    ))


async def _run(db: AsyncSession, *, adjust: bool = False) -> int:
    n = await match_internal_transfers(db, timeframe_days=_W, adjust_manual_balances=adjust)
    await db.commit()
    return n


async def _flag(db: AsyncSession, tid: str) -> bool:
    t = await db.get(Transaction, tid)
    assert t is not None
    return t.is_internal_transfer


async def _bal(db: AsyncSession, aid: str) -> float:
    a = await db.get(Account, aid)
    assert a is not None
    return a.balance


# ── Manual-account balance adjustment (money-mutating; the sync default) ───────

async def test_one_sided_transfer_to_manual_account_adjusts_its_balance(
    db_session: AsyncSession,
) -> None:
    """A one-sided transfer into a MANUAL own account moves the amount onto that account's
    balance (positive control for the adjustment path)."""
    db_session.add_all([
        _acct("chk", IBAN_CHK, "Checking"),
        _acct("sav", IBAN_SAV, "Savings", is_manual=True, balance=1000.0),
    ])
    await db_session.flush()
    _txn(db_session, "d1", "chk", -200.0, cp_iban=IBAN_SAV, cp_name="Savings")
    await db_session.commit()
    await _run(db_session, adjust=True)
    assert await _flag(db_session, "d1") is True
    assert await _bal(db_session, "sav") == pytest.approx(1200.0)  # 1000 - (-200)


async def test_a_cross_currency_transfer_with_no_rate_waits_for_the_rate_that_moves_the_pot(
    db_session: AsyncSession,
) -> None:
    """A one-sided transfer whose txn currency differs from the MANUAL target account's
    currency is converted before it moves the pot (#1574) — and with no rate for the pot's
    currency there is nothing to convert with, so the balance is left untouched rather than
    moved by the raw amount (a raw write is 1500.0 USD, wrong in magnitude and currency).

    #1984: the row was still marked internal (R4-c), and no later pass reads a marked row, so the
    pot stayed short for good with only a WARNING to say so. The pass now leaves it unmarked, and
    the pass after the rate arrived marks it and moves the pot: 500 EUR at 1.25 dollars a euro.
    """
    db_session.add_all([
        _acct("chk", IBAN_CHK, "Checking"),  # EUR
        _acct("sav", IBAN_SAV, "Savings", is_manual=True, balance=1000.0, currency="USD"),
    ])
    await db_session.flush()
    _txn(db_session, "d1", "chk", -500.0, cp_iban=IBAN_SAV, cp_name="Savings")  # EUR debit
    await db_session.commit()
    await _run(db_session, adjust=True)
    assert await _flag(db_session, "d1") is False  # not a move the pot can make yet
    assert await _bal(db_session, "sav") == pytest.approx(1000.0)  # NOT the naive 1500.0

    db_session.add(ExchangeRate(currency="USD", rate=0.8, quote="1.25", source="ecb"))
    await db_session.commit()
    await _run(db_session, adjust=True)
    assert await _flag(db_session, "d1") is True
    assert await _bal(db_session, "sav") == pytest.approx(1625.0)


async def test_a_re_sort_between_the_wait_and_the_rate_leaves_the_row_waiting(
    db_session: AsyncSession,
) -> None:
    """The pass that moves no balance (`adjust_manual_balances=False`, the categorisation reset)
    run between the wait and the rate (#1984). It marked the waiting row, and a marked row is read
    by no later pass, so once the rate was in the pot stayed short for good. The row waits through
    the re-sort, and the sync pass after the rate moves the pot: 500 EUR at 1.25 dollars a euro."""
    db_session.add_all([
        _acct("chk", IBAN_CHK, "Checking"),
        _acct("sav", IBAN_SAV, "Savings", is_manual=True, balance=1000.0, currency="USD"),
    ])
    await db_session.flush()
    _txn(db_session, "d1", "chk", -500.0, cp_iban=IBAN_SAV, cp_name="Savings")
    await db_session.commit()
    await _run(db_session, adjust=True)  # the sync: waits
    await _run(db_session, adjust=False)  # the re-sort
    assert await _flag(db_session, "d1") is False
    assert await _bal(db_session, "sav") == pytest.approx(1000.0)

    db_session.add(ExchangeRate(currency="USD", rate=0.8, quote="1.25", source="ecb"))
    await db_session.commit()
    await _run(db_session, adjust=True)
    assert await _flag(db_session, "d1") is True
    assert await _bal(db_session, "sav") == pytest.approx(1625.0)


@pytest.mark.parametrize("adjust", [True, False])
async def test_a_pot_in_a_currency_the_ecb_never_quotes_is_a_transfer_and_stays_as_stated(
    db_session: AsyncSession, adjust: bool
) -> None:
    """A hand-kept pot in a currency the ECB publishes no rate for (the dirham, a valid ISO code):
    no rate will ever come, so waiting for one left the transfer counted as spending for good
    (#1984). It is marked a transfer, as it was before, and the pot stays as the reader stated it,
    by the sync's pass and the re-sort's alike."""
    db_session.add_all([
        _acct("chk", IBAN_CHK, "Checking"),
        _acct("sav", IBAN_SAV, "Dirham pot", is_manual=True, balance=1000.0, currency="AED"),
    ])
    await db_session.flush()
    _txn(db_session, "d1", "chk", -500.0, cp_iban=IBAN_SAV, cp_name="Dirham pot")
    await db_session.commit()
    await _run(db_session, adjust=adjust)
    assert await _flag(db_session, "d1") is True
    assert await _bal(db_session, "sav") == pytest.approx(1000.0)
    row = await db_session.get(Transaction, "d1")
    assert row is not None
    assert row.moved_manual_account_id is None


async def _dollars_into_a_euro_pot(db: AsyncSession) -> None:
    """A linked dollar account pays 100 dollars into a hand-kept euro pot of 1000; 0.80 EUR a dollar
    (the ECB's 1.25 dollars to the euro)."""
    db.add_all([
        _acct("chk", IBAN_CHK, "Dollars", currency="USD"),
        _acct("sav", IBAN_SAV, "Savings", is_manual=True, balance=1000.0),
        ExchangeRate(currency="USD", rate=0.8, quote="1.25", source="ecb"),
    ])
    await db.flush()
    _txn(db, "d_usd", "chk", -100.0, cp_iban=IBAN_SAV, cp_name="Savings", currency="USD")
    await db.commit()


async def test_a_transfer_in_another_currency_moves_the_pot_by_the_converted_amount(
    db_session: AsyncSession,
) -> None:
    """#1574: 100 dollars into a hand-kept euro pot was flagged internal and moved nothing — only a
    DEBUG line said so. It moves the pot by the amount converted through EUR: 1000 + 80."""
    await _dollars_into_a_euro_pot(db_session)
    await _run(db_session, adjust=True)
    assert await _flag(db_session, "d_usd") is True
    assert await _bal(db_session, "sav") == pytest.approx(1080.0)
    row = await db_session.get(Transaction, "d_usd")
    assert row is not None and row.moved_manual_account_id == "sav"


async def test_hiding_a_converted_transfer_gives_the_pot_the_converted_amount_back(
    db_session: AsyncSession,
) -> None:
    """The move is taken back the way it was made (#1574): 80 euros, not 100 (which leaves 980)."""
    await _dollars_into_a_euro_pot(db_session)
    await _run(db_session, adjust=True)
    assert await _bal(db_session, "sav") == pytest.approx(1080.0)
    row = await db_session.get(Transaction, "d_usd")
    assert row is not None
    await reverse_manual_balance(db_session, row, sign=-1)
    await db_session.commit()
    assert await _bal(db_session, "sav") == pytest.approx(1000.0)


async def test_a_converted_move_handed_to_its_booking_takes_the_difference_converted(
    db_session: AsyncSession,
) -> None:
    """#1574 on the sync's hand-over (#1566): the pending 100 dollars moved the euro pot by 80, and
    the bank booked 110. The booking takes the move over and the pot the difference in euros, 8
    more; the raw difference would read 10 dollars as 10 euros (1090)."""
    await _dollars_into_a_euro_pot(db_session)
    await _run(db_session, adjust=True)
    _txn(
        db_session, "d_usd_booked", "chk", -110.0,
        cp_iban=IBAN_SAV, cp_name="Savings", currency="USD",
    )
    await db_session.flush()
    pending = await db_session.get(Transaction, "d_usd")
    booked = await db_session.get(Transaction, "d_usd_booked")
    assert pending is not None and booked is not None

    await hand_over_move(db_session, pending, booked)
    await db_session.commit()

    assert await _bal(db_session, "sav") == pytest.approx(1088.0)
    assert booked.moved_manual_account_id == "sav"
    assert pending.moved_manual_account_id is None


async def test_a_booking_that_would_take_a_hand_kept_loan_above_zero_carries_no_move(
    db_session: AsyncSession,
) -> None:
    """#1574 on the sync's hand-over: a pending repayment of 90 moved the hand-kept loan from -100
    to -10, and the bank booked 105. The difference would leave the loan at +5, so the pending row
    gives its move back and the booking carries none: where the pass leaves the loan when it meets
    a repayment of 105 on its own."""
    loan = _acct("sav", IBAN_SAV, "Car loan", is_manual=True, balance=-100.0)
    loan.manual_account_kind = "debt"
    db_session.add_all([_acct("chk", IBAN_CHK, "Checking"), loan])
    await db_session.flush()
    _txn(db_session, "p_90", "chk", -90.0, cp_iban=IBAN_SAV, cp_name="Car loan")
    await db_session.commit()
    await _run(db_session, adjust=True)
    assert await _bal(db_session, "sav") == pytest.approx(-10.0)
    _txn(db_session, "b_105", "chk", -105.0, cp_iban=IBAN_SAV, cp_name="Car loan")
    await db_session.flush()
    pending = await db_session.get(Transaction, "p_90")
    booked = await db_session.get(Transaction, "b_105")
    assert pending is not None and booked is not None

    await hand_over_move(db_session, pending, booked)
    await db_session.commit()

    assert await _bal(db_session, "sav") == pytest.approx(-100.0)
    assert pending.moved_manual_account_id is None
    assert booked.moved_manual_account_id is None


async def test_balance_adjust_skips_non_manual_target(db_session: AsyncSession) -> None:
    """A one-sided transfer to a NON-manual (bank-synced) own account is still flagged internal,
    but must NOT touch that account's balance — the bank owns it."""
    db_session.add_all([
        _acct("chk", IBAN_CHK, "Checking"),
        _acct("syn", IBAN_SAV, "Synced", is_manual=False, balance=1000.0),
    ])
    await db_session.flush()
    _txn(db_session, "d1", "chk", -200.0, cp_iban=IBAN_SAV, cp_name="Synced")
    await db_session.commit()
    await _run(db_session, adjust=True)
    assert await _flag(db_session, "d1") is True
    assert await _bal(db_session, "syn") == pytest.approx(1000.0)


async def test_balance_adjust_counts_an_imported_statement_txn_after_the_stated_day(
    db_session: AsyncSession,
) -> None:
    """#627, rule B: what comes from outside — a sync row or an imported one — moves a hand-kept
    balance from the day that balance was stated. `imp_stmt_` rows used to be excluded outright,
    a rule written before `balance_as_of` existed; the date bound is what keeps a statement the
    reader already folded into the figure from counting twice, so the prefix no longer decides."""
    db_session.add_all([
        _acct("chk", IBAN_CHK, "Checking"),
        _acct("sav", IBAN_SAV, "Savings", is_manual=True, balance=1000.0),
    ])
    await db_session.flush()
    _txn(db_session, "imp_stmt_deadbeef", "chk", -200.0, cp_iban=IBAN_SAV, cp_name="Savings")
    await db_session.commit()
    await _run(db_session, adjust=True)
    assert await _flag(db_session, "imp_stmt_deadbeef") is True
    assert await _bal(db_session, "sav") == pytest.approx(1200.0)


async def test_balance_adjust_skips_an_imported_statement_txn_before_the_stated_day(
    db_session: AsyncSession,
) -> None:
    """The same row booked BEFORE the day the balance was stated is already inside the figure the
    reader typed: flagged as internal, not folded in. The anchor here is `created_at`, the
    fallback for a row that predates `balance_as_of`."""
    db_session.add_all([
        _acct("chk", IBAN_CHK, "Checking"),
        _acct("sav", IBAN_SAV, "Savings", is_manual=True, balance=1000.0,
              created_at=datetime(2026, 6, 1, 12, 0)),
    ])
    await db_session.flush()
    _txn(db_session, "imp_stmt_deadbeef", "chk", -200.0, cp_iban=IBAN_SAV, cp_name="Savings")
    await db_session.commit()
    await _run(db_session, adjust=True)
    assert await _flag(db_session, "imp_stmt_deadbeef") is True
    assert await _bal(db_session, "sav") == pytest.approx(1000.0)


async def test_balance_adjust_preserves_cents(db_session: AsyncSession) -> None:
    """The manual-balance adjustment keeps cents — it must not round to whole euros."""
    db_session.add_all([
        _acct("chk", IBAN_CHK, "Checking"),
        _acct("sav", IBAN_SAV, "Savings", is_manual=True, balance=1000.0),
    ])
    await db_session.flush()
    _txn(db_session, "d1", "chk", -200.55, cp_iban=IBAN_SAV, cp_name="Savings")
    await db_session.commit()
    await _run(db_session, adjust=True)
    assert await _bal(db_session, "sav") == pytest.approx(1200.55)


# ── The balance a reader typed is the balance AS OF the day they typed it ──────
#
# The form under the balance field promises: "Today's balance. Later transactions count from
# here." (`accountsPanel.balanceHint`). The adjustment above must therefore act only on
# transfers booked from the account's creation day onward — anything earlier was already inside
# the number the reader stated, and adding it again moves a figure they were asked to be the
# authority on.
#
# NOT COVERED BEFORE, and the shape of the gap is the lesson: every adjustment test in this file
# used exactly ONE transaction, where over-counting and correct counting produce the same answer.


async def test_transfers_booked_before_the_account_existed_leave_the_balance_alone(
    db_session: AsyncSession,
) -> None:
    """Three historical transfers, one account, and only the one booked after it existed counts.

    The cumulative case. With an unbounded adjustment the balance ends at 1650 — the typed
    1000 plus every transfer the history happens to contain — which is the reader's own figure
    silently overwritten.
    """
    db_session.add_all([
        _acct("chk", IBAN_CHK, "Checking"),
        _acct(
            "sav", IBAN_SAV, "Savings",
            is_manual=True, balance=1000.0,
            created_at=datetime(2026, 5, 10, 12, 0),
        ),
    ])
    await db_session.flush()
    _txn(db_session, "old1", "chk", -200.0, cp_iban=IBAN_SAV, booking=date(2026, 5, 8))
    _txn(db_session, "old2", "chk", -300.0, cp_iban=IBAN_SAV, booking=date(2026, 5, 9))
    _txn(db_session, "new1", "chk", -150.0, cp_iban=IBAN_SAV, booking=date(2026, 5, 11))
    await db_session.commit()

    await _run(db_session, adjust=True)

    # CLASSIFICATION IS UNCHANGED. A transfer to an account you own is internal whether it
    # happened before or after you told this app the account exists; only the balance is bounded.
    assert await _flag(db_session, "old1") is True
    assert await _flag(db_session, "old2") is True
    assert await _flag(db_session, "new1") is True

    assert await _bal(db_session, "sav") == pytest.approx(1150.0)


async def test_a_transfer_on_the_creation_day_itself_counts(db_session: AsyncSession) -> None:
    """The bound is inclusive: same-day is "from here", not "before here".

    A reader who adds the account in the afternoon and transferred that morning means the
    morning's money to count — they typed the balance as it stands, then moved money.
    """
    db_session.add_all([
        _acct("chk", IBAN_CHK, "Checking"),
        _acct(
            "sav", IBAN_SAV, "Savings",
            is_manual=True, balance=1000.0,
            created_at=datetime(2026, 5, 10, 12, 0),
        ),
    ])
    await db_session.flush()
    _txn(db_session, "sameday", "chk", -75.0, cp_iban=IBAN_SAV, booking=date(2026, 5, 10))
    await db_session.commit()

    await _run(db_session, adjust=True)

    assert await _bal(db_session, "sav") == pytest.approx(1075.0)


async def test_a_transfer_the_day_before_creation_does_not_count(
    db_session: AsyncSession,
) -> None:
    """The other side of the same boundary, so the rule cannot drift by a day unnoticed."""
    db_session.add_all([
        _acct("chk", IBAN_CHK, "Checking"),
        _acct(
            "sav", IBAN_SAV, "Savings",
            is_manual=True, balance=1000.0,
            created_at=datetime(2026, 5, 10, 12, 0),
        ),
    ])
    await db_session.flush()
    _txn(db_session, "daybefore", "chk", -75.0, cp_iban=IBAN_SAV, booking=date(2026, 5, 9))
    await db_session.commit()

    await _run(db_session, adjust=True)

    assert await _flag(db_session, "daybefore") is True
    assert await _bal(db_session, "sav") == pytest.approx(1000.0)


async def test_the_creation_day_is_read_in_local_time_not_utc(
    db_session: AsyncSession,
) -> None:
    """An account created at 23:30 UTC belongs to the NEXT local day, and the bound follows.

    `created_at` is naive UTC; `booking_date` is a local date. Comparing them with a bare
    `.date()` puts the boundary a day early for anything created in the last hours of a UTC day,
    which is a bug that only shows for accounts added late in the evening — the hour a person is
    most likely to sit down with their finances.

    Created 23:30 UTC on 10 May is 01:30 local on the 11th, so a transfer booked on the 10th is
    BEFORE the account existed and must not move the balance.
    """
    db_session.add_all([
        _acct("chk", IBAN_CHK, "Checking"),
        _acct(
            "sav", IBAN_SAV, "Savings",
            is_manual=True, balance=1000.0,
            created_at=datetime(2026, 5, 10, 23, 30),
        ),
    ])
    await db_session.flush()
    _txn(db_session, "tenth", "chk", -90.0, cp_iban=IBAN_SAV, booking=date(2026, 5, 10))
    await db_session.commit()

    await _run(db_session, adjust=True)

    assert await _bal(db_session, "sav") == pytest.approx(1000.0)


@pytest.mark.parametrize(
    ("closed_on", "balance_after"),
    [(date(2026, 5, 9), 1000.0), (date(2026, 5, 10), 1090.0)],
    ids=["closed-the-day-before", "closed-that-day"],
)
async def test_a_transfer_after_the_closing_day_leaves_a_closed_pot_alone(
    db_session: AsyncSession, closed_on: date, balance_after: float
) -> None:
    """A closed hand-kept account is moved by no row after its closing day (#2172, item 1; #1078).

    `closed_on` is the last day it was open: a bank row booked after it is still a transfer between
    own accounts, but the pot keeps the balance it closed with. One booked on the closing day itself
    counts, as every figure counts that day.
    """
    sav = _acct("sav", IBAN_SAV, "Savings", is_manual=True, balance=1000.0)
    sav.closed_on = closed_on
    db_session.add_all([_acct("chk", IBAN_CHK, "Checking"), sav])
    await db_session.flush()
    _txn(db_session, "after", "chk", -90.0, cp_iban=IBAN_SAV, booking=date(2026, 5, 10))
    await db_session.commit()

    await _run(db_session, adjust=True)

    assert await _flag(db_session, "after") is True
    assert await _bal(db_session, "sav") == pytest.approx(balance_after)
    moved = await db_session.get(Transaction, "after")
    assert moved is not None
    assert (moved.moved_manual_account_id is None) is (balance_after == 1000.0)


# ── One-sided pass processes each transaction independently ────────────────────

async def test_external_txn_does_not_halt_one_sided_scan(db_session: AsyncSession) -> None:
    """An earlier transaction that resolves to no own account is skipped, not a full stop: a
    later genuine one-sided transfer is still flagged."""
    db_session.add_all([
        _acct("chk", IBAN_CHK, "Checking"),
        _acct("sav", IBAN_SAV, "Savings", is_manual=True),
    ])
    await db_session.flush()
    _txn(db_session, "d_ext", "chk", -30.0, cp_iban=IBAN_EXT, cp_name="Shop")  # first, external
    _txn(db_session, "d_one", "chk", -90.0, cp_iban=IBAN_SAV, cp_name="Savings")  # then, one-sided
    await db_session.commit()
    await _run(db_session)
    assert await _flag(db_session, "d_one") is True


async def test_txn_on_foreign_account_does_not_halt_one_sided_scan(
    db_session: AsyncSession,
) -> None:
    """A transaction on a non-own account is skipped, not a full stop."""
    db_session.add_all([
        _acct("chk", IBAN_CHK, "Checking"),
        _acct("sav", IBAN_SAV, "Savings", is_manual=True),
        _acct("ext", IBAN_EXT, "Foreign", is_own=False),
    ])
    await db_session.flush()
    _txn(db_session, "d_foreign", "ext", -30.0, cp_iban=IBAN_SAV, cp_name="Savings")  # on non-own
    _txn(db_session, "d_one", "chk", -90.0, cp_iban=IBAN_SAV, cp_name="Savings")
    await db_session.commit()
    await _run(db_session)
    assert await _flag(db_session, "d_one") is True


async def test_manual_override_blocked_txn_does_not_halt_one_sided_scan(
    db_session: AsyncSession,
) -> None:
    """A transaction suppressed by a manual 'not internal' override is skipped, not a full stop:
    a later genuine one-sided transfer is still flagged."""
    db_session.add_all([
        _acct("chk", IBAN_CHK, "Checking"),
        _acct("sav", IBAN_SAV, "Savings", is_manual=True),
        _acct("biz", IBAN_BIZ, "Business", is_manual=True),
    ])
    await db_session.flush()
    _txn(db_session, "d_blocked", "chk", -50.0, cp_iban=IBAN_SAV, cp_name="Savings")
    # Manual override on sav marking the +50 leg explicitly NOT internal → blocks d_blocked.
    _txn(db_session, "blk", "sav", 50.0, is_manual_override=True, is_internal_transfer=False)
    _txn(db_session, "d_one", "chk", -70.0, cp_iban=IBAN_BIZ, cp_name="Business")
    await db_session.commit()
    await _run(db_session)
    assert await _flag(db_session, "d_blocked") is False
    assert await _flag(db_session, "d_one") is True


# ── Manual-override block tolerance holds for non-whole-euro amounts ───────────

async def test_manual_override_block_works_for_non_whole_euro_amount(
    db_session: AsyncSession,
) -> None:
    """A manual 'not internal' override must suppress a matching one-sided leg even when the
    amount has cents — the block key must not round to whole euros."""
    db_session.add_all([
        _acct("chk", IBAN_CHK, "Checking"),
        _acct("sav", IBAN_SAV, "Savings", is_manual=True),
    ])
    await db_session.flush()
    _txn(db_session, "d1", "chk", -100.50, cp_iban=IBAN_SAV, cp_name="Savings")
    _txn(db_session, "blk", "sav", 100.50, is_manual_override=True, is_internal_transfer=False)
    await db_session.commit()
    await _run(db_session)
    assert await _flag(db_session, "d1") is False


# ── Name-based one-sided target resolution ────────────────────────────────────

async def test_one_sided_resolves_by_unique_counterparty_name(
    db_session: AsyncSession,
) -> None:
    """With no counterparty IBAN, a counterparty NAME that uniquely matches one own account
    resolves the target (isolates the name path: the short name is below the text-fallback
    length guard, so only the exact name match can resolve it)."""
    db_session.add_all([
        _acct("chk", IBAN_CHK, "Checking"),
        _acct("sav", IBAN_SAV, "Spaar", is_manual=True),  # "spaar" = 5 chars
    ])
    await db_session.flush()
    _txn(db_session, "d1", "chk", -180.0, cp_iban=None, cp_name="Spaar")
    await db_session.commit()
    await _run(db_session)
    assert await _flag(db_session, "d1") is True


async def test_text_fallback_resolves_exactly_8_char_name(db_session: AsyncSession) -> None:
    """An own-account name whose normalized length is exactly 8 resolves via the free-text
    fallback — pinning the inclusive `>= 8` boundary."""
    db_session.add_all([
        _acct("chk", IBAN_CHK, "Checking"),
        _acct("sav", IBAN_SAV, "Vakantie", is_manual=True),  # "vakantie" = 8 chars
    ])
    await db_session.flush()
    _txn(db_session, "d1", "chk", -75.0, cp_iban=None, cp_name=None, desc="Overboeking naar Vakantie")
    await db_session.commit()
    await _run(db_session)
    assert await _flag(db_session, "d1") is True


async def test_one_sided_text_resolver_uses_counterparty_name(
    db_session: AsyncSession,
) -> None:
    """The free-text resolver considers the counterparty NAME field (not only the description):
    an 8-char own-account name carried in counterparty_name resolves the target."""
    db_session.add_all([
        _acct("chk", IBAN_CHK, "Checking"),
        _acct("sav", IBAN_SAV, "Vakantie", is_manual=True),
    ])
    await db_session.flush()
    _txn(db_session, "d1", "chk", -60.0, cp_iban=None, cp_name="Naar Vakantie rekening")
    await db_session.commit()
    await _run(db_session)
    assert await _flag(db_session, "d1") is True


async def test_short_multiword_name_does_not_resolve_via_text(
    db_session: AsyncSession,
) -> None:
    """A short multi-word own-account name (normalized < 8 chars) must NOT resolve via the text
    fallback, even though its words appear in a debit's free text — the min-length guard holds."""
    db_session.add_all([
        _acct("chk", IBAN_CHK, "Checking"),
        _acct("sav", IBAN_SAV, "Ab Cd", is_manual=True),  # "ab cd" = 5 chars normalized
    ])
    await db_session.flush()
    _txn(db_session, "d1", "chk", -40.0, cp_iban=None, cp_name=None, desc="betaling ab cd shop")
    await db_session.commit()
    await _run(db_session)
    assert await _flag(db_session, "d1") is False


# ── Only a manual 'not internal' override suppresses a one-sided leg ───────────

async def test_regular_credit_does_not_block_one_sided(db_session: AsyncSession) -> None:
    """A plain (non-override) transaction at the matching amount on the target account must NOT
    suppress a one-sided classification — only a manual override can block."""
    db_session.add_all([
        _acct("chk", IBAN_CHK, "Checking"),
        _acct("sav", IBAN_SAV, "Savings", is_manual=True),
    ])
    await db_session.flush()
    _txn(db_session, "d1", "chk", -50.0, cp_iban=IBAN_SAV, cp_name="Savings")
    # Plain credit on sav at the same amount, referencing an EXTERNAL party (so it never pairs
    # with d1) and NOT a manual override — it must not act as a block.
    _txn(db_session, "reg", "sav", 50.0, cp_iban=IBAN_EXT, cp_name="Someone")
    await db_session.commit()
    await _run(db_session)
    assert await _flag(db_session, "d1") is True


async def test_confirmed_internal_override_does_not_block_one_sided(
    db_session: AsyncSession,
) -> None:
    """A manual override that CONFIRMS internal (is_internal_transfer=True) must not suppress a
    genuine one-sided leg — only an override that marks NOT-internal blocks."""
    db_session.add_all([
        _acct("chk", IBAN_CHK, "Checking"),
        _acct("sav", IBAN_SAV, "Savings", is_manual=True),
    ])
    await db_session.flush()
    _txn(db_session, "d1", "chk", -50.0, cp_iban=IBAN_SAV, cp_name="Savings")
    # Manual override on sav that is already internal (confirms), external counterparty so it does
    # not pair — it must not block d1.
    _txn(db_session, "ovr", "sav", 50.0, cp_iban=IBAN_EXT, cp_name="Someone",
         is_manual_override=True, is_internal_transfer=True)
    await db_session.commit()
    await _run(db_session)
    assert await _flag(db_session, "d1") is True


# ── Whole-function guards ─────────────────────────────────────────────────────

async def test_returns_zero_with_no_own_accounts(db_session: AsyncSession) -> None:
    """With no own accounts there is nothing to match: the matcher reports zero."""
    assert await _run(db_session) == 0


async def test_one_sided_pass_runs_with_ibans_but_no_named_accounts(
    db_session: AsyncSession,
) -> None:
    """The one-sided pass must run whenever there are own IBANs, even if no account has a usable
    name (name index empty) — an IBAN-resolved one-sided transfer is still flagged."""
    db_session.add_all([
        _acct("chk", IBAN_CHK, ""),  # blank names -> the name index is empty
        _acct("sav", IBAN_SAV, "", is_manual=True),
    ])
    await db_session.flush()
    _txn(db_session, "d1", "chk", -55.0, cp_iban=IBAN_SAV, cp_name=None)
    await db_session.commit()
    await _run(db_session)
    assert await _flag(db_session, "d1") is True


# ── Idempotency across repeated syncs (BH-01 guard) ────────────────────────────

async def test_one_sided_manual_adjustment_is_idempotent_across_runs(
    db_session: AsyncSession,
) -> None:
    """BH-01 guard: the one-sided manual-balance adjustment fires exactly ONCE. Re-running the
    matcher (as every sync does) must NOT re-apply it — a flagged leg is excluded from the
    candidate query (``is_internal_transfer.is_(False)``), so the manual balance (and thus net
    worth, which sums stored balances) cannot drift on repeated syncs. Passes today; guards
    against a future change that reintroduces re-selection of already-flagged legs."""
    db_session.add_all([
        _acct("chk", IBAN_CHK, "Checking", balance=900.0),  # bank-synced
        _acct("sav", IBAN_SAV, "Savings", is_manual=True, balance=1000.0),
    ])
    await db_session.flush()
    _txn(db_session, "d1", "chk", -100.0, cp_iban=IBAN_SAV, cp_name="Savings")
    await db_session.commit()

    # Run 1: the transfer is flagged and the manual balance is corrected once.
    assert await _run(db_session, adjust=True) == 1
    assert await _flag(db_session, "d1") is True
    assert await _bal(db_session, "sav") == pytest.approx(1100.0)  # 1000 − (−100)

    # Runs 2 and 3 (repeated syncs): zero new matches, no balance drift.
    for _ in range(2):
        assert await _run(db_session, adjust=True) == 0
        assert await _bal(db_session, "sav") == pytest.approx(1100.0)
        assert await _bal(db_session, "chk") == pytest.approx(900.0)

    # Net worth (sum of the two stored balances) stays at 2000 — no +100/run drift.
    value, _trace = await compute_net_worth_traced(db_session)
    assert value == pytest.approx(2000.0, abs=MONEY_EPSILON)
