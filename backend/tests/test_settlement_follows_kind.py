"""A stored settlement IBAN works only while the account IS a card — issue #416, hertypen.

THE LINGERING FACT. `settlement_iban` survives a retype away from card (deliberately: retyping
back restores the answered settlement instead of losing it), but the matcher indexed it without
looking at the current kind. Retype a card to checking and payments to the old issuer kept being
classified as INTERNAL — money silently excluded from expenses — while the one control that can
clear the IBAN only renders on card rows. A fact whose effect outlives its kind, invisible in
exactly the state that has it: the state-owns-its-control class, on the matcher this time.

This is also the answer to the designer's retype question: with the effect following the kind,
every consequence of retyping is live-recomputed and reversible, so her consequence LINE is
enough and no confirmation dialog is needed.
"""
from __future__ import annotations

from datetime import date

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints._dashboard_helpers import _own_ibans
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.budget_envelopes import _cashflow_spend_filters
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

_CHECKING_IBAN = "NL01BANK0000000031"
_ISSUER_IBAN = "NL99ICSB0000000031"


async def _retyped(db: AsyncSession) -> None:
    """A card that was answered (settlement set), then retyped to checking.

    The settlement COLUMN keeps its value — that is the deliberate half. What must stop is the
    EFFECT: the payment to the issuer is an ordinary external expense again.
    """
    db.add_all(
        [
            Account(
                id="chk31", iban=_CHECKING_IBAN, name="Betaalrekening", balance=1000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="checking",
            ),
            Account(
                id="was_card", iban="2d2d2d2d-1111-2222-3333-444444444444", name="ICS Visa",
                balance=0.0, currency="EUR", is_active=True, is_manual=False,
                is_own_account=True, manual_account_kind="checking",  # ← retyped away
                settlement_iban=_ISSUER_IBAN,  # ← the lingering fact
            ),
        ]
    )
    await db.flush()
    db.add(
        Transaction(
            id="pay_issuer", account_id="chk31", booking_date=date(2026, 8, 5),
            value_date=date(2026, 8, 5), amount=-250.0, currency="EUR",
            counterparty_name="INTERNATIONAL CARD SERVICES", counterparty_iban=_ISSUER_IBAN,
            is_internal_transfer=False,
        )
    )
    await db.flush()


async def test_a_retyped_accounts_settlement_stops_matching(db_session: AsyncSession) -> None:
    """THE MONEY ASSERTION: after the retype, the payment to the old issuer is an expense
    again — not an internal transfer to an account that is no longer a card."""
    await _retyped(db_session)

    await match_internal_transfers(db_session)

    flagged = (
        await db_session.execute(
            select(Transaction.is_internal_transfer).where(Transaction.id == "pay_issuer")
        )
    ).scalar_one()
    assert flagged is False, "a settlement fact must not outlive its kind"


async def test_the_retyped_settlement_is_no_longer_an_own_iban(db_session: AsyncSession) -> None:
    """THE SECOND READER. `_own_ibans` answers "did this money leave the household" for every
    cashflow figure on the dashboard, for reports, for trends and for the assistant — eight call
    sites. It listed the settlement IBAN unconditionally, so after the retype the issuer still
    looked like an account we hold and the payment kept being subtracted from expenses there,
    even though the matcher above had already stopped calling it internal. One fact, two answers.
    """
    await _retyped(db_session)

    ibans = await _own_ibans(db_session)

    assert _ISSUER_IBAN not in ibans, "the issuer is not our account once the card is not a card"
    assert _CHECKING_IBAN in ibans, "an account's OWN iban is ours whatever its kind"


async def test_the_retyped_settlement_no_longer_suppresses_envelope_spend(
    db_session: AsyncSession,
) -> None:
    """THE THIRD READER. `_cashflow_spend_filters` defines "spend" for envelopes and for the
    overspend alerts. It built the same union from the same two columns — deliberately, so the two
    would agree — and so it inherited the same blind spot: the payment to the old issuer stayed
    excluded from envelope spend, and an envelope stayed silently under-charged."""
    await _retyped(db_session)

    rows = (
        await db_session.execute(
            select(Transaction.id).where(*_cashflow_spend_filters())
        )
    ).scalars().all()

    assert "pay_issuer" in rows, "a payment to a party we no longer hold is spend again"
