"""More of the matcher's conditions on their own, from the mutation run of 19 October 2026.

The weekly mutation run of the money modules left mutants of `transfer_matcher` alive in places no
test in mutmut's selection read on its own: each filter of the debit query and of the credit pool, a
row without a twin that must not end the reading of the rows after it, both ends of the window a
reader's NOT-internal row blocks, the currency of that block, the link a one-sided row is written
without, a dirham row into a euro pot, the rows the one-sided pass must not read again, the
hand-over's kept move and its loan branch, the two loan checks a step asks, and the funding pass's
one-to-one choice. Each test here gives one of them the ledger that needs it.

Where a test needs a skipped row read before the row that matters, the skipped row is written
first and dated earlier, as in `test_transfer_matcher_conditions.py`: the pass's answer does not
depend on that order; only a mutant that stops at, or reserves for, the first skipped row does.

Some of the survivors change nothing the module does, so no test here reads them:
  * `own_ibans.add(None)` for the settlement IBAN or an account's own (two mutants), the
    settlement IBAN's entry in `iban_to_account_id` keyed by `None`, valued `None` or nothing, or
    keyed by the card's id (four), the lowering's query without its counterparty-IBAN test,
    `break` on a debit already reserved, the settled cards read again (`or` for `and`), `>= 1` for
    `> 1` in the name fallback's second branch, `break` under the guard kept as a safety net, rank
    3 for rank 2, the ranking sort without its key, and `"XXXX"` for `""` as the key a row without
    a counterparty IBAN looks a settled card up by: each is named, with its reason, in
    `test_transfer_matcher_conditions.py`;
  * the block query without its test that the twin is present: a block without a twin is keyed by
    `None`, and every lookup asks with a whole number;
  * `<` for `<=` in the test that both currencies are the ECB's: a set of one or two codes is a
    proper subset of the thirty-odd the ECB quotes whenever it is a subset at all;
  * in the funding pass, the candidates' query without its test that the counterparty name is
    present, or without either end of its date range: a bank row without a name names no channel
    (`payment_channel(None)` is None), and every candidate is held to the window again, row by row,
    before it becomes an edge;
  * `"XXXX"` for `""` beside a service row's account id: every service row was read by an account
    id `service_channels` holds;
  * the edges sorted without their key: the first three elements of an edge are its key, and no two
    edges share both their rows, so a sort by the whole tuple never reaches the fourth.
"""

from __future__ import annotations

import logging
import math
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON, PAYMENT_SERVICE_KIND
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.transfer_matcher import (
    hand_over_move,
    match_internal_transfers,
    sync_would_lift_a_loan,
    would_lift_a_loan_into_credit,
)

pytestmark = pytest.mark.asyncio

MATCHER = "app.services.transfer_matcher"
IBAN_A = "NL00CNDA0000000001"
IBAN_B = "NL00CNDB0000000002"
IBAN_C = "NL00CNDC0000000003"
_PAYPAL_UID = "5a5a5a5a-1111-2222-3333-444444444444"
_TIKKIE_UID = "6b6b6b6b-1111-2222-3333-444444444444"
_PAYPAL = "PayPal Europe S.a r.l. et Cie, S.C.A."
_D = date(2026, 5, 10)
_CREATED = datetime(2026, 1, 1, 12, 0)
#: More whole cents than a double holds exactly: the trigger writes no twin for it.
_NO_TWIN = 1e14


def _account(
    aid: str,
    iban: str,
    name: str,
    *,
    manual: bool = False,
    kind: str | None = None,
    balance: float = 0.0,
    currency: str = "EUR",
    stated: date | None = None,
) -> Account:
    """An active own account, made before every row here, so each move it takes counts."""
    return Account(
        id=aid,
        iban=iban,
        name=name,
        balance=balance,
        currency=currency,
        is_active=True,
        is_manual=manual,
        is_own_account=True,
        manual_account_kind=kind,
        created_at=_CREATED,
        balance_as_of=stated,
    )


async def _accounts(db: AsyncSession, *accounts: Account) -> None:
    """Written one at a time, so the pass reads them in the order given."""
    for account in accounts:
        db.add(account)
        await db.flush()


async def _two_accounts(db: AsyncSession) -> None:
    """A current account and a savings account, both linked."""
    await _accounts(
        db,
        _account("chk", IBAN_A, "Current account", kind="checking"),
        _account("sav", IBAN_B, "Savings account", kind="savings"),
    )


async def _row(
    db: AsyncSession,
    tid: str,
    account_id: str,
    amount: float,
    *,
    day: date = _D,
    cp_iban: str | None = None,
    cp_name: str | None = None,
    currency: str = "EUR",
    state: str = "open",
    linked_to: str | None = None,
) -> Transaction:
    """One row, flushed on its own. `state` is "open", "internal" (flagged by an earlier pass),
    "override" (the reader filed it NOT internal) or "hidden" (the reader's hide, the row its own
    survivor)."""
    txn = Transaction(
        id=tid,
        account_id=account_id,
        booking_date=day,
        value_date=day,
        amount=amount,
        currency=currency,
        counterparty_iban=cp_iban,
        counterparty_name=cp_name,
        is_internal_transfer=state == "internal",
        is_manual_override=state == "override",
        matched_transfer_id=linked_to,
    )
    db.add(txn)
    await db.flush()
    if state == "hidden":
        txn.duplicate_of_id = txn.id
        await db.flush()
    return txn


def _said(caplog: pytest.LogCaptureFixture, level: int) -> list[str]:
    """What the matcher logged at exactly `level`, in order."""
    return [r.getMessage() for r in caplog.records if r.name == MATCHER and r.levelno == level]


# ── The debit query and the credit pool ───────────────────────────────────────


@pytest.mark.parametrize("state", ["internal", "override", "hidden"])
async def test_a_debit_the_pass_may_not_link_does_not_take_the_credit(
    db_session: AsyncSession, state: str
) -> None:
    """A debit already flagged, filed by the reader or hidden is no debit of the pair path: it does
    not reserve the credit of its amount, and the open debit beside it still pairs with it."""
    await _two_accounts(db_session)
    await _row(
        db_session,
        "a_locked",
        "chk",
        -100.0,
        day=_D - timedelta(days=1),
        cp_iban=IBAN_B,
        state=state,
    )
    debit = await _row(db_session, "b_debit", "chk", -100.0, cp_iban=IBAN_B)
    credit = await _row(db_session, "c_credit", "sav", 100.0, cp_iban=IBAN_A)

    await match_internal_transfers(db_session)

    assert (debit.matched_transfer_id, credit.matched_transfer_id) == ("c_credit", "b_debit")


@pytest.mark.parametrize("state", ["override", "hidden"])
async def test_a_credit_the_pass_may_not_link_is_no_candidate(
    db_session: AsyncSession, state: str
) -> None:
    """A credit the reader filed as NOT internal, or hid, is outside the credit pool, though it
    would rank first (it names the debit's IBAN, on the debit's day): the debit pairs with the
    open credit a day later."""
    await _two_accounts(db_session)
    debit = await _row(db_session, "d", "chk", -100.0, cp_iban=IBAN_B)
    await _row(db_session, "c1", "sav", 100.0, cp_iban=IBAN_A, state=state)
    open_credit = await _row(db_session, "c2", "sav", 100.0, day=_D + timedelta(days=1))

    await match_internal_transfers(db_session)

    assert (debit.matched_transfer_id, open_credit.matched_transfer_id) == ("c2", "d")


async def test_a_credit_without_a_twin_does_not_end_the_credit_pool(
    db_session: AsyncSession,
) -> None:
    """A credit too large for a twin pairs with nothing, and the credits read after it are still
    indexed: the transfer beside it pairs."""
    await _two_accounts(db_session)
    await _row(db_session, "a_huge", "sav", _NO_TWIN, day=_D - timedelta(days=1))
    debit = await _row(db_session, "d", "chk", -100.0, cp_iban=IBAN_B)
    credit = await _row(db_session, "c", "sav", 100.0, cp_iban=IBAN_A)

    await match_internal_transfers(db_session)

    assert (debit.matched_transfer_id, credit.matched_transfer_id) == ("c", "d")


async def test_a_debit_without_a_twin_does_not_end_the_pair_path(db_session: AsyncSession) -> None:
    """A debit too large for a twin pairs with nothing, and the debits read after it still do."""
    await _two_accounts(db_session)
    await _row(db_session, "a_huge", "chk", -_NO_TWIN, day=_D - timedelta(days=1), cp_iban=IBAN_B)
    debit = await _row(db_session, "b_debit", "chk", -100.0, cp_iban=IBAN_B)
    credit = await _row(db_session, "c_credit", "sav", 100.0, cp_iban=IBAN_A)

    await match_internal_transfers(db_session)

    assert (debit.matched_transfer_id, credit.matched_transfer_id) == ("c_credit", "b_debit")


# ── The one-sided pass ────────────────────────────────────────────────────────


@pytest.mark.parametrize("offset", [-2, 2])
async def test_a_readers_not_internal_row_blocks_on_both_ends_of_the_window(
    db_session: AsyncSession, offset: int
) -> None:
    """The reader's NOT-internal row of the mirrored amount on the other account blocks the
    one-sided flag inside the window, its first day and its last day included."""
    await _two_accounts(db_session)
    payment = await _row(db_session, "p", "chk", -100.0, cp_iban=IBAN_B)
    await _row(db_session, "blk", "sav", 100.0, day=_D + timedelta(days=offset), state="override")

    await match_internal_transfers(db_session, timeframe_days=2)

    assert (payment.is_internal_transfer, payment.matched_transfer_id) == (False, None)


async def test_a_block_is_read_in_the_rows_own_currency(db_session: AsyncSession) -> None:
    """A dollar payment is blocked by the reader's NOT-internal row of 100 dollars on the other
    account: the block is looked up in the row's own currency, not in euros."""
    await _accounts(
        db_session,
        _account("usd", IBAN_C, "Dollar account", kind="checking", currency="USD"),
        _account("usd_sav", IBAN_B, "Dollar savings", kind="savings", currency="USD"),
    )
    payment = await _row(db_session, "p", "usd", -100.0, cp_iban=IBAN_B, currency="USD")
    await _row(db_session, "blk", "usd_sav", 100.0, currency="USD", state="override")

    await match_internal_transfers(db_session)

    assert payment.is_internal_transfer is False


async def test_a_one_sided_transfer_is_written_without_a_link(db_session: AsyncSession) -> None:
    """A row that still carries a stale link when the pass flags it on its own is written as a
    one-sided transfer: flagged, and linked to nothing."""
    await _two_accounts(db_session)
    await _row(db_session, "income", "chk", 40.0, cp_name="Employer")
    payment = await _row(db_session, "p", "chk", -100.0, cp_iban=IBAN_B, linked_to="income")

    await match_internal_transfers(db_session)

    assert (payment.is_internal_transfer, payment.matched_transfer_id) == (True, None)


async def test_a_dirham_row_into_a_euro_pot_is_a_transfer_and_named(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """Dirhams into a euro pot: the ECB quotes no dirham, so no rate will come to wait for. The
    row is marked a transfer, the pot stays as stated, and the log says the ECB publishes no rate
    for it (#1984)."""
    pot = _account("pot", IBAN_B, "Holiday pot", manual=True, balance=1000.0)
    await _accounts(
        db_session, _account("aed", IBAN_C, "Dirham account", kind="checking", currency="AED"), pot
    )
    dirhams = await _row(db_session, "dirhams", "aed", -100.0, cp_iban=IBAN_B, currency="AED")

    with caplog.at_level(logging.WARNING, logger=MATCHER):
        await match_internal_transfers(db_session)

    assert pot.balance == pytest.approx(1000.0, abs=MONEY_EPSILON)
    assert (dirhams.is_internal_transfer, dirhams.moved_manual_account_id) == (True, None)
    assert _said(caplog, logging.WARNING) == [
        "Manual balance NOT moved (the ECB publishes no rate for it): "
        "account=pot (EUR) txn=dirhams (AED)"
    ]


async def test_a_row_whose_currency_is_no_code_is_named_not_the_ecb(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """A row whose currency is no ISO 4217 code into a euro pot: its amount cannot be read, the
    row is a transfer, the pot stays as stated, and the log blames the row's amount, not the ECB
    (#2154)."""
    pot = _account("pot", IBAN_B, "Holiday pot", manual=True, balance=1000.0)
    await _accounts(db_session, _account("chk", IBAN_A, "Current account", kind="checking"), pot)
    odd = await _row(db_session, "odd", "chk", -100.0, cp_iban=IBAN_B, currency="€")

    with caplog.at_level(logging.WARNING, logger=MATCHER):
        await match_internal_transfers(db_session)

    assert pot.balance == pytest.approx(1000.0, abs=MONEY_EPSILON)
    assert (odd.is_internal_transfer, odd.moved_manual_account_id) == (True, None)
    assert _said(caplog, logging.WARNING) == [
        "Manual balance NOT moved (the row's amount is not readable): account=pot (EUR) txn=odd (€)"
    ]


@pytest.mark.parametrize("state", ["internal", "override", "hidden"])
async def test_the_one_sided_pass_does_not_read_a_flagged_filed_or_hidden_row(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture, state: str
) -> None:
    """A row already flagged, filed by the reader or hidden is not the one-sided pass's: euros into
    a dollar pot with no dollar rate would be logged as waiting for one, and this row is not."""
    pot = _account("pot", IBAN_B, "Dollar pot", manual=True, balance=1000.0, currency="USD")
    await _accounts(db_session, _account("chk", IBAN_A, "Current account", kind="checking"), pot)
    await _row(db_session, "r", "chk", -100.0, cp_iban=IBAN_B, state=state)

    with caplog.at_level(logging.WARNING, logger=MATCHER):
        await match_internal_transfers(db_session)

    assert pot.balance == pytest.approx(1000.0, abs=MONEY_EPSILON)
    assert _said(caplog, logging.WARNING) == []


# ── hand_over_move ────────────────────────────────────────────────────────────

_STATED = date(2026, 5, 10)


async def _pot(
    db: AsyncSession, balance: float, *, currency: str = "EUR", kind: str | None = None
) -> Account:
    """The linked current account the rows are on, and the hand-kept pot stated on `_STATED`."""
    pot = _account(
        "pot",
        IBAN_B,
        "Pot",
        manual=True,
        kind=kind,
        balance=balance,
        currency=currency,
        stated=_STATED,
    )
    await _accounts(db, _account("chk", IBAN_A, "Current account", kind="checking"), pot)
    return pot


def _bank_row(
    tid: str,
    amount: float,
    *,
    day: date = _STATED + timedelta(days=10),
    currency: str = "EUR",
    moved: str | None = "pot",
    kept: int | None = None,
) -> Transaction:
    """A bank row into the pot; `moved` the pot the pass moved for it and `kept` by how much."""
    return Transaction(
        id=tid,
        account_id="chk",
        booking_date=day,
        value_date=day,
        amount=amount,
        currency=currency,
        counterparty_iban=IBAN_B,
        counterparty_name="Pot",
        moved_manual_account_id=moved,
        moved_manual_minor_units=kept,
    )


async def test_a_booking_from_before_the_stated_day_takes_over_the_kept_move(
    db_session: AsyncSession,
) -> None:
    """A move from before the stated day is inside the reader's figure: the pot is not touched,
    and the booking takes over the move the pending row kept, as it kept it (#1743)."""
    pot = await _pot(db_session, 1500.0)
    pending = _bank_row("p", -500.0, day=_STATED - timedelta(days=5), kept=-50000)
    booked = _bank_row("b", -500.02, day=_STATED - timedelta(days=5), moved=None)

    await hand_over_move(db_session, pending, booked)

    assert pot.balance == pytest.approx(1500.0, abs=MONEY_EPSILON)
    assert (booked.moved_manual_account_id, booked.moved_manual_minor_units) == ("pot", -50000)
    assert (pending.moved_manual_account_id, pending.moved_manual_minor_units) == (None, None)


async def test_a_yen_pot_takes_the_difference_in_whole_yen(db_session: AsyncSession) -> None:
    """A yen pot of 1000 that a pending 500 moved, and the bank booked 510: the pot reads 1010, in
    the pot's own grid of whole yen, and the booking keeps its move of 510."""
    pot = await _pot(db_session, 1000.0, currency="JPY")
    pending = _bank_row("p", -500.0, currency="JPY")
    booked = _bank_row("b", -510.0, currency="JPY", moved=None)

    await hand_over_move(db_session, pending, booked)

    assert pot.balance == pytest.approx(1010.0, abs=MONEY_EPSILON)
    assert (booked.moved_manual_account_id, booked.moved_manual_minor_units) == ("pot", -510)


async def test_a_pending_row_whose_amount_cannot_be_read_is_named(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """A pending row that kept no move is read again, and its amount is no finite number: the pot
    keeps what it holds, and the log blames the row's amount, not a rate (#2154)."""
    pot = await _pot(db_session, 1500.0)

    with caplog.at_level(logging.WARNING, logger=MATCHER):
        await hand_over_move(
            db_session, _bank_row("p", math.nan), _bank_row("b", -500.02, moved=None)
        )

    assert pot.balance == pytest.approx(1500.0, abs=MONEY_EPSILON)
    assert _said(caplog, logging.WARNING) == [
        "Manual balance difference NOT moved (the row's amount is not readable): "
        "account=pot (EUR) txn=b (EUR)"
    ]


async def test_a_booking_that_would_lift_a_loan_carries_no_move(db_session: AsyncSession) -> None:
    """A repayment of 100 left the loan at -0.20, and the bank booked 100.50: the loan would end
    at 0.30, in credit (#1574). The pending row gives its move back, the loan reads -100.20, and
    neither row carries a move."""
    loan = await _pot(db_session, -0.20, kind="debt")
    pending = _bank_row("p", -100.0, kept=-10000)
    booked = _bank_row("b", -100.50, moved=None)

    await hand_over_move(db_session, pending, booked)

    assert loan.balance == pytest.approx(-100.20, abs=MONEY_EPSILON)
    assert (pending.moved_manual_account_id, pending.moved_manual_minor_units) == (None, None)
    assert (booked.moved_manual_account_id, booked.moved_manual_minor_units) == (None, None)


# ── The loan checks a step asks ───────────────────────────────────────────────


async def _loan(db: AsyncSession, balance: float, *, currency: str = "EUR") -> None:
    db.add(
        _account(
            "loan", IBAN_B, "Car loan", manual=True, kind="debt", balance=balance, currency=currency
        )
    )
    await db.flush()


def _typed(amount: float, *, account_id: str = "loan") -> Transaction:
    """A row the reader typed on `account_id`, not written: the routes ask before it changes."""
    return Transaction(
        id="manual_r",
        account_id=account_id,
        booking_date=_D,
        value_date=_D,
        amount=amount,
        currency="EUR",
    )


async def test_one_cent_into_a_loan_at_zero_lifts_it(db_session: AsyncSession) -> None:
    """A loan at zero and a typed cent onto it: 0.01 is above zero, and the step is refused."""
    await _loan(db_session, 0.0)

    assert await would_lift_a_loan_into_credit(db_session, _typed(0.01), sign=1) is True


async def test_a_yen_loan_is_read_in_whole_yen(db_session: AsyncSession) -> None:
    """A yen loan of -100: a typed 50 leaves it at -50, a typed 150 takes it to 50, in credit. Both
    the row and the balance are read on the loan's own grid."""
    await _loan(db_session, -100.0, currency="JPY")

    assert await would_lift_a_loan_into_credit(db_session, _typed(50.0), sign=1) is False
    assert await would_lift_a_loan_into_credit(db_session, _typed(150.0), sign=1) is True


async def test_a_typed_row_on_no_account_or_of_no_amount_lifts_nothing(
    db_session: AsyncSession,
) -> None:
    """A typed row whose account is gone, or whose amount is no finite number, moves no balance,
    so it lifts no loan."""
    await _loan(db_session, -100.0)

    assert (
        await would_lift_a_loan_into_credit(db_session, _typed(150.0, account_id="gone"), sign=1)
        is False
    )
    assert await would_lift_a_loan_into_credit(db_session, _typed(math.nan), sign=1) is False


async def test_the_sync_asks_both_halves_unless_told_the_pot_alone(
    db_session: AsyncSession,
) -> None:
    """A typed 150 put back on a loan of -100 would lift it: the sync's check asks the typed half
    by default, and leaves it out when asked about the pot's half alone (#1952)."""
    await _loan(db_session, -100.0)

    assert await sync_would_lift_a_loan(db_session, _typed(150.0), sign=1) is True
    assert await sync_would_lift_a_loan(db_session, _typed(150.0), sign=1, pot_only=True) is False


# ── The funding pass (#1395, ADR-0036) ────────────────────────────────────────


async def test_a_service_named_for_another_channel_does_not_end_the_bank_rows_search(
    db_session: AsyncSession,
) -> None:
    """A bank payment to PayPal near a Tikkie purchase and a PayPal purchase of its amount: the
    Tikkie is passed over, and the PayPal purchase after it is the one it funds."""
    await _accounts(
        db_session,
        _account("chk", IBAN_A, "Current account", kind="checking"),
        _account("a_tikkie", _TIKKIE_UID, "Tikkie", kind=PAYMENT_SERVICE_KIND),
        _account("b_paypal", _PAYPAL_UID, "PayPal", kind=PAYMENT_SERVICE_KIND),
    )
    tikkie = await _row(db_session, "a_tikkie_row", "a_tikkie", -20.0, cp_name="Corner Bakery")
    await _row(db_session, "b_paypal_row", "b_paypal", -20.0, cp_name="Corner Bookshop")
    funding = await _row(
        db_session, "bank", "chk", -20.0, day=_D + timedelta(days=1), cp_name=_PAYPAL
    )

    await match_internal_transfers(db_session)

    assert (funding.is_internal_transfer, funding.matched_transfer_id) == (True, "b_paypal_row")
    assert (tikkie.is_internal_transfer, tikkie.matched_transfer_id) == (False, None)


async def test_a_bank_row_equally_near_two_purchases_funds_the_lowest_id(
    db_session: AsyncSession,
) -> None:
    """Two PayPal purchases of the bank payment's amount, a day before and a day after it: the
    payment funds the one with the lowest id, though the other was written first."""
    await _accounts(
        db_session,
        _account("chk", IBAN_A, "Current account", kind="checking"),
        _account("paypal", _PAYPAL_UID, "PayPal", kind=PAYMENT_SERVICE_KIND),
    )
    await _row(db_session, "s2", "paypal", -20.0, cp_name="Corner Bookshop")
    await _row(db_session, "s1", "paypal", -20.0, day=_D + timedelta(days=2), cp_name="Corner Bike")
    funding = await _row(
        db_session, "bank", "chk", -20.0, day=_D + timedelta(days=1), cp_name=_PAYPAL
    )

    await match_internal_transfers(db_session)

    assert funding.matched_transfer_id == "s1"
