"""The steps that move a hand-kept balance outside the pass, rule by rule (#1645).

The first counted mutation run on the money modules left mutants alive in the helpers that take a
move back, put it back or hand it to the row that replaces it (`reverse_manual_balance`,
`reverse_pot_move`, `hand_over_move`) and in the two currency reads beside them
(`_in_pot_currency`, `_same_currency`): each could be changed without a test in mutmut's selection
noticing. Each test here pins one rule their docstrings state. The day the balance was stated counts
and the day before it does not (#1566); a balance at zero moves from zero; a linked account's
figure is the bank's, and only a row typed by hand moved its own account (#1340); the pot stays in
whole cents; a move no rate converts is left alone and the log names the account and the row; a
pot in the row's own currency reads no rate (#1574); a missing currency is EUR on either leg of a
pair (#1343). Every figure here is made up.
"""
from __future__ import annotations

import logging
import math
from datetime import date, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import fx
from app.services.transfer_matcher import (
    _same_currency,
    hand_over_move,
    reverse_manual_balance,
    reverse_pot_move,
)

IBAN_CHK = "NL00STPCHK0000016451"
IBAN_POT = "NL00STPPOT0000016452"
#: The day the reader stated the pot's balance: a move dated on it or after it is the pass's.
STATED = date(2026, 5, 10)
BEFORE = date(2026, 5, 5)
AFTER = date(2026, 5, 20)
_CREATED = datetime(2026, 1, 1, 12, 0)
MATCHER = "app.services.transfer_matcher"


async def _accounts(
    db: AsyncSession, pot_balance: float, *, currency: str = "EUR"
) -> tuple[Account, Account]:
    """The linked checking account the rows are on, at the bank's 2500, and the hand-kept pot,
    stated on `STATED`."""
    checking = Account(
        id="chk1645", iban=IBAN_CHK, name="Checking", balance=2500.0, currency="EUR",
        is_active=True, is_manual=False, is_own_account=True, created_at=_CREATED,
    )
    pot = Account(
        id="pot1645", iban=IBAN_POT, name="Pot", balance=pot_balance, currency=currency,
        is_active=True, is_manual=True, is_own_account=True, balance_as_of=STATED,
        created_at=_CREATED,
    )
    db.add_all([checking, pot])
    await db.flush()
    return checking, pot


def _row(
    tid: str,
    amount: float,
    *,
    day: date = AFTER,
    currency: str = "EUR",
    moved: str | None = "pot1645",
) -> Transaction:
    """A bank row between the checking account and the pot; `moved` is the pot the pass moved for
    it, None on a row that moved nothing."""
    return Transaction(
        id=tid, account_id="chk1645", booking_date=day, value_date=day, amount=amount,
        currency=currency, counterparty_iban=IBAN_POT, counterparty_name="Pot",
        moved_manual_account_id=moved,
    )


def _typed(tid: str, account_id: str, amount: float) -> Transaction:
    """A row on `account_id` that moved no pot: typed by hand when `tid` says `manual_`."""
    return Transaction(
        id=tid, account_id=account_id, booking_date=AFTER, value_date=AFTER, amount=amount,
        currency="EUR",
    )


def _logged(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [record.getMessage() for record in caplog.records if record.name == MATCHER]


# ── hand_over_move: the booking takes the pending row's move over ─────────────


async def test_a_pending_row_from_the_stated_day_hands_over_its_difference(
    db_session: AsyncSession,
) -> None:
    """The pending 500 is dated on the day the balance was stated, so its move counts, and the
    booking two cents apart moves the pot by the two cents: 1500.02. Read from the day after, the
    pot stayed at 1500."""
    _, pot = await _accounts(db_session, 1500.0)
    pending = _row("p1645", -500.0, day=STATED)
    booked = _row("b1645", -500.02, day=STATED, moved=None)

    await hand_over_move(db_session, pending, booked)

    assert pot.balance == pytest.approx(1500.02, abs=MONEY_EPSILON)
    assert (booked.moved_manual_account_id, pending.moved_manual_account_id) == ("pot1645", None)


async def test_a_pending_row_from_before_the_stated_day_hands_over_no_difference(
    db_session: AsyncSession,
) -> None:
    """A move dated before the stated day is inside the figure the reader typed: the booking takes
    the move over, and the pot not even the two cents (#1566)."""
    _, pot = await _accounts(db_session, 1500.0)
    pending = _row("p1645", -500.0, day=BEFORE)
    booked = _row("b1645", -500.02, day=BEFORE, moved=None)

    await hand_over_move(db_session, pending, booked)

    assert pot.balance == pytest.approx(1500.0, abs=MONEY_EPSILON)
    assert (booked.moved_manual_account_id, pending.moved_manual_account_id) == ("pot1645", None)


async def test_a_pot_at_zero_takes_the_difference_from_zero(db_session: AsyncSession) -> None:
    """A pending withdrawal of 500 emptied the pot, and the bank booked 499.98: 0.02 stays in it,
    not 1.02."""
    _, pot = await _accounts(db_session, 0.0)

    await hand_over_move(db_session, _row("p1645", 500.0), _row("b1645", 499.98, moved=None))

    assert pot.balance == pytest.approx(0.02, abs=MONEY_EPSILON)


async def test_a_difference_no_rate_converts_is_left_alone_and_named(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """A dollar pot and no dollar rate: the difference in euros cannot be converted, so the pot
    keeps what it holds, the booking still takes the move over, and the log names the pot and the
    booking with their currencies (#1574)."""
    _, pot = await _accounts(db_session, 1500.0, currency="USD")
    pending = _row("p1645", -500.0)
    booked = _row("b1645", -500.02, moved=None)

    with caplog.at_level(logging.WARNING, logger=MATCHER):
        await hand_over_move(db_session, pending, booked)

    assert pot.balance == pytest.approx(1500.0, abs=MONEY_EPSILON)
    assert (booked.moved_manual_account_id, pending.moved_manual_account_id) == ("pot1645", None)
    assert _logged(caplog) == [
        "Manual balance difference NOT moved (no exchange rate): "
        "account=pot1645 (USD) txn=b1645 (EUR)"
    ]



async def test_a_difference_on_a_pot_whose_balance_cannot_be_read_is_not_blamed_on_a_rate(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """A euro pot and euro rows need no rate, but the pot's balance is no finite number: the pot
    keeps what it holds, the booking still takes the move over, and the log says the balance is
    not readable rather than blaming an exchange rate that is not missing (#2154)."""
    _, pot = await _accounts(db_session, 1500.0)
    pot.balance = math.nan
    pending = _row("p1645", -500.0)
    booked = _row("b1645", -500.02, moved=None)

    with caplog.at_level(logging.WARNING, logger=MATCHER):
        await hand_over_move(db_session, pending, booked)

    assert math.isnan(pot.balance)
    assert (booked.moved_manual_account_id, pending.moved_manual_account_id) == ("pot1645", None)
    assert _logged(caplog) == [
        "Manual balance difference NOT moved (the balance is not readable): "
        "account=pot1645 (EUR) txn=b1645 (EUR)"
    ]


async def test_a_booking_whose_amount_cannot_be_read_is_named_not_a_rate(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """The booking's amount is no finite number: no difference can be taken, and the log says the
    row's amount is not readable, not that a rate is missing (#2154)."""
    _, pot = await _accounts(db_session, 1500.0)

    with caplog.at_level(logging.WARNING, logger=MATCHER):
        await hand_over_move(db_session, _row("p1645", -500.0), _row("b1645", math.nan, moved=None))

    assert pot.balance == pytest.approx(1500.0, abs=MONEY_EPSILON)
    assert _logged(caplog) == [
        "Manual balance difference NOT moved (the row's amount is not readable): "
        "account=pot1645 (EUR) txn=b1645 (EUR)"
    ]


async def test_a_pending_row_that_keeps_its_move_is_not_blamed_for_its_amount(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """The pending row keeps the move it made (#1743), so its own amount is not read again; with
    a dollar pot and no dollar rate it is the booking's conversion that fails, and the log names
    the rate, not the pending row's amount (#2154)."""
    await _accounts(db_session, 1500.0, currency="USD")
    pending = _row("p1645", math.nan)
    pending.moved_manual_minor_units = -54000

    with caplog.at_level(logging.WARNING, logger=MATCHER):
        await hand_over_move(db_session, pending, _row("b1645", -500.02, moved=None))

    assert _logged(caplog) == [
        "Manual balance difference NOT moved (no exchange rate): "
        "account=pot1645 (USD) txn=b1645 (EUR)"
    ]


# ── reverse_pot_move: hiding takes the pass's move back ───────────────────────


async def test_hiding_a_row_from_the_stated_day_takes_its_move_back(
    db_session: AsyncSession,
) -> None:
    """A transfer of 500 dated on the day the balance was stated moved the pot to 1500; hiding it
    takes the move back: 1000. Read from the day after, the pot stayed at 1500 (#1566)."""
    _, pot = await _accounts(db_session, 1500.0)

    assert await reverse_pot_move(db_session, _row("d1645", -500.0, day=STATED), sign=-1) is True

    assert pot.balance == pytest.approx(1000.0, abs=MONEY_EPSILON)


async def test_hiding_a_withdrawal_puts_it_back_on_a_pot_at_zero(db_session: AsyncSession) -> None:
    """A withdrawal of 200 took the pot from 200 to 0; hiding it puts the 200 back: 200, not 201."""
    _, pot = await _accounts(db_session, 0.0)

    assert await reverse_pot_move(db_session, _row("w1645", 200.0), sign=-1) is True

    assert pot.balance == pytest.approx(200.0, abs=MONEY_EPSILON)


async def test_a_converted_move_taken_back_leaves_the_pot_in_whole_cents(
    db_session: AsyncSession,
) -> None:
    """100 dollars at the ECB's 1.096 to the euro moved a euro pot of 1000 to 1091.24, rounded to the
    cent as the pass rounds. Hiding the row takes 91.2408... back and rounds the same way: 1000.00,
    not 999.9991."""
    _, pot = await _accounts(db_session, 1091.24)
    db_session.add(ExchangeRate(currency="USD", rate=1 / 1.096, quote="1.096", source="ecb"))
    await db_session.flush()
    row = _row("d1645", -100.0, currency="USD")

    assert await reverse_pot_move(db_session, row, sign=-1) is True

    assert pot.balance == pytest.approx(1000.0, abs=1e-9)


async def test_a_move_no_rate_converts_back_is_left_alone_and_named(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """A dollar pot and no dollar rate: the euro row cannot be taken back converted, so the pot
    keeps what it holds, the step answers False, and the log names the pot and the row with their
    currencies (#1574)."""
    _, pot = await _accounts(db_session, 1500.0, currency="USD")

    with caplog.at_level(logging.WARNING, logger=MATCHER):
        assert await reverse_pot_move(db_session, _row("d1645", -500.0), sign=-1) is False

    assert pot.balance == pytest.approx(1500.0, abs=MONEY_EPSILON)
    assert _logged(caplog) == [
        "Manual balance NOT moved back (no exchange rate): account=pot1645 (USD) txn=d1645 (EUR)"
    ]


async def test_a_pot_whose_balance_cannot_be_read_is_left_alone_and_not_blamed_on_a_rate(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """A euro pot and a euro row need no rate, but the pot's whole-cent twin is NULL: the move is not
    taken back, the step answers False, and the log says the balance is not readable rather than
    blaming an exchange rate that is not missing (#2117)."""
    await _accounts(db_session, 1500.0)
    await db_session.execute(text("UPDATE accounts SET balance_minor = NULL WHERE id = 'pot1645'"))

    with caplog.at_level(logging.WARNING, logger=MATCHER):
        assert await reverse_pot_move(db_session, _row("d1645", -500.0), sign=-1) is False

    assert (await db_session.execute(
        text("SELECT balance, balance_minor FROM accounts WHERE id = 'pot1645'")
    )).one() == (1500.0, None)
    assert _logged(caplog) == [
        "Manual balance NOT moved back (the balance is not readable): "
        "account=pot1645 (EUR) txn=d1645 (EUR)"
    ]



async def test_a_row_whose_amount_cannot_be_read_is_not_blamed_on_a_rate(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    """A euro row on a euro pot needs no rate, but the row keeps no move and its amount is no
    finite number: nothing is taken back, and the log says the row's amount is not readable
    (#2154)."""
    _, pot = await _accounts(db_session, 1500.0)

    with caplog.at_level(logging.WARNING, logger=MATCHER):
        assert await reverse_pot_move(db_session, _row("d1645", math.nan), sign=-1) is False

    assert pot.balance == pytest.approx(1500.0, abs=MONEY_EPSILON)
    assert _logged(caplog) == [
        "Manual balance NOT moved back (the row's amount is not readable): "
        "account=pot1645 (EUR) txn=d1645 (EUR)"
    ]


@pytest.mark.parametrize("kept", [None, -50000], ids=["converted-again", "kept-move"])
async def test_a_pot_whose_currency_is_no_code_is_not_blamed_on_a_rate(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture, kept: int | None
) -> None:
    """A pot whose currency is no ISO 4217 code: neither the kept move nor the row converted again
    reads in it, nothing is taken back, and the log says the account's currency is not readable
    rather than blaming a rate (#2154)."""
    _, pot = await _accounts(db_session, 1500.0, currency="€")
    row = _row("d1645", -500.0)
    row.moved_manual_minor_units = kept

    with caplog.at_level(logging.WARNING, logger=MATCHER):
        assert await reverse_pot_move(db_session, row, sign=-1) is False

    assert pot.balance == pytest.approx(1500.0, abs=MONEY_EPSILON)
    assert _logged(caplog) == [
        "Manual balance NOT moved back (the account's currency is not readable): "
        "account=pot1645 (€) txn=d1645 (EUR)"
    ]


async def test_a_pot_in_the_rows_own_currency_reads_no_rate(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A dollar row on a dollar pot needs no rate and reads none: the same currency is not touched
    (#1574), and the pass asks this for every move it makes."""
    _, pot = await _accounts(db_session, 1600.0, currency="USD")
    reads: list[AsyncSession] = []

    async def _load_rates(session: AsyncSession) -> dict[str, float]:
        reads.append(session)
        return {fx.BASE_CURRENCY: 1.0}

    monkeypatch.setattr(fx, "load_rates", _load_rates)
    row = _row("d1645", -100.0, currency="USD")

    assert await reverse_pot_move(db_session, row, sign=-1) is True

    assert pot.balance == pytest.approx(1500.0, abs=MONEY_EPSILON)
    assert reads == [], "a pot in the row's own currency read the rate table"


# ── reverse_manual_balance: a row typed by hand moved its own account ─────────


async def test_an_imported_row_on_a_hand_kept_account_gives_nothing_back(
    db_session: AsyncSession,
) -> None:
    """Only a row typed by hand moved its own account when it was made. A row imported onto a
    hand-kept account moved nothing there, so hiding it gives nothing back (#1340)."""
    _, pot = await _accounts(db_session, 1000.0)

    await reverse_manual_balance(db_session, _typed("imp_1645", "pot1645", -50.0), sign=-1)

    assert pot.balance == pytest.approx(1000.0, abs=MONEY_EPSILON)


async def test_a_row_typed_by_hand_on_a_linked_account_leaves_the_banks_figure(
    db_session: AsyncSession,
) -> None:
    """A linked account's balance is the bank's and never follows a row: hiding a row typed by
    hand on it gives nothing back (#1340)."""
    checking, _ = await _accounts(db_session, 1000.0)

    await reverse_manual_balance(db_session, _typed("manual_1645", "chk1645", -50.0), sign=-1)

    assert checking.balance == pytest.approx(2500.0, abs=MONEY_EPSILON)


async def test_hiding_a_row_typed_by_hand_puts_it_back_on_an_account_at_zero(
    db_session: AsyncSession,
) -> None:
    """20 in cash typed by hand took a hand-kept account from 20 to 0; hiding the row puts the 20
    back: 20, not 21."""
    _, pot = await _accounts(db_session, 0.0)

    await reverse_manual_balance(db_session, _typed("manual_1645", "pot1645", -20.0), sign=-1)

    assert pot.balance == pytest.approx(20.0, abs=MONEY_EPSILON)


# ── _same_currency: the two legs of a pair ────────────────────────────────────


def test_a_missing_currency_is_euro_on_either_leg() -> None:
    """A pair is in one currency (#1343). A leg with no currency is read as EUR, on the credit and
    on the debit alike, and "usd" is the same currency as "USD"."""

    def leg(currency: str | None) -> Transaction:
        return Transaction(currency=currency)

    assert _same_currency(leg(None), leg("EUR"))
    assert _same_currency(leg("EUR"), leg(None))
    assert _same_currency(leg("usd"), leg("USD"))
    assert not _same_currency(leg(None), leg("USD"))
