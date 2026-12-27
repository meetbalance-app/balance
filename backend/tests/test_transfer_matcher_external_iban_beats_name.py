"""A counterparty IBAN that is present and not ours means the money left (#1625).

When the IBAN on a row does not resolve to an own account, the matcher falls back on the
counterparty NAME. That fallback is for providers that send no counterparty IBAN at all, and it also
ran when the bank did send one naming someone else: a payment of 40 to a stranger's IBAN under the
name "Emma" became a transfer to the hand-kept pot called "Emma". The expense left spending and the
pot rose from 500 to 540. The one-sided pass's free-text fallback already read a present external
IBAN as external; the name fallback of both passes reads it so now.

The rows are built the way the sync stores them, and no test sets `is_internal_transfer` by hand.
"""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

_CHECKING_IBAN = "NL01BANK0000001625"
_POT_IBAN = "NL02BANK0000001625"
# Someone called Emma, outside the household: no own account holds this IBAN.
_STRANGER_IBAN = "NL99EXTN0000001625"
_POT_BALANCE = 500.0
_PAID = 40.0
_DAY = date(2026, 5, 10)
# The pot's balance was stated before the payment, so the date bound (#626) is not what keeps it.
_STATED = date(2026, 5, 1)


async def _accounts(db: AsyncSession, *, pot_is_hand_kept: bool) -> None:
    """A synced current account, and an own account named "Emma": kept by hand, or synced."""
    db.add_all(
        [
            Account(
                id="chk", iban=_CHECKING_IBAN, name="Betaalrekening", balance=1000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="checking",
            ),
            Account(
                id="pot", iban=_POT_IBAN, name="Emma", balance=_POT_BALANCE, currency="EUR",
                is_active=True, is_manual=pot_is_hand_kept, is_own_account=True,
                manual_account_kind="savings", balance_as_of=_STATED,
            ),
        ]
    )
    await db.flush()


def _payment(counterparty_iban: str | None) -> Transaction:
    """The bank's row: 40 out of the current account to a party named "Emma"."""
    return Transaction(
        id="pay", account_id="chk", booking_date=_DAY, value_date=_DAY, amount=-_PAID,
        currency="EUR", counterparty_name="Emma", counterparty_iban=counterparty_iban,
        description="Babysitting",
    )


@pytest.mark.parametrize(
    ("counterparty_iban", "internal", "pot_balance"),
    [
        # The stranger's IBAN: spending, and the pot keeps the figure the reader stated.
        (_STRANGER_IBAN, False, _POT_BALANCE),
        # No IBAN at all, the case the name fallback is for: still a transfer into the pot.
        (None, True, _POT_BALANCE + _PAID),
    ],
)
async def test_a_payment_to_a_strangers_iban_under_a_pots_name_is_spending(
    db_session: AsyncSession, counterparty_iban: str | None, internal: bool, pot_balance: float
) -> None:
    """The one-sided pass, and the case measured: a row naming a stranger's IBAN and the name of a
    hand-kept pot was flagged internal and moved the pot from 500 to 540. It is spending now, and
    the pot keeps 500. Without an IBAN the name still finds the pot, as before."""
    await _accounts(db_session, pot_is_hand_kept=True)
    db_session.add(_payment(counterparty_iban))
    await db_session.flush()

    await match_internal_transfers(db_session)

    payment = await db_session.get(Transaction, "pay")
    pot = await db_session.get(Account, "pot")
    assert payment is not None and pot is not None
    assert payment.is_internal_transfer is internal
    assert payment.moved_manual_account_id == ("pot" if internal else None)
    assert pot.balance == pytest.approx(pot_balance)


@pytest.mark.parametrize(("counterparty_iban", "paired"), [(_STRANGER_IBAN, False), (None, True)])
async def test_the_pair_paths_name_fallback_waits_for_a_missing_iban(
    db_session: AsyncSession, counterparty_iban: str | None, paired: bool
) -> None:
    """The pair path. A synced own account named "Emma" books 40 in on the same day, with no
    counterparty IBAN on it (cash paid in at the counter). The name made it the other leg of the
    payment to the stranger, and both left the figures; now the two stay apart. Without an IBAN on
    the payment the name still pairs them, as before. "Emma" is shorter than the eight characters
    the text fallback needs, so the name fallback is the only thing that could pair them here; the
    text fallback, which #1625 leaves alone, still reads a longer name beside a foreign IBAN."""
    await _accounts(db_session, pot_is_hand_kept=False)
    db_session.add_all(
        [
            _payment(counterparty_iban),
            Transaction(
                id="cash_in", account_id="pot", booking_date=_DAY, value_date=_DAY,
                amount=_PAID, currency="EUR", description="Cash deposit",
            ),
        ]
    )
    await db_session.flush()

    await match_internal_transfers(db_session)

    payment = await db_session.get(Transaction, "pay")
    cash_in = await db_session.get(Transaction, "cash_in")
    assert payment is not None and cash_in is not None
    assert payment.is_internal_transfer is paired
    assert cash_in.is_internal_transfer is paired
    assert payment.matched_transfer_id == ("cash_in" if paired else None)
