"""Safe to spend with a card whose payment payee the reader named: that payment is no bill (#2507).

#2000 recognises a hand-kept card's payment by its recurring group filed as a card payment, as long
as there are no more such payees than such cards. Two cases were left: a second card payee (a card
not in Balance) makes every card payment a bill again, and a payment filed in another category never
forms a card-payment group at all. The reader can now name the payee on the card; a recurring group
to that payee is the card's payment, whatever its category, before any of #2000's counting.

The ledger is #2000's (`test_safe_to_spend_hand_kept_card_paid_once`): checking through the SimpleFIN
sync, rent 1,000 and the card paid on the 25th, the hand-kept card 900 open, in dollars at 0.8.
"""

from __future__ import annotations

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.models.transaction import Transaction
from app.services.buffer import CARD_PAYMENT_CATEGORY
from tests.test_american_categories import american_country
from tests.test_safe_to_spend_hand_kept_card_paid_once import (
    _CARD_PAYMENT,
    _NOW,
    _OTHER_CARD_PAYMENT,
    _RATE,
    _RENT,
    _STOPPED_CARD_PAYMENT,
    _connect,
    _safe_to_spend,
)

pytestmark = pytest.mark.asyncio


async def _name_payee(client: AsyncClient, card_id: str | None, payee: str) -> None:
    named = await client.patch(f"/api/v1/accounts/{card_id}", json={"settlement_payee": payee})
    assert named.status_code == 200, named.text


async def test_a_named_payee_is_no_bill_beside_a_card_not_in_balance(
    db_session: AsyncSession, client: AsyncClient, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    with american_country(), time_machine.travel(_NOW, tick=False):
        _bridge, card_id = await _connect(db_session, client, monkeypatch, with_card=True, other_card=True)
        unnamed = await _safe_to_spend(client)
        # Typed as a reader would, not as the bank spells it: the name key is what is compared.
        await _name_payee(client, card_id, "  Chase  credit crd autopay ")
        named = await _safe_to_spend(client)

    # Without the name, #2000 gives up: every card payment is a bill.
    assert sorted(bill["label"].upper() for bill in unnamed["bills"]) == sorted(
        [_CARD_PAYMENT, _OTHER_CARD_PAYMENT, _RENT]
    )
    # With it, the hand-kept card's payment goes off once, as its balance; the card not in Balance
    # is still a bill, because nothing else sets its money aside.
    assert named["card_balances_due"] == pytest.approx(900.0 * _RATE, abs=MONEY_EPSILON)
    assert sorted(bill["label"].upper() for bill in named["bills"]) == sorted([_OTHER_CARD_PAYMENT, _RENT])
    assert named["upcoming_bills"] == pytest.approx((1000.0 + 400.0) * _RATE, abs=MONEY_EPSILON)
    assert named["safe_to_spend"] == pytest.approx(
        (3000.0 - 1000.0 - 400.0 - 900.0) * _RATE, abs=MONEY_EPSILON
    )


async def test_a_named_payee_is_no_bill_in_any_category(
    db_session: AsyncSession, client: AsyncClient, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    with american_country(), time_machine.travel(_NOW, tick=False):
        _bridge, card_id = await _connect(db_session, client, monkeypatch, with_card=True)
        # The reader filed the card's payments with the rent: no card-payment group forms.
        rent = await db_session.get(Transaction, "sfin_T-rent-7")
        assert rent is not None and rent.category_id not in (None, CARD_PAYMENT_CATEGORY)
        await db_session.execute(
            update(Transaction)
            .where(Transaction.category_id == CARD_PAYMENT_CATEGORY)
            .values(category_id=rent.category_id)
        )
        await db_session.commit()
        unnamed = await _safe_to_spend(client)
        await _name_payee(client, card_id, _CARD_PAYMENT)
        named = await _safe_to_spend(client)
        await _name_payee(client, card_id, "")
        cleared = await _safe_to_spend(client)

    assert sorted(bill["label"].upper() for bill in unnamed["bills"]) == sorted([_CARD_PAYMENT, _RENT])
    assert [bill["label"].upper() for bill in named["bills"]] == [_RENT]
    assert named["safe_to_spend"] == pytest.approx((3000.0 - 1000.0 - 900.0) * _RATE, abs=MONEY_EPSILON)
    # Cleared, the card is back to what only a category can name, and the payment a bill again.
    assert cleared["bills"] == unnamed["bills"]
    assert abs(cleared["safe_to_spend"] - unnamed["safe_to_spend"]) <= MONEY_EPSILON


async def test_a_payee_that_matches_no_payment_leaves_the_category_fallback_as_it_was(
    db_session: AsyncSession, client: AsyncClient, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    with american_country(), time_machine.travel(_NOW, tick=False):
        _bridge, card_id = await _connect(db_session, client, monkeypatch, with_card=True)
        unnamed = await _safe_to_spend(client)
        # A typo, or a payee not paid twice yet: no recurring payment carries it.
        await _name_payee(client, card_id, "Chsae Autoapy")
        mistyped = await _safe_to_spend(client)

    # #2000 already recognises the payment by its category; the unmatched payee must not undo that.
    assert [bill["label"].upper() for bill in unnamed["bills"]] == [_RENT]
    assert mistyped["bills"] == unnamed["bills"]
    assert abs(mistyped["safe_to_spend"] - unnamed["safe_to_spend"]) <= MONEY_EPSILON


async def test_a_payee_that_only_a_stopped_payment_carries_leaves_the_category_fallback_as_it_was(
    db_session: AsyncSession, client: AsyncClient, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    with american_country(), time_machine.travel(_NOW, tick=False):
        _bridge, card_id = await _connect(db_session, client, monkeypatch, with_card=True, stopped_card=True)
        unnamed = await _safe_to_spend(client)
        # The payee the card was paid to before the bank changed its text: that group stopped, and
        # the live payment forms a card-payment group under another name.
        await _name_payee(client, card_id, _STOPPED_CARD_PAYMENT)
        stale = await _safe_to_spend(client)

    # The stopped payee is no match, so the card is counted back and #2000 keeps the live payment
    # out of the bills: naming a stale payee never makes the payment a bill on top of the balance.
    assert [bill["label"].upper() for bill in unnamed["bills"]] == [_RENT]
    assert stale["bills"] == unnamed["bills"]
    assert stale["safe_to_spend"] == pytest.approx((3000.0 - 1000.0 - 900.0) * _RATE, abs=MONEY_EPSILON)
    assert abs(stale["safe_to_spend"] - unnamed["safe_to_spend"]) <= MONEY_EPSILON


async def test_the_payee_is_kept_as_typed_and_one_without_a_name_key_is_refused(
    db_session: AsyncSession, client: AsyncClient, own_session: None
) -> None:
    made = await client.post("/api/v1/accounts", json={
        "iban": "CARD-PAYEE-2507", "name": "Card", "balance": -10.0, "currency": "USD",
        "is_own_account": True, "account_kind": "card",
    })
    assert made.status_code in (200, 201), made.text
    card_id = made.json()["id"]
    assert made.json()["settlement_payee"] is None

    named = await client.patch(f"/api/v1/accounts/{card_id}", json={"settlement_payee": "  Chase   Autopay "})
    assert named.status_code == 200, named.text
    assert named.json()["settlement_payee"] == "Chase Autopay"

    # Three letters is no recurring group's name key: it could never match, so it is refused and the
    # payee already named stays.
    refused = await client.patch(f"/api/v1/accounts/{card_id}", json={"settlement_payee": "A-B-C"})
    assert refused.status_code == 422, refused.text
    kept = await client.get(f"/api/v1/accounts/{card_id}")
    assert kept.status_code == 200, kept.text
    assert kept.json()["settlement_payee"] == "Chase Autopay"

    cleared = await client.patch(f"/api/v1/accounts/{card_id}", json={"settlement_payee": "   "})
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["settlement_payee"] is None
