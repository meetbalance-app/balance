"""The pass for two own accounts without an IBAN, condition by condition, and the small steps the
matcher moves a pot with (#1795, #1849).

`test_transfer_matcher_without_iban.py` holds what the pass is for. The mutation run of 19 October
2026 left 61 mutants of `_match_without_iban` and its helpers alive. Here each condition gets the
rows that need it: the last day of each window, a transfer of fifty cents, a row of nothing beside
one below half a cent (on either side), a debit without the words beside a credit that has them, a
credit the reader confirmed (with and without a link of their own),
a credit the reader said is none beside the real one, a debit an earlier run or the reader settled
beside a fresh one, a pending credit beside the booked one, an account with an IBAN or kept by hand
on either side, a debit without a partner or whose link lost a race before one with a partner, a
debit too large for its whole-minor-unit twin, two pairs in one run, and the two log lines. Beside
them, `_says_transfer` and `_resolve_target_accounts_from_text` reading the name and the
description as one text, what `_why_not_moved` blames, `_shift` on a balance in Python and in SQL,
a coin row converted for a pot (`_in_pot_currency`) and a move made before the kept-move column
given back into a dollar pot (`moved_by`).

Seven of the 61 change nothing the code does, so no test here reads them. Five more were named
here as such until 8 November 2026 (#2692): `amount <= 0`, `amount < 1` or no test for `amount < 0`
on the debits, and `amount >= 0` or no test for `amount > 0` on the credits. The buckets are keyed
by whole cents, not by the amount, so a row of 0.00 read as a leg finds the row below half a cent on
the other side, and the two tests of a row of nothing kill all five. The seven, and one the pot
move's restamp added since (#1852):
  * `"XXXX"` for `""` in the status' coalesce: neither is a pending status;
  * `credit.account_id or "XXXX"` for `or ""`: every credit is on an account of `kinds`, never None;
  * `"eur"` for `"EUR"` in `_code`: it is upper-cased the next moment;
  * `cast(None, ...)` for `cast(CursorResult[Any], ...)` in `_shift` and `_write_if`, and
    `cast(None, ...)` for `cast(Table, ...)`: `cast` is a no-op at run time;
  * `synchronize_session=None` for `False` in `_shift`: SQLAlchemy reads both as "do not
    synchronise";
  * `followers=None` for `followers=False` in `_shift`'s restamp: `restamp_sql` reads it as a truth
    value, so None restamps no follower either. `followers=True` does, and
    `test_core_writers_write_their_twins.py` sees each follower written.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import transfer_matcher
from app.services.transfer_matcher import (
    CARD_SETTLEMENT_WINDOW_DAYS,
    _in_pot_currency,
    _resolve_target_accounts_from_text,
    _says_transfer,
    _shift,
    _why_not_moved,
    moved_by,
)
from tests.test_transfer_matcher_without_iban import (
    _CARD,
    _CHECKING,
    _DAY,
    _SAVINGS,
    _WINDOW,
    _accounts,
    _match,
    _pair,
    _row,
)

pytestmark = pytest.mark.asyncio

MATCHER = "app.services.transfer_matcher"


def _flagged(
    db: AsyncSession,
    tid: str,
    account_id: str,
    amount: float,
    description: str,
    *,
    internal: bool,
    override: bool,
    matched: str | None = None,
) -> None:
    """A row an earlier run or the reader already settled: its two flags and any link as given."""
    db.add(
        Transaction(
            id=tid,
            account_id=account_id,
            booking_date=_DAY,
            value_date=_DAY,
            amount=amount,
            currency="USD",
            counterparty_name=description,
            description=description,
            raw_payload={"status": "BOOK"},
            is_internal_transfer=internal,
            is_manual_override=override,
            matched_transfer_id=matched,
        )
    )


async def test_the_last_day_of_each_window_still_pairs_and_both_pairs_are_counted(
    db_session: AsyncSession,
) -> None:
    await _accounts(db_session)
    _row(db_session, "sfin_out", _CHECKING, -250.0, _DAY, "Online Transfer to SAV")
    _row(
        db_session,
        "sfin_in",
        _SAVINGS,
        250.0,
        _DAY + timedelta(days=_WINDOW),
        "Online Transfer from CHK",
    )
    _row(db_session, "sfin_pay", _CHECKING, -99.0, _DAY, "CARD AUTOPAY")
    _row(
        db_session,
        "sfin_got",
        _CARD,
        99.0,
        _DAY + timedelta(days=CARD_SETTLEMENT_WINDOW_DAYS),
        "PAYMENT THANK YOU",
    )
    await db_session.commit()

    assert await _match(db_session) == 2
    assert await _pair(db_session, "sfin_out") == (True, "sfin_in")
    assert await _pair(db_session, "sfin_pay") == (True, "sfin_got")


async def test_a_transfer_of_fifty_cents_pairs(db_session: AsyncSession) -> None:
    await _accounts(db_session)
    _row(db_session, "sfin_out", _CHECKING, -0.5, _DAY, "Online Transfer to SAV")
    _row(db_session, "sfin_in", _SAVINGS, 0.5, _DAY, "Online Transfer from CHK")
    await db_session.commit()

    assert await _match(db_session) == 1
    assert await _pair(db_session, "sfin_in") == (True, "sfin_out")


async def test_a_row_of_nothing_is_no_debit_beside_a_credit_below_a_cent(
    db_session: AsyncSession,
) -> None:
    """A row of 0.00 moves no money, so it is no leg of a transfer, whatever its words say. The pass
    keys a credit by its whole cents, and a credit below half a cent is 0 of them, the key a debit
    of nothing would look up: only the test that a debit is below zero keeps the two apart."""
    await _accounts(db_session)
    _row(db_session, "sfin_zero", _CHECKING, 0.0, _DAY, "Online Transfer to SAV")
    _row(db_session, "sfin_dust", _SAVINGS, 0.004, _DAY, "Online Transfer from CHK")
    await db_session.commit()
    dust = await db_session.get(Transaction, "sfin_dust")
    assert dust is not None and dust.amount_minor == 0, "the instrument: a credit of no whole cent"

    assert await _match(db_session) == 0
    assert await _pair(db_session, "sfin_zero") == (False, None)
    assert await _pair(db_session, "sfin_dust") == (False, None)


async def test_a_row_of_nothing_is_no_credit_beside_a_debit_below_a_cent(
    db_session: AsyncSession,
) -> None:
    """The mirror: a row of 0.00 is no credit either, so a debit below half a cent, whose key is 0
    whole cents too, finds no partner in it."""
    await _accounts(db_session)
    _row(db_session, "sfin_dust", _CHECKING, -0.004, _DAY, "Online Transfer to SAV")
    _row(db_session, "sfin_zero", _SAVINGS, 0.0, _DAY, "Online Transfer from CHK")
    await db_session.commit()
    dust = await db_session.get(Transaction, "sfin_dust")
    assert dust is not None and dust.amount_minor == 0, "the instrument: a debit of no whole cent"

    assert await _match(db_session) == 0
    assert await _pair(db_session, "sfin_dust") == (False, None)
    assert await _pair(db_session, "sfin_zero") == (False, None)


async def test_a_debit_without_the_words_stays_spending(db_session: AsyncSession) -> None:
    """The mirror of `test_one_side_saying_payment_is_not_enough`: here the credit has the words."""
    await _accounts(db_session)
    _row(db_session, "sfin_shop", _CHECKING, -25.0, _DAY, "TARGET 00012345 BROOKLYN NY")
    _row(db_session, "sfin_got", _CARD, 25.0, _DAY, "AUTOMATIC PAYMENT - THANK YOU")
    await db_session.commit()

    assert await _match(db_session) == 0
    assert await _pair(db_session, "sfin_shop") == (False, None)
    assert await _pair(db_session, "sfin_got") == (False, None)


async def test_a_credit_the_reader_confirmed_pairs_and_gets_the_link(
    db_session: AsyncSession,
) -> None:
    await _accounts(db_session)
    _row(db_session, "sfin_out", _CHECKING, -250.0, _DAY, "Online Transfer to SAV")
    _flagged(
        db_session,
        "sfin_in",
        _SAVINGS,
        250.0,
        "Online Transfer from CHK",
        internal=True,
        override=True,
    )
    await db_session.commit()

    assert await _match(db_session) == 1
    assert await _pair(db_session, "sfin_out") == (True, "sfin_in")
    assert await _pair(db_session, "sfin_in") == (True, "sfin_out")


async def test_a_credit_the_reader_linked_keeps_their_link(db_session: AsyncSession) -> None:
    await _accounts(db_session)
    _row(db_session, "sfin_coffee", _CHECKING, -5.0, _DAY, "BLUE BOTTLE COFFEE")
    _row(db_session, "sfin_out", _CHECKING, -250.0, _DAY, "Online Transfer to SAV")
    _flagged(
        db_session,
        "sfin_in",
        _SAVINGS,
        250.0,
        "Online Transfer from CHK",
        internal=True,
        override=True,
        matched="sfin_coffee",
    )
    await db_session.commit()

    assert await _match(db_session) == 1
    assert await _pair(db_session, "sfin_out") == (True, "sfin_in")
    assert await _pair(db_session, "sfin_in") == (True, "sfin_coffee")


async def test_a_credit_the_reader_said_is_none_is_no_candidate(db_session: AsyncSession) -> None:
    """The card's credit has the words and the amount, but the reader said it is no transfer: the
    savings credit is the debit's one partner, not one of two."""
    await _accounts(db_session)
    _row(db_session, "sfin_out", _CHECKING, -300.0, _DAY, "ONLINE TRANSFER TO SAV")
    _row(db_session, "sfin_save", _SAVINGS, 300.0, _DAY, "TRANSFER FROM CHECKING")
    _flagged(
        db_session, "sfin_card", _CARD, 300.0, "PAYMENT THANK YOU", internal=False, override=True
    )
    await db_session.commit()

    assert await _match(db_session) == 1
    assert await _pair(db_session, "sfin_out") == (True, "sfin_save")
    assert await _pair(db_session, "sfin_card") == (False, None)


@pytest.mark.parametrize(
    ("internal", "override"),
    [(True, False), (False, True)],
    ids=["an_earlier_run_flagged_it", "the_reader_said_it_is_none"],
)
async def test_a_settled_debit_is_no_rival_for_the_credit(
    db_session: AsyncSession, internal: bool, override: bool
) -> None:
    await _accounts(db_session)
    _flagged(
        db_session,
        "sfin_old",
        _CHECKING,
        -300.0,
        "ONLINE PAYMENT TO CARD",
        internal=internal,
        override=override,
    )
    _row(db_session, "sfin_new", _CHECKING, -300.0, _DAY, "CHASE CREDIT CRD AUTOPAY")
    _row(db_session, "sfin_got", _CARD, 300.0, _DAY, "AUTOMATIC PAYMENT - THANK YOU")
    await db_session.commit()

    assert await _match(db_session) == 1
    assert await _pair(db_session, "sfin_new") == (True, "sfin_got")
    assert await _pair(db_session, "sfin_old") == (internal, None)


async def test_a_pending_credit_is_no_rival_for_the_booked_one(db_session: AsyncSession) -> None:
    await _accounts(db_session)
    _row(db_session, "sfin_pay", _CHECKING, -40.0, _DAY, "ONLINE TRANSFER TO SAV")
    _row(db_session, "sfin_held", _CARD, 40.0, _DAY, "PAYMENT THANK YOU", status="PDNG")
    _row(db_session, "sfin_save", _SAVINGS, 40.0, _DAY, "TRANSFER FROM CHECKING")
    await db_session.commit()

    assert await _match(db_session) == 1
    assert await _pair(db_session, "sfin_pay") == (True, "sfin_save")
    assert await _pair(db_session, "sfin_held") == (False, None)


async def test_an_account_with_an_iban_is_not_read_by_its_words_even_without_a_counterparty(
    db_session: AsyncSession,
) -> None:
    """`test_an_account_with_an_iban_keeps_its_own_rules` with no counterparty IBAN on the row: the
    account's own IBAN keeps it out of this pass."""
    db_session.add_all(
        [
            Account(
                id="nl-checking",
                iban="NL01 BANK 0000 0000 01",
                name="Betaalrekening",
                balance=0.0,
                currency="USD",
                is_active=True,
                is_manual=False,
                is_own_account=True,
                manual_account_kind="checking",
            ),
            Account(
                id=_CARD,
                iban=_CARD,
                name="Sapphire Preferred",
                balance=0.0,
                currency="USD",
                is_active=True,
                is_manual=False,
                is_own_account=True,
                manual_account_kind="card",
            ),
        ]
    )
    await db_session.flush()
    _row(db_session, "eb_pay", "nl-checking", -150.0, _DAY, "PAYMENT CREDIT CARD")
    _row(db_session, "eb_got", _CARD, 150.0, _DAY, "PAYMENT THANK YOU")
    await db_session.commit()

    assert await _match(db_session) == 0
    assert await _pair(db_session, "eb_pay") == (False, None)
    assert await _pair(db_session, "eb_got") == (False, None)


async def test_an_account_kept_by_hand_is_not_read_by_its_words(db_session: AsyncSession) -> None:
    await _accounts(db_session)
    db_session.add(
        Account(
            id="jar",
            iban="MANUAL-JAR-0001",
            name="Envelope jar",
            balance=0.0,
            currency="USD",
            is_active=True,
            is_manual=True,
            is_own_account=True,
            manual_account_kind="cash",
        )
    )
    await db_session.flush()
    _row(db_session, "sfin_out", _CHECKING, -60.0, _DAY, "ONLINE TRANSFER")
    _row(db_session, "jar_in", "jar", 60.0, _DAY, "TRANSFER IN")
    await db_session.commit()

    assert await _match(db_session) == 0
    assert await _pair(db_session, "sfin_out") == (False, None)
    assert await _pair(db_session, "jar_in") == (False, None)


async def test_a_debit_without_a_partner_does_not_end_the_pass(db_session: AsyncSession) -> None:
    """The debit with a partner lies between two without one, in the order they were written and
    by id, so whichever order the rows are read in, one without a partner comes before it."""
    await _accounts(db_session)
    _row(db_session, "sfin_a", _CHECKING, -11.0, _DAY, "ONLINE TRANSFER TO SAV")
    _row(db_session, "sfin_b", _CHECKING, -250.0, _DAY, "ONLINE TRANSFER TO SAV")
    _row(db_session, "sfin_c", _CHECKING, -13.0, _DAY, "ONLINE TRANSFER TO SAV")
    _row(db_session, "sfin_in", _SAVINGS, 250.0, _DAY, "TRANSFER FROM CHECKING")
    await db_session.commit()

    assert await _match(db_session) == 1
    assert await _pair(db_session, "sfin_b") == (True, "sfin_in")


async def test_a_link_lost_to_the_reader_does_not_end_the_pass(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first pair's debit is marked by the reader between the read and the write: that pair is
    not linked, and the other pair still is."""
    await _accounts(db_session)
    _row(db_session, "sfin_out", _CHECKING, -250.0, _DAY, "Online Transfer to SAV")
    _row(db_session, "sfin_in", _SAVINGS, 250.0, _DAY, "Online Transfer from CHK")
    _row(db_session, "sfin_pay", _CHECKING, -99.0, _DAY, "CARD AUTOPAY")
    _row(db_session, "sfin_got", _CARD, 99.0, _DAY, "PAYMENT THANK YOU")
    await db_session.commit()

    link = transfer_matcher._link
    raced: list[str] = []

    async def the_reader_marks_the_first(
        session: AsyncSession, debit: Transaction, credit: Transaction
    ) -> bool:
        if not raced:
            raced.append(debit.id)
            await session.execute(
                update(Transaction)
                .where(Transaction.id == debit.id)
                .values(is_manual_override=True)
            )
        return await link(session, debit, credit)

    monkeypatch.setattr(transfer_matcher, "_link", the_reader_marks_the_first)

    assert await _match(db_session) == 1
    pairs = {"sfin_out": "sfin_in", "sfin_pay": "sfin_got"}
    (lost,) = raced
    (kept,) = set(pairs) - {lost}
    assert await _pair(db_session, lost) == (False, None)
    assert await _pair(db_session, pairs[lost]) == (False, None)
    assert await _pair(db_session, kept) == (True, pairs[kept])


async def test_a_debit_beyond_its_twin_is_passed_over(db_session: AsyncSession) -> None:
    """A figure too large for a double to hold in whole cents has no twin (`amount_minor` NULL):
    it is no candidate, and the pass goes on to the pair beside it."""
    await _accounts(db_session)
    _row(db_session, "sfin_huge", _CHECKING, -1e14, _DAY, "ONLINE TRANSFER TO SAV")
    _row(db_session, "sfin_out", _CHECKING, -250.0, _DAY, "ONLINE TRANSFER TO SAV")
    _row(db_session, "sfin_in", _SAVINGS, 250.0, _DAY, "TRANSFER FROM CHECKING")
    await db_session.commit()

    assert await _match(db_session) == 1
    assert await _pair(db_session, "sfin_out") == (True, "sfin_in")
    assert await _pair(db_session, "sfin_huge") == (False, None)


async def test_the_pass_names_the_rows_it_links_and_the_debit_it_will_not_guess_for(
    db_session: AsyncSession, caplog: pytest.LogCaptureFixture
) -> None:
    await _accounts(db_session)
    _row(db_session, "sfin_pay", _CHECKING, -300.0, _DAY, "ONLINE TRANSFER TO XXXX")
    _row(db_session, "sfin_card", _CARD, 300.0, _DAY, "PAYMENT THANK YOU")
    _row(db_session, "sfin_save", _SAVINGS, 300.0, _DAY, "TRANSFER FROM CHECKING")
    _row(db_session, "sfin_out", _CHECKING, -250.0, _DAY, "Online Transfer to SAV")
    _row(db_session, "sfin_in", _SAVINGS, 250.0, _DAY, "Online Transfer from CHK")
    await db_session.commit()

    with caplog.at_level(logging.DEBUG, logger=MATCHER):
        assert await _match(db_session) == 1

    said = [(r.levelno, r.getMessage()) for r in caplog.records if r.name == MATCHER]
    assert (
        logging.INFO,
        "transfer_matcher: no pair without an IBAN for sfin_pay — more than one candidate",
    ) in said
    assert (logging.DEBUG, "Internal transfer linked without an IBAN: sfin_out ↔ sfin_in") in said


async def test_the_words_may_open_the_description_after_a_name() -> None:
    """The name and the description are read as one text, a space between them."""
    row = Transaction(counterparty_name="CHASE", description="PAYMENT TO CARD ...4417")
    assert _says_transfer(row) is True


async def test_an_account_name_may_run_from_the_name_into_the_description() -> None:
    found = _resolve_target_accounts_from_text(
        counterparty_name="Premier",
        description="Savings ...0003",
        account_ibans={},
        account_names={_SAVINGS: "premier savings"},
    )
    assert found == {_SAVINGS}


async def test_what_no_move_is_blamed_on() -> None:
    pot = Account(id="pot", name="Savings", currency="EUR")
    assert _why_not_moved(pot) == "no exchange rate"
    assert _why_not_moved(pot, Transaction(amount=-10.0, currency="EUR")) == "no exchange rate"
    unreadable = Transaction(amount=-10.0, currency="E1")
    assert _why_not_moved(pot, unreadable) == "the row's amount is not readable"


@pytest.mark.parametrize(
    ("balance", "currency", "moved", "after"),
    [(0.0, "EUR", Decimal("10.00"), 10.0), (100.0, "JPY", Decimal("5"), 105.0)],
    ids=["from_zero", "yen"],
)
async def test_a_balance_not_yet_in_the_database_moves_in_python(
    db_session: AsyncSession, balance: float, currency: str, moved: Decimal, after: float
) -> None:
    pot = Account(id="pot", name="Savings", balance=balance, currency=currency)
    assert await _shift(db_session, pot, Money(moved, currency), 1) is True
    assert pot.balance == after


async def test_a_balance_in_no_readable_currency_is_not_moved(db_session: AsyncSession) -> None:
    pot = Account(id="pot", name="Savings", balance=5.0, currency="EURO")
    assert await _shift(db_session, pot, Money(Decimal("10.00"), "EUR"), 1) is False
    assert pot.balance == 5.0


async def test_a_move_in_sql_reads_back_the_balance_alone(db_session: AsyncSession) -> None:
    """The balance is read back from the database; a change the session holds on another column
    of the account is not thrown away by it."""
    pot = Account(
        id="pot",
        iban="MANUAL-POT-0001",
        name="Savings",
        balance=100.0,
        currency="EUR",
        is_active=True,
        is_manual=True,
        is_own_account=True,
    )
    db_session.add(pot)
    await db_session.commit()
    pot.name = "Holiday savings"

    assert await _shift(db_session, pot, Money(Decimal("10.00"), "EUR"), 1) is True
    assert pot.balance == 110.0
    assert pot.name == "Holiday savings"


async def test_a_coin_row_moves_a_euro_pot_at_its_price(db_session: AsyncSession) -> None:
    db_session.add(ExchangeRate(currency="BTC", rate=50000.0, source="coingecko"))
    await db_session.commit()
    pot = Account(id="pot", name="Savings", currency="EUR")
    row = Transaction(amount=0.01, currency="BTC", booking_date=_DAY)

    assert await _in_pot_currency(db_session, row, pot) == Money(Decimal("500.00"), "EUR")


async def test_an_old_move_into_a_dollar_pot_is_given_back_at_its_quote(
    db_session: AsyncSession,
) -> None:
    """A move made before the kept-move column (`moved_manual_minor_units` None) is converted again
    at the day's rate; into a pot that is not in euros that needs the pot's own quote."""
    db_session.add(ExchangeRate(currency="USD", rate=0.80, quote="1.25", source="ecb"))
    await db_session.commit()
    pot = Account(id="pot", name="Savings", currency="USD")
    row = Transaction(amount=-100.0, currency="EUR", booking_date=date(2026, 5, 20))

    assert await moved_by(db_session, row, pot) == Money(Decimal("-125.00"), "USD")
