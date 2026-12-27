"""A card's number is never read out of a description (#1552; the owner, 25 September 2026).

A hand-kept card made from an ICS statement is known by the statement's customer number, kept where
an account's IBAN goes. The transfer matcher's last fallback finds own-account identifiers in a
row's free text, and found that number too: a payment whose description names it became a transfer
to the card by the text alone, one-sided or paired within the transfer window. ADR-0037 pairs a
card's settlement only through the card's settlement IBAN, so the fallback skips a card's
identifier. Another account's number that is not an IBAN is still read: the account form allows
one (an ING sub-savings number) for that reason.

The rows are built the way the sync and the statement reader store them, and no test sets
`is_internal_transfer` by hand.
"""

from datetime import date, timedelta

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

_CHECKING_IBAN = "NL01BANK0000000001"
# The issuer's collection account: nobody in the household holds it.
_ISSUER_IBAN = "NL91ABNA0417164300"
# What the import dialog keeps in `iban` for a card made from an ICS statement.
_CUSTOMER_NUMBER = "12345678901"
_PAID = 150.0
# A Tuesday; the card books the collection the next day.
_COLLECTION_DAY = date(2026, 8, 18)


async def _accounts(db: AsyncSession, *, settlement_iban: str | None = None) -> None:
    """A current account with a real IBAN, and a hand-kept card known by its customer number."""
    db.add_all(
        [
            Account(
                id="chk", iban=_CHECKING_IBAN, name="Betaalrekening", balance=1000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="checking",
            ),
            Account(
                id="card", iban=_CUSTOMER_NUMBER, name="Creditcard", balance=-_PAID,
                currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                manual_account_kind="card", settlement_iban=settlement_iban,
            ),
        ]
    )
    await db.flush()


def _collection(counterparty_iban: str | None) -> Transaction:
    """The issuer collects the card's balance from the current account, naming the customer."""
    return Transaction(
        id="collection",
        account_id="chk",
        booking_date=_COLLECTION_DAY,
        value_date=_COLLECTION_DAY,
        amount=-_PAID,
        currency="EUR",
        counterparty_name="INTERNATIONAL CARD SERVICES",
        counterparty_iban=counterparty_iban,
        description=f"ICS klantnummer {_CUSTOMER_NUMBER} incasso saldo",
    )


async def test_a_collection_naming_the_customer_number_is_no_one_sided_transfer(
    db_session: AsyncSession,
) -> None:
    """No counterparty IBAN, the customer number in the description: the one-sided pass read the
    number as the card's identifier and flagged the collection internal. Without the card's own row
    of it, ADR-0037 says it is spending, and it stays spending."""
    await _accounts(db_session)
    db_session.add(_collection(counterparty_iban=None))
    await db_session.flush()

    await match_internal_transfers(db_session)

    collection = await db_session.get(Transaction, "collection")
    assert collection is not None
    assert collection.is_internal_transfer is False
    assert collection.matched_transfer_id is None


@pytest.mark.parametrize(("settlement_iban", "paired"), [(None, False), (_ISSUER_IBAN, True)])
async def test_the_cards_row_pairs_through_the_settlement_iban_and_never_the_number(
    db_session: AsyncSession, settlement_iban: str | None, paired: bool
) -> None:
    """The collection names the issuer's IBAN and the customer number, and the card books it the
    next day. Without a settlement IBAN the text fallback paired the two by the number, inside the
    two-day transfer window; now they stay apart. With the settlement IBAN the import proposes
    (#1553), ADR-0037's own path pairs them, as it did before."""
    await _accounts(db_session, settlement_iban=settlement_iban)
    card_day = _COLLECTION_DAY + timedelta(days=1)
    db_session.add_all(
        [
            _collection(counterparty_iban=_ISSUER_IBAN),
            Transaction(
                id="card_row",
                account_id="card",
                booking_date=card_day,
                value_date=card_day,
                amount=_PAID,
                currency="EUR",
                counterparty_name="GEINCASSEERD VORIG SALDO",
                description="GEINCASSEERD VORIG SALDO",
            ),
        ]
    )
    await db_session.flush()

    await match_internal_transfers(db_session)

    collection = await db_session.get(Transaction, "collection")
    card_row = await db_session.get(Transaction, "card_row")
    assert collection is not None and card_row is not None
    assert collection.is_internal_transfer is paired
    assert card_row.is_internal_transfer is paired
    assert collection.matched_transfer_id == ("card_row" if paired else None)


async def test_another_accounts_number_that_is_no_iban_is_still_read(
    db_session: AsyncSession,
) -> None:
    """The rule is about cards. A hand-kept savings account known by a number that is not an IBAN
    is still found in a description, as before; pinned so the card rule never widens to every such
    number."""
    await _accounts(db_session)
    db_session.add(
        Account(
            id="sub", iban="B77401964", name="Buffer", balance=0.0, currency="EUR",
            is_active=True, is_manual=True, is_own_account=True, manual_account_kind="savings",
            # Stated after the transfer, so the pass leaves the balance alone (#626).
            balance_as_of=date(2026, 9, 1),
        )
    )
    db_session.add(
        Transaction(
            id="to_sub", account_id="chk", booking_date=_COLLECTION_DAY,
            value_date=_COLLECTION_DAY, amount=-50.0, currency="EUR",
            description="Overboeking naar B77401964",
        )
    )
    await db_session.flush()

    await match_internal_transfers(db_session)

    moved = await db_session.get(Transaction, "to_sub")
    assert moved is not None
    assert moved.is_internal_transfer is True


async def test_a_card_known_by_a_real_iban_is_still_read(db_session: AsyncSession) -> None:
    """The rule is the customer number, as the owner decided, and nothing wider: a card whose
    identifier is a real IBAN is still found in a description, as before."""
    db_session.add_all(
        [
            Account(
                id="chk", iban=_CHECKING_IBAN, name="Betaalrekening", balance=1000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="checking",
            ),
            Account(
                id="card", iban="NL55CARD0000000055", name="Kaart", balance=0.0,
                currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                manual_account_kind="card", balance_as_of=date(2026, 9, 1),
            ),
            Transaction(
                id="to_card", account_id="chk", booking_date=_COLLECTION_DAY,
                value_date=_COLLECTION_DAY, amount=-50.0, currency="EUR",
                description="Overboeking naar NL55CARD0000000055",
            ),
        ]
    )
    await db_session.flush()

    await match_internal_transfers(db_session)

    moved = await db_session.get(Transaction, "to_card")
    assert moved is not None
    assert moved.is_internal_transfer is True
