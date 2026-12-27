"""A closed account is synced no more: no balance, no bookings (#1078, F21).

The owner's decision of 4 October 2026: once the reader closes an account, no synchronisation reads
it. The bank may still list it, with a balance and bookings; the run writes neither, for Enable
Banking and for SimpleFIN alike, and the open account beside it is synced as before. Enable Banking
is not even asked for its balance, also when a new link lists it under a new uid. A reopened account
is synced again. Nothing here calls a bank: the Enable Banking client and the SimpleFIN bridge are
the suite's doubles.
"""
from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.enable_banking_session import EnableBankingSession, EnableBankingSessionAccount
from app.models.transaction import Transaction
from app.services import sync_service
from app.services.simplefin_sync import local_account_id
from tests import sync_harness
from tests.simplefin_bridge import SETUP_TOKEN, FakeBridge, epoch, install
from tests.sync_harness import CHECKING, run_sync, wire_balance

pytestmark = pytest.mark.asyncio

OPEN = {
    "uid": "acc-open-1078",
    "id": "acc-open-1078",
    "name": "Open 1078",
    "currency": "EUR",
    "cash_account_type": "CACC",
    "account_id": {"iban": "NL01BANK0000001078"},
}


def _booking(ref: str, amount: str) -> dict[str, Any]:
    day = today_local().isoformat()
    return {
        "entry_reference": ref,
        "booking_date": day,
        "value_date": day,
        "transaction_amount": {"amount": amount, "currency": "EUR"},
        "credit_debit_indicator": "DBIT",
    }


@pytest.fixture
def balances_asked(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The uids the run asks the bank's double for a balance, in order."""
    asked: list[str] = []
    double = sync_harness.mock_client

    def recording(accounts: list[dict], balances: dict, *, pages: dict | None = None) -> Any:
        bank = double(accounts, balances, pages=pages)
        client = bank.__aenter__.return_value
        answer = client.get_balances

        async def get_balances(account_uid: str) -> list[dict]:
            asked.append(account_uid)
            return await answer(account_uid)

        client.get_balances = get_balances
        return bank

    monkeypatch.setattr(sync_harness, "mock_client", recording)
    return asked


async def _rows_on(db: AsyncSession, account_id: str) -> int:
    return int(
        await db.scalar(
            select(func.count()).select_from(Transaction).where(Transaction.account_id == account_id)
        )
        or 0
    )


async def _bank_run(db: AsyncSession) -> None:
    await run_sync(
        db,
        [CHECKING, OPEN],
        {CHECKING["uid"]: wire_balance("120.00"), OPEN["uid"]: wire_balance("80.00")},
        pages={
            CHECKING["uid"]: [[_booking("ref-closed-1078", "15.00")]],
            OPEN["uid"]: [[_booking("ref-open-1078", "5.00")]],
        },
    )


async def test_the_bank_sync_reads_no_closed_account(
    db_session: AsyncSession, balances_asked: list[str]
) -> None:
    db_session.add(
        Account(
            id=CHECKING["uid"], iban="NL01BANK0000000001", name="Betaalrekening", balance=50.0,
            balance_source="provider", balance_as_of=today_local() - timedelta(days=4),
            currency="EUR", is_active=True, is_manual=False,
            closed_on=today_local() - timedelta(days=3),
        )
    )
    await db_session.commit()

    await _bank_run(db_session)

    closed = await db_session.get(Account, CHECKING["uid"])
    opened = await db_session.get(Account, OPEN["uid"])
    assert closed is not None and opened is not None
    await db_session.refresh(closed)
    # The bank was not asked, and the balance it closed on, its day and no stamp stay.
    assert balances_asked == [OPEN["uid"]]
    assert closed.balance == pytest.approx(50.0)
    assert closed.balance_as_of == today_local() - timedelta(days=4)
    assert closed.last_synced is None
    assert await _rows_on(db_session, CHECKING["uid"]) == 0
    # The control: the open account beside it is synced.
    assert opened.balance == pytest.approx(80.0)
    assert await _rows_on(db_session, OPEN["uid"]) == 1
    assert sync_service.get_sync_status().accounts_synced == 1


async def test_a_closed_account_listed_under_a_new_uid_is_not_asked_either(
    db_session: AsyncSession, balances_asked: list[str]
) -> None:
    """A new link lists the closed account under a new uid; the run settles that entry on the old
    row by its IBAN, as `_upsert_accounts` does, so its balance is not asked for either."""
    db_session.add(
        Account(
            id="acc-checking-old-1078", iban="NL01BANK0000000001", name="Betaalrekening",
            balance=50.0, balance_source="provider", currency="EUR", is_active=True,
            is_manual=False, closed_on=today_local() - timedelta(days=3),
        )
    )
    await db_session.commit()

    await _bank_run(db_session)

    closed = await db_session.get(Account, "acc-checking-old-1078")
    assert closed is not None
    await db_session.refresh(closed)
    assert balances_asked == [OPEN["uid"]]
    assert closed.balance == pytest.approx(50.0)
    assert await db_session.get(Account, CHECKING["uid"]) is None
    assert await _rows_on(db_session, "acc-checking-old-1078") == 0
    assert await _rows_on(db_session, CHECKING["uid"]) == 0


async def test_a_reopened_account_is_synced_again(
    client: AsyncClient, db_session: AsyncSession, balances_asked: list[str]
) -> None:
    db_session.add(
        Account(
            id=CHECKING["uid"], iban="NL01BANK0000000001", name="Betaalrekening", balance=50.0,
            balance_source="provider", currency="EUR", is_active=True, is_manual=False,
            closed_on=today_local() - timedelta(days=3),
        )
    )
    await db_session.commit()
    response = await client.patch(f"/api/v1/accounts/{CHECKING['uid']}", json={"closed_on": None})
    assert response.status_code == 200, response.text

    await _bank_run(db_session)

    reopened = await db_session.get(Account, CHECKING["uid"])
    assert reopened is not None
    await db_session.refresh(reopened)
    assert balances_asked == [CHECKING["uid"], OPEN["uid"]]
    assert reopened.balance == pytest.approx(120.0)
    assert await _rows_on(db_session, CHECKING["uid"]) == 1


async def test_the_simplefin_sync_reads_no_closed_account(
    db_session: AsyncSession,
    client: AsyncClient,
    own_session: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    now = today_local()
    stamp = epoch(datetime.now(tz=UTC) - timedelta(hours=1))
    bridge = FakeBridge(
        connections=[{"conn_id": "CON-1078", "name": "Bank 1078", "org_id": "b1078",
                      "sfin_url": "https://bridge.test/simplefin"}],
        accounts=[
            {"id": "ACT-closed-1078", "name": "Old checking", "conn_id": "CON-1078",
             "currency": "USD", "balance": "300.00", "balance-date": stamp,
             "transactions": []},
            {"id": "ACT-open-1078", "name": "New checking", "conn_id": "CON-1078",
             "currency": "USD", "balance": "900.00", "balance-date": stamp,
             "transactions": []},
        ],
    )
    install(monkeypatch, bridge)
    response = await client.post("/api/v1/simplefin/connect", json={"setup_token": SETUP_TOKEN})
    assert response.status_code == 201, response.text
    closed_id = local_account_id("ACT-closed-1078")
    response = await client.patch(
        f"/api/v1/accounts/{closed_id}", json={"closed_on": (now - timedelta(days=1)).isoformat()}
    )
    assert response.status_code == 200, response.text

    bridge.accounts[0]["balance"] = "10.00"
    bridge.accounts[0]["transactions"].append(
        {"id": "T-after-1078", "posted": stamp, "amount": "-290.00", "description": "MOVE OUT"}
    )
    bridge.accounts[1]["transactions"].append(
        {"id": "T-open-1078", "posted": stamp, "amount": "-12.00", "description": "DELI"}
    )
    assert (await client.post("/api/v1/simplefin/sync")).status_code == 202

    closed = await db_session.get(Account, closed_id)
    assert closed is not None
    await db_session.refresh(closed)
    assert closed.balance == pytest.approx(300.0)
    assert await db_session.get(Transaction, "sfin_T-after-1078") is None
    # The control: the open account's booking landed in the same round.
    assert await db_session.get(Transaction, "sfin_T-open-1078") is not None



async def test_a_closed_account_is_not_reloaded_either(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The reload of one account on the row menu is a sync too: refused, and the bank not asked."""
    db_session.add(EnableBankingSession(session_id="s-1078", authorized=True, closed=False))
    db_session.add(
        EnableBankingSessionAccount(
            session_id="s-1078", uid="uid-1078", account_id="acc-1078", iban="NL01BANK0000002078"
        )
    )
    db_session.add(
        Account(
            id="acc-1078", iban="NL01BANK0000002078", name="Closed 1078", balance=50.0,
            balance_source="provider", currency="EUR", is_active=True, is_manual=False,
            closed_on=today_local() - timedelta(days=3),
        )
    )
    await db_session.commit()
    sync_service._is_syncing = False

    with patch("app.services.sync_service.EnableBankingClient") as bank:
        response = await client.post(
            "/api/v1/sync/force/s-1078", params={"account_uid": "uid-1078"}
        )

    assert response.status_code == 409, response.text
    assert "closed" in response.json()["detail"]
    bank.assert_not_called()
    assert await _rows_on(db_session, "acc-1078") == 0
