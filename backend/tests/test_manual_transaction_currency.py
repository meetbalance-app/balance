"""A manual transaction must be denominated in the account it moves (audit follow-up).

`create_manual_transaction` adds `body.amount` straight onto `account.balance` — which is
stored "in `currency` units" (models/account.py) — while hard-coding the transaction row's
own `currency` to `"EUR"`. On a non-EUR manual account those two statements contradict each
other: the balance moves by 100 GBP while the ledger records -100.00 EUR for the same event.

The number a user sees afterwards follows the balance, not the row: `net_worth` and `buffer`
both fold `Account.balance` through `Account.currency`, so entering "100" on a GBP account at
1.17 moves net worth by EUR 117 — while the transaction it came from claims EUR 100 in the
transaction list, every export, and anything else reading the row.

There is no currency field on `ManualTransactionCreate`, so the amount can only mean "an
amount in the account I am adding it to". The fix is therefore the LABEL, not the arithmetic:
the balance movement was always right. Every other ingest path already does this — the
Enable Banking sync takes a transaction's currency from the account's booked amount
(`sync_service`), and the statement importer from the statement's own column.
"""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import fx

GBP_RATE = 1.17


async def _seed_gbp_account(db: AsyncSession) -> None:
    db.add_all(
        [
            Account(
                id="acc_gbp_cash",
                iban="NL88TEST0000000088",
                name="London cash",
                balance=1000.0,
                currency="GBP",
                is_active=True,
                is_manual=True,
            ),
            ExchangeRate(currency="GBP", rate=GBP_RATE, source="test"),
        ]
    )
    await db.flush()


async def _net_worth_eur(db: AsyncSession) -> float:
    """Net worth the way the app computes it: every balance folded through its currency."""
    rows = (await db.execute(select(Account.balance, Account.currency))).all()
    rates = await fx.load_rates(db)
    return sum(fx.to_eur(float(balance or 0.0), currency, rates) for balance, currency in rows)


@pytest.mark.asyncio
async def test_a_manual_transaction_is_stored_in_the_account_currency(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The row must not claim EUR while moving a GBP balance."""
    await _seed_gbp_account(db_session)

    response = await client.post(
        "/api/v1/transactions/manual",
        json={
            "account_id": "acc_gbp_cash",
            "booking_date": today_local().isoformat(),
            "amount": -100.0,
            "description": "Coffee",
        },
    )

    assert response.status_code in (200, 201), response.text
    body = response.json()
    assert body["currency"] == "GBP", (
        "the transaction claims EUR while the balance it moved is GBP — the same event is "
        "recorded in two different units"
    )
    assert body["amount"] == pytest.approx(-100.0)


@pytest.mark.asyncio
async def test_net_worth_moves_by_the_transactions_own_eur_value(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The invariant: what net worth loses equals what the transaction says it cost.

    Before the fix these disagreed by the exchange rate — net worth fell EUR 117 for a row
    that recorded EUR 100. That is the whole defect, stated as an equality.
    """
    await _seed_gbp_account(db_session)
    before = await _net_worth_eur(db_session)

    response = await client.post(
        "/api/v1/transactions/manual",
        json={
            "account_id": "acc_gbp_cash",
            "booking_date": today_local().isoformat(),
            "amount": -100.0,
            "description": "Coffee",
        },
    )
    assert response.status_code in (200, 201), response.text

    db_session.expire_all()
    after = await _net_worth_eur(db_session)
    rates = await fx.load_rates(db_session)

    txn = (
        await db_session.execute(select(Transaction).where(Transaction.id == response.json()["id"]))
    ).scalar_one()
    txn_eur = fx.to_eur(float(txn.amount), txn.currency, rates)

    assert after - before == pytest.approx(txn_eur, abs=0.01), (
        f"net worth moved {after - before:+.2f} EUR for a transaction recording "
        f"{txn_eur:+.2f} EUR — the ledger and the balance disagree by the exchange rate"
    )
    # And concretely: 100 GBP at 1.17 is EUR 117, not EUR 100.
    assert after - before == pytest.approx(-100.0 * GBP_RATE, abs=0.01)


@pytest.mark.asyncio
async def test_the_balance_still_moves_by_the_amount_the_user_typed(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The guard against over-correcting.

    The balance arithmetic was never wrong — only the label was. A "fix" that instead
    converted the input into the account's currency would silently reinterpret every manual
    entry as EUR, which no field on the request supports and no other ingest path does.
    """
    await _seed_gbp_account(db_session)

    await client.post(
        "/api/v1/transactions/manual",
        json={
            "account_id": "acc_gbp_cash",
            "booking_date": today_local().isoformat(),
            "amount": -100.0,
            "description": "Coffee",
        },
    )

    db_session.expire_all()
    account = await db_session.get(Account, "acc_gbp_cash")
    assert account is not None
    assert account.balance == pytest.approx(900.0), (
        "the amount was re-interpreted as EUR and converted into GBP — the user typed 100 on "
        "a GBP account and meant 100 GBP"
    )


@pytest.mark.asyncio
async def test_a_eur_account_is_unaffected(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The common case: identical behaviour, since the account currency is already EUR."""
    db_session.add(
        Account(
            id="acc_eur_cash",
            iban="NL87TEST0000000087",
            name="Wallet",
            balance=500.0,
            currency="EUR",
            is_active=True,
            is_manual=True,
        )
    )
    await db_session.flush()

    response = await client.post(
        "/api/v1/transactions/manual",
        json={
            "account_id": "acc_eur_cash",
            "booking_date": today_local().isoformat(),
            "amount": -25.0,
            "description": "Lunch",
        },
    )

    assert response.status_code in (200, 201), response.text
    assert response.json()["currency"] == "EUR"

    db_session.expire_all()
    account = await db_session.get(Account, "acc_eur_cash")
    assert account is not None
    assert account.balance == pytest.approx(475.0)
