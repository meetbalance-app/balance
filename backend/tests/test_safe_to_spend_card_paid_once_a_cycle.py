"""Safe to spend keeps a payment to a card payee a bill when the payee is paid more often than cards settle.

#2006 splits one counterparty's debits into parts, one per day of the month it is paid on, and adds
their money up. A card is paid once a cycle, but Safe to spend took the whole group out of the bills
as soon as one card named the payee (#2507) or the card-payment category fell back on it (#2000):
the second payment, to a card not in Balance or a bill to the same payee, then set nothing aside.
Measured before the change on the ledger below, the card payee paid 400 on the 10th and 875 on the
25th, one hand-kept card naming it: bills 1,000 (rent alone), where 1,875 belongs.

Each group now keeps the number of cards that settle it, and only that many of its parts leave the
bills: those that still set the least aside this month, so whichever part is really a card's, the
bills never come out lower than the truth. The ledger is `test_safe_to_spend_hand_kept_card_paid_once`'s,
with the card payee paid on the 10th as well, read on 5 August, before either payment of the month,
or on the 15th, after the first.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from tests import test_safe_to_spend_hand_kept_card_paid_once as hand_kept
from tests.simplefin_bridge import FakeBridge
from tests.test_american_categories import american_country
from tests.test_safe_to_spend_card_payment_payee import _name_payee

pytestmark = pytest.mark.asyncio

_NOW = datetime(2026, 8, 5, 12, 0, tzinfo=hand_kept._ZONE)
_RATE = hand_kept._RATE
_CARD_PAYMENT = hand_kept._CARD_PAYMENT
_RENT = hand_kept._RENT


def _paid_on_the_tenth_too(monkeypatch: pytest.MonkeyPatch) -> None:
    """The card payee paid 400 on the 10th of the three months before, beside its 25th."""
    made = hand_kept._bridge

    def bridge(*, other_card: bool, stopped_card: bool) -> FakeBridge:
        fake = made(other_card=other_card, stopped_card=stopped_card)
        fake.accounts[0]["transactions"] += [
            hand_kept._row(f"T-cardpay-10-{m}", hand_kept._on(m, 10), "-400.00", _CARD_PAYMENT) for m in (5, 6, 7)
        ]
        return fake

    monkeypatch.setattr(hand_kept, "_bridge", bridge)


def _bill_amounts(figures: dict[str, Any]) -> list[float]:
    return sorted(round(bill["amount"] / _RATE, 2) for bill in figures["bills"])


async def _second_card(client: AsyncClient) -> str:
    made = await client.post("/api/v1/accounts", json={
        "iban": "CHASE-SAPPHIRE-634", "name": "Sapphire", "balance": -300.0,
        "currency": "USD", "is_own_account": True, "account_kind": "card",
    })
    assert made.status_code in (200, 201), made.text
    return str(made.json()["id"])


async def test_one_card_naming_a_payee_paid_twice_a_month_leaves_the_larger_payment_a_bill(
    db_session: AsyncSession, client: AsyncClient, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _paid_on_the_tenth_too(monkeypatch)
    with american_country(), time_machine.travel(_NOW, tick=False):
        _bridge, card_id = await hand_kept._connect(db_session, client, monkeypatch, with_card=True)
        await _name_payee(client, card_id, _CARD_PAYMENT)
        figures = await _safe_to_spend(client)

    # One card settles one of the two payments; the one that still sets less aside, the 400, is
    # taken as its, and the 875 stays a bill.
    assert figures["card_balances_due"] == pytest.approx(900.0 * _RATE, abs=MONEY_EPSILON)
    assert _bill_amounts(figures) == [875.0, 1000.0]
    assert figures["upcoming_bills"] == pytest.approx((1000.0 + 875.0) * _RATE, abs=MONEY_EPSILON)
    assert figures["safe_to_spend"] == pytest.approx((3000.0 - 1000.0 - 875.0 - 900.0) * _RATE, abs=MONEY_EPSILON)


async def test_the_part_already_paid_this_month_is_taken_as_the_cards_not_the_smaller_one(
    db_session: AsyncSession, client: AsyncClient, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """875 on the 10th, already booked in August, and 400 on the 25th, read on the 15th: taking the
    smaller as the card's left the 400 out and set aside nothing for the payee, where 400 is owed."""
    made = hand_kept._bridge

    def bridge(*, other_card: bool, stopped_card: bool) -> FakeBridge:
        fake = made(other_card=other_card, stopped_card=stopped_card)
        rows = fake.accounts[0]["transactions"]
        for row in rows:
            if row["id"].startswith("T-cardpay-"):
                row["amount"] = "-400.00"
        rows += [
            hand_kept._row(f"T-cardpay-10-{m}", hand_kept._on(m, 10), "-875.00", _CARD_PAYMENT)
            for m in (5, 6, 7, 8)
        ]
        return fake

    monkeypatch.setattr(hand_kept, "_bridge", bridge)
    with american_country(), time_machine.travel(_NOW.replace(day=15), tick=False):
        _bridge, card_id = await hand_kept._connect(db_session, client, monkeypatch, with_card=True)
        await _name_payee(client, card_id, _CARD_PAYMENT)
        figures = await _safe_to_spend(client)

    assert figures["card_balances_due"] == pytest.approx(900.0 * _RATE, abs=MONEY_EPSILON)
    assert _bill_amounts(figures) == [400.0, 1000.0]
    assert figures["upcoming_bills"] == pytest.approx((1000.0 + 400.0) * _RATE, abs=MONEY_EPSILON)


async def test_two_cards_naming_the_payee_settle_both_payments(
    db_session: AsyncSession, client: AsyncClient, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _paid_on_the_tenth_too(monkeypatch)
    with american_country(), time_machine.travel(_NOW, tick=False):
        _bridge, card_id = await hand_kept._connect(db_session, client, monkeypatch, with_card=True)
        second_id = await _second_card(client)
        await _name_payee(client, card_id, _CARD_PAYMENT)
        await _name_payee(client, second_id, _CARD_PAYMENT)
        figures = await _safe_to_spend(client)

    assert figures["card_balances_due"] == pytest.approx((900.0 + 300.0) * _RATE, abs=MONEY_EPSILON)
    assert [bill["label"].upper() for bill in figures["bills"]] == [_RENT]
    assert figures["safe_to_spend"] == pytest.approx((3000.0 - 1000.0 - 900.0 - 300.0) * _RATE, abs=MONEY_EPSILON)


async def test_the_category_fallback_counts_payments_not_payees(
    db_session: AsyncSession, client: AsyncClient, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _paid_on_the_tenth_too(monkeypatch)
    with american_country(), time_machine.travel(_NOW, tick=False):
        await hand_kept._connect(db_session, client, monkeypatch, with_card=True)
        figures = await _safe_to_spend(client)

    # One hand-kept card, one card payee paid twice a month: two payments for one card, so nothing
    # says which is the card's, and both stay bills, as with two payees (#2000).
    assert figures["card_balances_due"] == pytest.approx(900.0 * _RATE, abs=MONEY_EPSILON)
    assert _bill_amounts(figures) == [400.0, 875.0, 1000.0]
    assert figures["safe_to_spend"] == pytest.approx(
        (3000.0 - 1000.0 - 875.0 - 400.0 - 900.0) * _RATE, abs=MONEY_EPSILON
    )


async def _safe_to_spend(client: AsyncClient) -> dict[str, Any]:
    return await hand_kept._safe_to_spend(client)
