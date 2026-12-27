"""A withheld net worth names the card that withholds it (#1182).

A synced card whose balance arrived positive with no credit/debit indicator is refused by
`card_balance.is_unverified`: the sign cannot be established, so net worth and the daily snapshot
are withheld. The refusal used to be silent outside the figure's own explain panel — the board
showed a dash, nothing named the account, and the maintainer found the cause in the sync log
(15 September 2026). The alert here names the card; retyping it or stating what it owes ends it.
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.services import alerts


def _card(**over: object) -> Account:
    base: dict[str, object] = {
        "id": "card", "iban": "1c1c1c1c-1111-2222-3333-444444444444", "name": "Bunq",
        "balance": 1042.14, "currency": "EUR", "is_active": True, "is_manual": False,
        "is_own_account": True, "manual_account_kind": "card", "balance_source": "provider",
        "settlement_iban": None,
    }
    base.update(over)
    return Account(**base)


@pytest.mark.asyncio
async def test_a_synced_card_with_a_positive_unsigned_balance_is_named(db_session: AsyncSession) -> None:
    db_session.add(_card())
    await db_session.flush()

    fired = await alerts._card_sign_unestablished_alerts(db_session)

    assert [(a.kind, a.severity, a.label, a.account_id, a.amount) for a in fired] == [
        ("card_sign_unestablished", "warning", "Bunq", "card", None)
    ]


@pytest.mark.asyncio
async def test_retyping_the_account_ends_it(db_session: AsyncSession) -> None:
    db_session.add(_card(manual_account_kind="checking"))
    await db_session.flush()

    assert await alerts._card_sign_unestablished_alerts(db_session) == []


@pytest.mark.asyncio
async def test_a_card_that_owes_is_not_withheld_and_not_named(db_session: AsyncSession) -> None:
    db_session.add(_card(balance=-250.0))
    await db_session.flush()

    assert await alerts._card_sign_unestablished_alerts(db_session) == []


@pytest.mark.asyncio
async def test_a_hand_kept_card_is_its_own_authority(db_session: AsyncSession) -> None:
    db_session.add(_card(is_manual=True, balance_source="user"))
    await db_session.flush()

    assert await alerts._card_sign_unestablished_alerts(db_session) == []


@pytest.mark.asyncio
async def test_it_reaches_the_board_ahead_of_the_figures_it_withholds(db_session: AsyncSession) -> None:
    """`detect_alerts` sorts on `_KIND_ORDER`: a fact about the figures outranks a conclusion
    drawn from them, and an unregistered kind would 500 the endpoint."""
    db_session.add(_card())
    await db_session.flush()

    found = await alerts.detect_alerts(db_session, low_balance_threshold=0.0)

    kinds = [a.kind for a in found]
    assert "card_sign_unestablished" in kinds
    assert alerts._KIND_ORDER["card_sign_unestablished"] < alerts._KIND_ORDER["goal_risk"]
