"""The spent side and a currency with no rate: withheld, never a 1:1 count (D5, #1729).

D5 was written when ``fx.to_eur`` valued a currency absent from the loaded rates at 1.0, and the
spent side (the safe-to-spend burn and runway, the envelope-board spent and total_available) flagged
that caller-side (``fx_disclosure``) with ``fx_fallback_used``. ``fx.to_eur`` now yields NaN: the
board withholds its spent side on the same detector, and the burn and runway are withheld with no
one-to-one flag beside them. An all-EUR install never trips either.
"""
from datetime import date, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import fx_disclosure


def _account(account_id: str) -> Account:
    return Account(
        id=account_id,
        iban=f"NL91FXD{account_id[-11:].upper():0>11}",
        name="FX-disclosure account",
        balance=0.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
        is_own_account=True,
    )


@pytest.mark.asyncio
async def test_spent_side_fx_fallback_detects_missing_rate(db_session: AsyncSession):
    account = _account("acc_fxdunit")
    db_session.add(account)
    await db_session.flush()
    db_session.add_all(
        [
            Transaction(id="fxd_eur", account_id=account.id, booking_date=date(2026, 6, 10),
                        amount=-10.0, currency="EUR", is_internal_transfer=False),
            Transaction(id="fxd_usd", account_id=account.id, booking_date=date(2026, 6, 11),
                        amount=-20.0, currency="USD", is_internal_transfer=False),
        ]
    )
    await db_session.commit()

    conditions = [Transaction.amount < 0]
    # USD present but no USD rate → fx.to_eur yields NaN for it → detected.
    assert await fx_disclosure.spent_side_fx_fallback(db_session, conditions, {"EUR": 1.0}) is True
    # USD rate present → no fallback.
    assert await fx_disclosure.spent_side_fx_fallback(db_session, conditions, {"EUR": 1.0, "USD": 1.1}) is False
    # An all-EUR window never trips it, even with USD data elsewhere in the ledger.
    assert (
        await fx_disclosure.spent_side_fx_fallback(
            db_session, [Transaction.currency == "EUR"], {"EUR": 1.0}
        )
        is False
    )


@pytest.mark.asyncio
async def test_a_withheld_burn_carries_no_one_to_one_flag(
    client: AsyncClient, db_session: AsyncSession
):
    account = _account("acc_burnfx")
    db_session.add(account)
    await db_session.flush()
    # A gold expense in a prior month (inside the 6-month burn window) with no XAU rate loaded, on
    # its 1st: the burn counts only months the ledger saw whole (#1622).
    prior = (today_local().replace(day=1) - timedelta(days=1)).replace(day=1)
    db_session.add(
        Transaction(id="burn_xau", account_id=account.id, booking_date=prior,
                    amount=-100.0, currency="XAU", counterparty_iban="NL00EXTERN0000009",
                    is_internal_transfer=False),
    )
    await db_session.commit()

    body = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    # #1729: the amount is not counted 1:1 — `fx.to_eur` yields NaN, so the burn and the runway
    # are withheld. A flag that says "counted one-to-one" beside them says what did not happen.
    assert body["monthly_burn"] is None
    assert body["runway_months"] is None
    assert "fx_fallback_used" not in body["monthly_burn_trace"]["flags"]
    assert "fx_fallback_used" not in body["runway_trace"]["flags"]


@pytest.mark.asyncio
async def test_safe_to_spend_eur_only_has_no_burn_fallback(
    client: AsyncClient, db_session: AsyncSession
):
    account = _account("acc_burneur")
    db_session.add(account)
    await db_session.flush()
    # On the 1st of last month, so the month is inside the burn and the check measures it (#1622).
    prior = (today_local().replace(day=1) - timedelta(days=1)).replace(day=1)
    db_session.add(
        Transaction(id="burn_eur", account_id=account.id, booking_date=prior,
                    amount=-100.0, currency="EUR", counterparty_iban="NL00EXTERN0000010",
                    is_internal_transfer=False),
    )
    await db_session.commit()

    body = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    assert "fx_fallback_used" not in body["monthly_burn_trace"]["flags"]


@pytest.mark.asyncio
async def test_envelope_board_spent_side_flags_fx_fallback(
    client: AsyncClient, db_session: AsyncSession
):
    account = _account("acc_boardfx")
    db_session.add(account)
    await db_session.flush()
    today = today_local()
    month_key = f"{today.year:04d}-{today.month:02d}"
    # A USD expense this month in a budgeted category, with no USD rate loaded.
    db_session.add(
        Transaction(id="board_usd", account_id=account.id, booking_date=today.replace(day=1),
                    amount=-40.0, currency="USD", category_id="cat_groceries",
                    is_internal_transfer=False),
    )
    await db_session.commit()

    board = (await client.get("/api/v1/budgets/envelopes", params={"month_key": month_key})).json()

    # IT USED TO ASSERT THE FLAG, and a flag beside a figure is not something a reader acts on.
    # The spent side folds through `money_agg`, which now yields NaN for a currency with no rate,
    # so the board withholds its spend and what is left this month rather than reporting LESS
    # spending than there was — which is the direction that error always goes.
    assert board["total_spent"] is None
    assert board["total_available"] is None
    trace = board["total_available_trace"]
    assert trace is not None, "the explanation is exactly what is needed when the figure is gone"
    assert trace["result"] is None
    assert [step["op"] for step in trace["steps"]] == ["fx_rate_missing"]
