"""A transfer leg standing alone is said out loud, per account, with its other half named when it can be (#603).

The reconciliation monitor (#47) has always seen this state — a row flagged internal with no
reconciling counterpart — and handed it to an endpoint no screen reads. The measured shape: the
incoming leg marked internal by name, the outgoing one not, and EUR 40,000 in expenses, in the
envelopes and in the cashflow. The alert is her form of 20 September 2026: one per account, the
largest loose leg and how many more, and — when exactly one look-alike stands unmarked on the
resolved target account — the id of that row, so the pill can offer to mark it.
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import alerts
from tests.conftest import BaseCurrency

pytestmark = pytest.mark.asyncio

TODAY = date(2026, 9, 20)
OLD = TODAY - timedelta(days=30)
IBAN_MAIN = "NL91ABNA0417164300"
IBAN_SAV = "NL20INGB0001234567"


def _acct(aid: str, iban: str, name: str, currency: str = "EUR") -> Account:
    return Account(
        id=aid, iban=iban, name=name, balance=0.0, currency=currency,
        is_active=True, is_manual=False, is_own_account=True,
    )


def _txn(
    tid: str, account: str, amount: float, booking: date, *, internal: bool, counterparty_iban: str | None = None,
    currency: str = "EUR",
) -> Transaction:
    return Transaction(
        id=tid, account_id=account, booking_date=booking, value_date=booking,
        amount=amount, currency=currency, counterparty_iban=counterparty_iban,
        is_internal_transfer=internal, is_manual_override=False,
    )


async def test_the_loose_leg_is_one_alert_on_its_account_with_the_other_half_named(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    base = str(base_currency)
    db_session.add_all([
        _acct("a_main", IBAN_MAIN, "Main Checking", base),
        _acct("a_sav", IBAN_SAV, "Savings Buffer", base),
        # The measured shape: the incoming leg on Savings is marked, the outgoing on Checking is not.
        _txn("in", "a_sav", 40_000.0, OLD, internal=True, counterparty_iban=IBAN_MAIN, currency=base),
        _txn("out", "a_main", -40_000.0, OLD + timedelta(days=1), internal=False, counterparty_iban=IBAN_SAV,
             currency=base),
    ])
    await db_session.commit()

    found = await alerts._transfer_leg_loose_alerts(db_session, TODAY)

    assert len(found) == 1
    alert = found[0]
    assert alert.kind == "transfer_leg_loose"
    assert alert.account_id == "a_sav" and alert.label == "Savings Buffer"
    assert (alert.amount, alert.base_currency) == (Money(Decimal("40000.00"), base), base)
    assert alert.count == 1
    assert alert.transaction_id == "in"
    assert alert.counterpart_id == "out", "the unmarked mirror on the resolved target account is named"


async def test_two_look_alikes_name_none_and_a_second_leg_is_counted(db_session: AsyncSession) -> None:
    db_session.add_all([
        _acct("a_main", IBAN_MAIN, "Main Checking"),
        _acct("a_sav", IBAN_SAV, "Savings Buffer"),
        _txn("in1", "a_sav", 500.0, OLD, internal=True, counterparty_iban=IBAN_MAIN),
        _txn("in2", "a_sav", 120.0, OLD - timedelta(days=3), internal=True, counterparty_iban=IBAN_MAIN),
        # Two unmarked -500s within the week: a question for the reader, not a guess.
        _txn("out_a", "a_main", -500.0, OLD, internal=False),
        _txn("out_b", "a_main", -500.0, OLD + timedelta(days=2), internal=False),
    ])
    await db_session.commit()

    found = await alerts._transfer_leg_loose_alerts(db_session, TODAY)

    assert len(found) == 1
    alert = found[0]
    assert alert.count == 2, "both loose legs on the account are counted"
    assert alert.transaction_id == "in1", "the largest is the one the alert points at"
    assert alert.counterpart_id is None


async def test_nothing_loose_means_no_alert(db_session: AsyncSession) -> None:
    db_session.add_all([
        _acct("a_main", IBAN_MAIN, "Main Checking"),
        _acct("a_sav", IBAN_SAV, "Savings Buffer"),
        _txn("p1", "a_main", -75.0, OLD, internal=True, counterparty_iban=IBAN_SAV),
        _txn("p2", "a_sav", 75.0, OLD, internal=True, counterparty_iban=IBAN_MAIN),
    ])
    for row in (await db_session.execute(select(Transaction))).scalars().all():
        row.matched_transfer_id = "p2" if row.id == "p1" else "p1"
    await db_session.commit()

    assert await alerts._transfer_leg_loose_alerts(db_session, TODAY) == []
