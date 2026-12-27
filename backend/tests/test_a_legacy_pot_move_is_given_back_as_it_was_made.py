"""A pot move made before the kept-move column is given back as it was made, at a typed rate too.

The pass keeps the move it makes on the row (`moved_manual_minor_units`, #1743), and a move taken
back gives back that figure. A move made before the column existed kept nothing, and is converted
again. Since the exact conversion (#1849) a rate typed without an ECB quote converts nothing, so
such a move into a euro pot was no longer taken back at all: 100 dirhams moved the pot 1000 -> 1090
at a typed 0.90, and hiding, deleting, merging or un-marking the row left it at 1090. Such a move is
now given back at the rate that made it (`transfer_matcher._as_it_was_moved`), the one place a typed
rate is read, and only to undo what it did. A new move still converts at the quotes alone: the row
is flagged as a transfer, and the pot is left where it is.
"""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.enable_banking_session import EnableBankingSession, EnableBankingSessionAccount
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import sync_service
from app.services.transfer_matcher import match_internal_transfers

pytestmark = pytest.mark.asyncio

IBAN_CHK = "NL00LEGACHK000018491"
IBAN_POT = "NL00LEGAPOT000018492"
DAY = date(2026, 5, 20)
_CREATED = datetime(2026, 1, 1, 12, 0)


async def _seed(db: AsyncSession, *, moved: bool = True) -> None:
    """A dirham account, a euro pot and a rate typed without an ECB quote (0.90 euro per dirham,
    the inverse of no quote). With `moved`, a row of 100 dirhams into the pot as the pass left it
    before #1743: flagged, the pot named, the move not kept, and the pot at 1090."""
    db.add_all([
        Account(id="chk_legacy", iban=IBAN_CHK, name="Dirhams", balance=0.0, currency="AED",
                is_active=True, is_manual=False, is_own_account=True, created_at=_CREATED),
        Account(id="pot_legacy", iban=IBAN_POT, name="Savings", balance=1090.0 if moved else 1000.0,
                currency="EUR", is_active=True, is_manual=True, is_own_account=True,
                created_at=_CREATED),
        ExchangeRate(currency="AED", rate=0.9, source="manual"),
    ])
    await db.flush()
    db.add(Transaction(
        id="t_legacy", account_id="chk_legacy", booking_date=DAY, value_date=DAY, amount=-100.0,
        currency="AED", counterparty_iban=IBAN_POT, counterparty_name="Savings",
        is_internal_transfer=moved, is_manual_override=False, raw_payload={"status": "BOOK"},
        moved_manual_account_id="pot_legacy" if moved else None,
    ))
    await db.commit()


async def _pot(db: AsyncSession) -> float:
    pot = await db.get(Account, "pot_legacy")
    assert pot is not None
    await db.refresh(pot)
    return pot.balance


async def test_hiding_gives_the_move_back(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed(db_session)

    response = await client.post("/api/v1/transactions/t_legacy/hide")

    assert response.status_code == 200, response.text
    assert await _pot(db_session) == 1000.0


async def test_merging_gives_the_move_back(client: AsyncClient, db_session: AsyncSession) -> None:
    await _seed(db_session)
    db_session.add(Transaction(
        id="t_survivor", account_id="chk_legacy", booking_date=DAY, value_date=DAY, amount=-100.0,
        currency="AED", counterparty_iban=IBAN_POT, counterparty_name="Savings",
        is_internal_transfer=False, is_manual_override=False,
    ))
    await db_session.commit()

    response = await client.post(
        "/api/v1/transactions/duplicate-suspects/merge",
        json={"keep_id": "t_survivor", "hide_ids": ["t_legacy"]},
    )

    assert response.status_code == 200, response.text
    assert await _pot(db_session) == 1000.0


async def test_un_marking_gives_the_move_back_and_its_record_goes(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _seed(db_session)

    response = await client.patch("/api/v1/transactions/t_legacy", json={"is_internal_transfer": False})

    assert response.status_code == 200, response.text
    assert await _pot(db_session) == 1000.0
    row = await db_session.get(Transaction, "t_legacy")
    assert row is not None
    await db_session.refresh(row)
    assert row.moved_manual_account_id is None


async def test_deleting_gives_the_move_back(db_session: AsyncSession) -> None:
    """The force resync that clears the account deletes the row, and gives its move back first."""
    await _seed(db_session)
    db_session.add(EnableBankingSession(session_id="s-legacy", authorized=True, closed=False))
    db_session.add(EnableBankingSessionAccount(
        session_id="s-legacy", uid="uid-legacy", account_id="chk_legacy", iban=IBAN_CHK
    ))
    await db_session.commit()
    client = AsyncMock()
    client.get_balances.return_value = []
    client.get_transactions.return_value = []
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=None)
    sync_service._is_syncing = False

    with (
        patch("app.services.sync_service.EnableBankingClient", return_value=client),
        patch("app.services.sync_service.copy_database_aside", return_value=Path("copy.bak")),
    ):
        await sync_service.force_sync_account(
            db_session, session_id="s-legacy", account_uid="uid-legacy", from_date=DAY, clear=True
        )

    assert await db_session.get(Transaction, "t_legacy") is None
    assert await _pot(db_session) == 1000.0


async def test_a_new_move_at_a_typed_rate_flags_the_row_and_moves_nothing(
    db_session: AsyncSession,
) -> None:
    """The forward pass: a transfer read now is a transfer, but no quote converts it, so the pot
    stays where it is and the row records no move."""
    await _seed(db_session, moved=False)

    await match_internal_transfers(db_session, timeframe_days=2, adjust_manual_balances=True)
    await db_session.commit()

    row = await db_session.get(Transaction, "t_legacy")
    assert row is not None
    await db_session.refresh(row)
    assert row.is_internal_transfer is True
    assert row.moved_manual_account_id is None
    assert row.moved_manual_minor_units is None
    assert await _pot(db_session) == 1000.0
