"""A card's spend is subtracted once, not twice — issue #410, block 2.

THE DEFECT, STATED AS ARITHMETIC. A synced card is an active non-manual account, so its purchases
are in `_eb_account_ids` and count as expenses. The monthly settlement then leaves the current
account towards the ISSUER — a party the household does not hold — so it counts as an expense too.
€ 250 spent on the card is subtracted € 500 from expenses, burn, runway, forecast and
affordability, and nothing in the app says so.

EXCEPT THAT IT DOES NOT ALWAYS HAPPEN, AND MEASURING THAT WAS THE FINDING. The defect is not a
property of this repo, it is a property of the issuer's payload, and there are three outcomes:

  1. the card's payment leg names the payer's IBAN -> the reverse cross-reference in
     `transfer_matcher` ALREADY pairs both legs, and expenses are correct today. No bug.
  2. it names nobody -> nothing pairs, and the spend is subtracted twice.
  3. it names the payer but the amounts differ (a partial payment) -> the card's leg is dropped
     one-sidedly while the debit stands, which gets the NET wrong as well.

So the open question is exactly case 2, and it is a decision rather than an oversight. Without an
IBAN the only evidence left is the amount and a two-day window, and the last test in this file is
what happens when a rule is written on that alone: a card refund and an unrelated payment of the
same amount get married, deleting a real expense AND a real refund from every figure at once. That
is the failure the repo's R1 rule already refuses elsewhere ("never guess between candidates — a
silent wrong match is worse than a visible missed match"), so it is refused here too.

Curing it in `_eb_account_ids` instead — dropping cards from the cashflow scope — is worse, not
simpler: it fixes the dashboard, leaves `budget_envelopes` double-counting (that one deliberately
drops the account restriction), and in case 1 above it makes card spend count ZERO, because the
settlement is already excluded as a transfer.

CASE 2 IS NOW ANSWERED, AND NOT BY THIS FILE. Two tests here used to carry a strict xfail saying
the unpaired settlement ought to be recognised on its own. It never could be: the missing fact —
which account pays the card — is not in the data at all, so it is entered by the reader as
`Account.settlement_iban` and every figure falls out of machinery that already existed. The xfails
are gone rather than flipped, because the behaviour they asked for was decided AGAINST: nothing
here may pair a settlement without evidence. `test_card_settlement_iban.py` holds the answer, and
asserts the unset state as what it is — the double count, said out loud by an alert.

The tests are built from transactions, never from a hand-set `is_internal_transfer` flag: the thing
under test is whether the app can RECOGNISE the settlement, so a fixture carrying the answer would
assert nothing.
"""

from datetime import date

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints._dashboard_helpers import (
    _cashflow_excluded_category_ids,
    _eb_account_ids,
    _external_cashflow_filter,
    _own_ibans,
)
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

_CHECKING_IBAN = "NL01BANK0000000001"
_CARD_UUID_IBAN = "1c1c1c1c-1111-2222-3333-444444444444"


async def _accounts(db: AsyncSession) -> None:
    """A current account with a real IBAN and a synced card stored under its UUID fallback —
    the shape `sync_service` produces for a card the provider gives no IBAN for."""
    db.add_all(
        [
            Account(
                id="chk", iban=_CHECKING_IBAN, name="Betaalrekening", balance=1000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="checking",
            ),
            Account(
                id="card", iban=_CARD_UUID_IBAN, name="ICS Visa", balance=-250.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="card",
            ),
        ]
    )
    await db.flush()


async def _txn(
    db: AsyncSession,
    *,
    id: str,
    account_id: str,
    amount: float,
    day: date,
    counterparty_name: str,
    counterparty_iban: str | None = None,
) -> None:
    db.add(
        Transaction(
            id=id,
            account_id=account_id,
            booking_date=day,
            value_date=day,
            amount=amount,
            currency="EUR",
            counterparty_name=counterparty_name,
            counterparty_iban=counterparty_iban,
            is_internal_transfer=False,
        )
    )
    await db.flush()


async def _expenses_eur(db: AsyncSession) -> float:
    """Exactly the scope the dashboard's expense figures use — the nine call sites all build this
    same pair, so measuring it here measures all of them."""
    filters = _external_cashflow_filter(
        await _eb_account_ids(db),
        await _own_ibans(db),
        await _cashflow_excluded_category_ids(db),
    )
    total = (
        await db.execute(
            select(func.coalesce(func.sum(Transaction.amount), 0.0)).where(
                *filters, Transaction.amount < 0
            )
        )
    ).scalar_one()
    return abs(float(total))


async def _spend_month(db: AsyncSession, *, settlement_names_the_payer: bool) -> None:
    """€ 250 of purchases on the card, settled off the current account a month later."""
    await _accounts(db)
    await _txn(db, id="buy_1", account_id="card", amount=-150.0, day=date(2026, 7, 3),
               counterparty_name="Albert Heijn")
    await _txn(db, id="buy_2", account_id="card", amount=-100.0, day=date(2026, 7, 18),
               counterparty_name="NS")
    # The payment leaves the current account towards the ISSUER, never towards the card.
    await _txn(db, id="settle_debit", account_id="chk", amount=-250.0, day=date(2026, 8, 5),
               counterparty_name="INTERNATIONAL CARD SERVICES",
               counterparty_iban="NL99ICSB0000000099")
    # The card's own leg. `settlement_names_the_payer` is the whole difference between a provider
    # the existing cross-reference can already pair and the one this block exists for.
    await _txn(db, id="settle_credit", account_id="card", amount=250.0, day=date(2026, 8, 5),
               counterparty_name="Betaling ontvangen, dank u",
               counterparty_iban=_CHECKING_IBAN if settlement_names_the_payer else None)


async def test_the_provider_that_names_the_payer_was_already_correct(
    db_session: AsyncSession,
) -> None:
    """The regression guard on the path that already worked, so the new fallback can never be
    credited with a pairing the cross-reference made — and can never quietly replace it."""
    await _spend_month(db_session, settlement_names_the_payer=True)

    await match_internal_transfers(db_session)

    assert await _expenses_eur(db_session) == pytest.approx(250.0)


async def test_two_card_credits_of_the_same_amount_refuse_rather_than_guess(
    db_session: AsyncSession,
) -> None:
    """R1, owner-confirmed and applied to the one place that had to be loosened: with the amount as
    the only evidence, two candidates are a coin toss, and a wrong match would delete a real
    expense AND a real refund from every figure at once. So it skips, loudly, and the double count
    stays visible instead of being replaced by a silent wrong answer."""
    await _spend_month(db_session, settlement_names_the_payer=False)
    await _txn(db_session, id="refund", account_id="card", amount=250.0, day=date(2026, 8, 6),
               counterparty_name="Coolblue retour")

    await match_internal_transfers(db_session)

    flags = dict(
        (await db_session.execute(
            select(Transaction.id, Transaction.is_internal_transfer)
        )).all()
    )
    assert flags["settle_debit"] is False
    assert flags["settle_credit"] is False
    assert flags["refund"] is False


async def test_a_refund_alone_is_never_paired_with_an_unrelated_debit(
    db_session: AsyncSession,
) -> None:
    """The false positive this fallback could most plausibly produce, pinned in the other
    direction: a card refund and an unrelated debit of the same amount are only a coincidence when
    the debit resolves to something real. Here it does — the groceries are paid to an external
    party and nothing about them says 'card settlement' — but the amount matches, so this is the
    test that would catch the rule being written on amount alone."""
    await _accounts(db_session)
    await _txn(db_session, id="groceries", account_id="chk", amount=-49.99, day=date(2026, 8, 10),
               counterparty_name="Albert Heijn", counterparty_iban="NL22RABO0000000022")
    await _txn(db_session, id="card_refund", account_id="card", amount=49.99, day=date(2026, 8, 11),
               counterparty_name="Zalando retour")

    await match_internal_transfers(db_session)

    flags = dict(
        (await db_session.execute(
            select(Transaction.id, Transaction.is_internal_transfer)
        )).all()
    )
    assert flags["groceries"] is False, "an external payment is not a settlement"
    assert flags["card_refund"] is False
