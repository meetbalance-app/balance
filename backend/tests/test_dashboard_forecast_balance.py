"""The forecast card answers the PAYMENT ACCOUNT, not net worth.

Owner ruling of 2026-08-04, on the designer's advice recorded in her `kaarten.json`
(`prognose.adviesV413`, which sat behind a JSON syntax error for weeks). Her two reasons:

  1. Net worth already has a card of its own. A forecast of net worth leaves two cards
     answering the same quantity, and one of them is the other plus time.
  2. "Do I make it to the end of the month" is a board question -- you can act on it today.
     "Where am I heading" is a report question, and the board answers the first kind.

So the contract locked here is that `projected_balance` reconciles to the buffer plus the
month's expected remainder, that it is a DIFFERENT figure from the net-worth projection that
used to be the answer, and that it is absent rather than zero when it cannot be computed.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.investment import Investment
from app.models.transaction import Transaction


async def _payment_account(db_session: AsyncSession, balance: float) -> Account:
    account = Account(
        id="acc_forecast_balance",
        iban="NL90ABNA0777666555",
        name="Forecast Balance Account",
        balance=balance,
        currency="EUR",
        is_active=True,
        is_manual=False,
    )
    db_session.add(account)
    await db_session.flush()
    return account


@pytest.mark.asyncio
async def test_projected_balance_is_the_buffer_plus_the_months_remainder(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    account = await _payment_account(db_session, balance=2_000.0)
    today = today_local()
    month_start = today.replace(day=1)

    # A little history so the forecast has a baseline to extrapolate from at all.
    rows = []
    for back in range(1, 4):
        anchor = (month_start - timedelta(days=1)).replace(day=1)
        for _ in range(back - 1):
            anchor = (anchor - timedelta(days=1)).replace(day=1)
        rows += [
            Transaction(
                id=f"txn_fb_in_{back}",
                account_id=account.id,
                booking_date=anchor,
                amount=3_000.0,
                currency="EUR",
            ),
            Transaction(
                id=f"txn_fb_out_{back}",
                account_id=account.id,
                booking_date=anchor,
                amount=-2_400.0,
                currency="EUR",
            ),
        ]
    db_session.add_all(rows)
    await db_session.flush()

    payload = (await client.get("/api/v1/dashboard/forecast")).json()

    assert payload["current_balance"] is not None
    assert payload["projected_balance"] is not None
    # The identity the card's reading line depends on: the delta it prints is exactly the
    # month's expected remainder, so "+X" beside the figure is the same X the drawer explains.
    assert payload["projected_balance"] == pytest.approx(
        payload["current_balance"] + payload["expected_net_remaining"]
    )


@pytest.mark.asyncio
async def test_the_balance_answer_is_not_the_net_worth_answer(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The whole point of the ruling: these must be two different figures.

    An INVESTMENT is the cleanest wedge between them — `net_worth` sums active investments
    alongside account balances, and the buffer sums accounts only. The first draft of this test
    used an Account with `manual_account_kind="asset"`, which does not exist: that column takes
    'savings' or 'checking' and nothing else, so the row landed in the buffer and the two figures
    came out identical. The test was wrong, not the endpoint.
    """
    await _payment_account(db_session, balance=1_500.0)
    db_session.add(
        Investment(
            id="inv_forecast",
            name="Forecast Holding",
            current_value=50_000.0,
            currency="EUR",
            is_active=True,
        )
    )
    await db_session.flush()

    payload = (await client.get("/api/v1/dashboard/forecast")).json()

    assert payload["current_balance"] is not None
    assert payload["current_balance"] != pytest.approx(payload["current_net_worth"])
    assert payload["projected_balance"] != pytest.approx(payload["projected_net_worth"])


@pytest.mark.asyncio
async def test_a_savings_account_is_not_part_of_the_answer(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """`current_balance` is the safe-to-spend buffer, and that excludes savings on purpose --
    money set aside is not money that carries you to the end of the month."""
    await _payment_account(db_session, balance=1_000.0)
    savings = Account(
        id="acc_forecast_savings",
        iban="NL90ABNA0111222333",
        name="Forecast Savings",
        balance=9_000.0,
        currency="EUR",
        is_active=True,
        is_manual=True,
        manual_account_kind="savings",
    )
    db_session.add(savings)
    await db_session.flush()

    payload = (await client.get("/api/v1/dashboard/forecast")).json()

    assert payload["current_balance"] == pytest.approx(1_000.0)


@pytest.mark.asyncio
async def test_the_fields_are_present_even_on_an_empty_install(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """No accounts at all: the buffer is a real zero (nothing is on the accounts), so the field
    is present. Absent is reserved for 'could not be computed', which is a different thing."""
    payload = (await client.get("/api/v1/dashboard/forecast")).json()

    assert "current_balance" in payload
    assert "projected_balance" in payload
