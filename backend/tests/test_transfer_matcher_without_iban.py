"""Two own accounts that carry no IBAN pair their transfer too (#1795).

MEASURED FIRST, on the code before this pass existed: a payment from a checking account to the
card's own account, each synced through SimpleFIN Bridge, stood as two rows the matcher never
linked. American bank data carries no IBAN on either side, so every route the matcher had into a
pair was closed: the counterparty IBAN (none), the settlement IBAN a reader sets on a card (#1553,
none to set), the counterparty's name (the bank's text, not the account's name) and the reverse
cross-reference (no IBAN to name). The payment counted as spending on the checking account and as
income on the card.

THE RULE, conservative on purpose (R1: a silent wrong pair is worse than a visible missed one): a
debit and a credit on two different own, synced accounts that both carry no IBAN, neither row
naming a counterparty IBAN, the same amount to the cent in the same currency, booked within the
window (the card settlement's four days when the credit lands on a card), both rows booked rather
than pending, and BOTH rows saying they are a transfer or a payment in their own words. Each row
must have exactly one such partner; two candidates is a guess, and the pass does not guess.

Accounts with an IBAN keep the rules they had: an issuer's IBAN on a checking row still pairs only
through the card's settlement IBAN (ADR-0037).
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.transfer_matcher import CARD_SETTLEMENT_WINDOW_DAYS, match_internal_transfers

pytestmark = pytest.mark.asyncio

# What the SimpleFIN sync stores where an IBAN goes: a UUID, the shape a provider's uid has.
_CHECKING = "0b0b0b0b-1111-4222-8333-000000000001"
_CARD = "0b0b0b0b-1111-4222-8333-000000000002"
_SAVINGS = "0b0b0b0b-1111-4222-8333-000000000003"
_WINDOW = 2
_DAY = date(2026, 8, 18)


async def _accounts(db: AsyncSession, *, card_kind: str | None = "card") -> None:
    db.add_all(
        [
            Account(id=_CHECKING, iban=_CHECKING, name="TOTAL CHECKING", balance=0.0, currency="USD",
                    is_active=True, is_manual=False, is_own_account=True,
                    manual_account_kind="checking"),
            Account(id=_CARD, iban=_CARD, name="Sapphire Preferred", balance=-812.4, currency="USD",
                    is_active=True, is_manual=False, is_own_account=True,
                    manual_account_kind=card_kind),
            Account(id=_SAVINGS, iban=_SAVINGS, name="Premier Savings", balance=0.0, currency="USD",
                    is_active=True, is_manual=False, is_own_account=True,
                    manual_account_kind="savings"),
        ]
    )
    await db.flush()


def _row(
    db: AsyncSession,
    tid: str,
    account_id: str,
    amount: float,
    day: date,
    description: str,
    *,
    currency: str = "USD",
    counterparty_iban: str | None = None,
    status: str = "BOOK",
) -> None:
    db.add(
        Transaction(
            id=tid, account_id=account_id, booking_date=day, value_date=day, amount=amount,
            currency=currency, counterparty_name=description, description=description,
            counterparty_iban=counterparty_iban, raw_payload={"status": status},
            is_internal_transfer=False, is_manual_override=False,
        )
    )


async def _match(db: AsyncSession) -> int:
    matched = await match_internal_transfers(db, timeframe_days=_WINDOW, adjust_manual_balances=False)
    await db.commit()
    return matched


async def _pair(db: AsyncSession, tid: str) -> tuple[bool, str | None]:
    row = await db.get(Transaction, tid)
    assert row is not None
    await db.refresh(row)
    return row.is_internal_transfer, row.matched_transfer_id


async def test_a_card_payment_between_two_accounts_without_iban_is_a_transfer(
    db_session: AsyncSession,
) -> None:
    await _accounts(db_session)
    _row(db_session, "sfin_pay", _CHECKING, -512.34, _DAY, "CHASE CREDIT CRD AUTOPAY")
    _row(db_session, "sfin_got", _CARD, 512.34, _DAY + timedelta(days=3),
         "AUTOMATIC PAYMENT - THANK YOU")
    await db_session.commit()

    assert await _match(db_session) == 1
    assert await _pair(db_session, "sfin_pay") == (True, "sfin_got")
    assert await _pair(db_session, "sfin_got") == (True, "sfin_pay")


async def test_a_transfer_to_savings_without_iban_is_a_transfer(db_session: AsyncSession) -> None:
    await _accounts(db_session)
    _row(db_session, "sfin_out", _CHECKING, -250.0, _DAY, "Online Transfer to SAV ...0003")
    _row(db_session, "sfin_in", _SAVINGS, 250.0, _DAY, "Online Transfer from CHK ...0001")
    await db_session.commit()

    await _match(db_session)
    assert await _pair(db_session, "sfin_out") == (True, "sfin_in")
    assert await _pair(db_session, "sfin_in") == (True, "sfin_out")


async def test_a_purchase_and_a_refund_of_one_amount_stay_two_rows(db_session: AsyncSession) -> None:
    """The same figure on two accounts is not a transfer when neither row says it is one."""
    await _accounts(db_session)
    _row(db_session, "sfin_shop", _CHECKING, -25.0, _DAY, "TARGET 00012345 BROOKLYN NY")
    _row(db_session, "sfin_refund", _CARD, 25.0, _DAY, "AMAZON MKTPLACE REFUND")
    await db_session.commit()

    assert await _match(db_session) == 0
    assert await _pair(db_session, "sfin_shop") == (False, None)
    assert await _pair(db_session, "sfin_refund") == (False, None)


async def test_one_side_saying_payment_is_not_enough(db_session: AsyncSession) -> None:
    await _accounts(db_session)
    _row(db_session, "sfin_bill", _CHECKING, -80.0, _DAY, "CON ED PAYMENT")
    _row(db_session, "sfin_refund", _CARD, 80.0, _DAY, "STAPLES RETURN")
    await db_session.commit()

    await _match(db_session)
    assert await _pair(db_session, "sfin_bill") == (False, None)


async def test_two_candidates_is_a_guess_and_stays_unpaired(db_session: AsyncSession) -> None:
    await _accounts(db_session)
    _row(db_session, "sfin_pay", _CHECKING, -300.0, _DAY, "ONLINE TRANSFER TO XXXX")
    _row(db_session, "sfin_card", _CARD, 300.0, _DAY, "PAYMENT THANK YOU")
    _row(db_session, "sfin_save", _SAVINGS, 300.0, _DAY, "TRANSFER FROM CHECKING")
    await db_session.commit()

    await _match(db_session)
    for tid in ("sfin_pay", "sfin_card", "sfin_save"):
        assert await _pair(db_session, tid) == (False, None)


async def test_two_payments_for_one_credit_is_a_guess_too(db_session: AsyncSession) -> None:
    await _accounts(db_session)
    _row(db_session, "sfin_first", _CHECKING, -300.0, _DAY, "ONLINE TRANSFER TO SAV")
    _row(db_session, "sfin_second", _CHECKING, -300.0, _DAY + timedelta(days=1), "ONLINE TRANSFER TO SAV")
    _row(db_session, "sfin_save", _SAVINGS, 300.0, _DAY, "TRANSFER FROM CHECKING")
    await db_session.commit()

    assert await _match(db_session) == 0


async def test_outside_the_window_is_not_the_same_payment(db_session: AsyncSession) -> None:
    await _accounts(db_session)
    _row(db_session, "sfin_out", _CHECKING, -250.0, _DAY, "Online Transfer to SAV")
    _row(db_session, "sfin_in", _SAVINGS, 250.0, _DAY + timedelta(days=_WINDOW + 1),
         "Online Transfer from CHK")
    # The card's own window is wider, and ends too.
    _row(db_session, "sfin_pay", _CHECKING, -99.0, _DAY, "CARD AUTOPAY")
    _row(db_session, "sfin_got", _CARD, 99.0, _DAY + timedelta(days=CARD_SETTLEMENT_WINDOW_DAYS + 1),
         "PAYMENT THANK YOU")
    await db_session.commit()

    assert await _match(db_session) == 0


async def test_a_pending_row_waits_for_its_booking(db_session: AsyncSession) -> None:
    """A pending row is replaced by its booking under another id, which would leave the pair
    pointing at a hidden row; the booking pairs when it arrives."""
    await _accounts(db_session)
    _row(db_session, "sfin_pay", _CHECKING, -40.0, _DAY, "CARD AUTOPAY", status="PDNG")
    _row(db_session, "sfin_got", _CARD, 40.0, _DAY, "PAYMENT THANK YOU")
    await db_session.commit()

    assert await _match(db_session) == 0


async def test_two_currencies_are_not_one_transfer(db_session: AsyncSession) -> None:
    await _accounts(db_session)
    _row(db_session, "sfin_out", _CHECKING, -250.0, _DAY, "Online Transfer to SAV")
    _row(db_session, "sfin_in", _SAVINGS, 250.0, _DAY, "Online Transfer from CHK", currency="CAD")
    await db_session.commit()

    assert await _match(db_session) == 0


async def test_an_account_with_an_iban_keeps_its_own_rules(db_session: AsyncSession) -> None:
    """A European current account paying a card's issuer pairs only through the card's settlement
    IBAN (ADR-0037); the words on the rows do not open another way in."""
    db_session.add_all(
        [
            Account(id="nl-checking", iban="NL01BANK0000000001", name="Betaalrekening",
                    balance=0.0, currency="EUR", is_active=True, is_manual=False,
                    is_own_account=True, manual_account_kind="checking"),
            Account(id=_CARD, iban=_CARD, name="ICS Visa", balance=0.0, currency="EUR",
                    is_active=True, is_manual=False, is_own_account=True,
                    manual_account_kind="card"),
        ]
    )
    await db_session.flush()
    _row(db_session, "eb_pay", "nl-checking", -150.0, _DAY, "PAYMENT CREDIT CARD",
         currency="EUR", counterparty_iban="NL99ICSB0000000099")
    _row(db_session, "eb_got", _CARD, 150.0, _DAY, "PAYMENT THANK YOU", currency="EUR")
    await db_session.commit()

    await _match(db_session)
    assert await _pair(db_session, "eb_pay") == (False, None)
    assert await _pair(db_session, "eb_got") == (False, None)


async def test_a_row_naming_a_counterparty_iban_is_not_read_by_its_words(
    db_session: AsyncSession,
) -> None:
    await _accounts(db_session)
    _row(db_session, "sfin_out", _CHECKING, -250.0, _DAY, "WIRE TRANSFER",
         counterparty_iban="GB33BUKB20201555555555")
    _row(db_session, "sfin_in", _SAVINGS, 250.0, _DAY, "TRANSFER FROM CHK")
    await db_session.commit()

    assert await _match(db_session) == 0
