"""The copilot's superlatives rank in EUR, and a cap may not decide which rows are candidates.

WHAT THIS GATES, and the measurement that produced it (sweep of 29 aug 2026, "a cap is a drawing
decision, never a counting decision"): `biggest_expense` and `biggest_income` fetched candidates
with `order_by(Transaction.amount).limit(25)` — RAW magnitude — and then chose the winner with
`fx.to_eur`. The comment above the query already said why that cannot work ("a large
foreign-currency charge can outrank a bigger raw local one"), so the conversion had been applied to
the winner and not to the selection.

The fixture below is that exact shape: twenty-five expenses of 100.00 EUR and one of 96.00 GBP.
At the ECB's 0.80 GBP a euro the pound is worth 120.00 EUR — the true largest — but it ranks twenty-sixth on
raw magnitude, so under the old code it never entered the candidate set and the copilot answered
with the wrong amount AND the wrong counterparty. Twenty-five is deliberate: one fewer and the cap
would not bite, which is the trap `test_dashboard_scope_filters.py` fell into with a one-row
fixture.
"""
from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction

_TODAY = date(2026, 6, 20)
_DAY = date(2026, 6, 5)

# One under the old `.limit(25)`: the pound has to be pushed out of the window to be measured.
_FILLERS = 25


def _pin(monkeypatch):
    monkeypatch.setattr("app.services.assistant.today_local", lambda: _TODAY)
    monkeypatch.setattr("app.api.v1.endpoints._dashboard_helpers.today_local", lambda: _TODAY)


def _txn(tid: str, acc: str, amount: float, cur: str, name: str) -> Transaction:
    return Transaction(
        id=tid, account_id=acc, booking_date=_DAY, value_date=_DAY,
        amount=amount, currency=cur, counterparty_name=name, is_internal_transfer=False,
    )


async def _seed(db: AsyncSession, *, sign: int, rate_for_gbp: float | None = 1.25) -> None:
    rows: list = [
        Account(id="acc_eur", iban="NL00EUR0000000009", name="Main", balance=1000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True),
        Account(id="acc_gbp", iban="NL00GBP0000000009", name="London", balance=500.0,
                currency="GBP", is_active=True, is_manual=False, is_own_account=True),
    ]
    if rate_for_gbp is not None:
        # With its ECB quote: a rate typed without one is withheld by the copilot, as on the dashboard.
        rows.append(ExchangeRate(currency="GBP", rate=rate_for_gbp, quote="0.8", source="ecb"))
    db.add_all(rows)
    await db.flush()

    # Twenty-five at 100.00 EUR, all larger in RAW magnitude than the pound beside them.
    db.add_all([
        _txn(f"sc{i}", "acc_eur", sign * 100.0, "EUR", f"Local {i}") for i in range(_FILLERS)
    ])
    # 96.00 GBP = 120.00 EUR — the true extreme, and twenty-sixth by raw magnitude.
    db.add_all([_txn("sc_gbp", "acc_gbp", sign * 96.0, "GBP", "London Landlord")])
    await db.commit()


async def _ask(client: AsyncClient, q: str) -> dict:
    r = await client.post("/api/v1/assistant/ask", json={"question": q, "locale": "en"})
    assert r.status_code == 200, r.text
    return r.json()


@pytest.mark.asyncio
async def test_biggest_expense_ranks_in_eur_not_raw(
    client: AsyncClient, db_session: AsyncSession, monkeypatch
):
    _pin(monkeypatch)
    await _seed(db_session, sign=-1)

    a = await _ask(client, "What was my biggest expense this month?")
    assert a["intent"] == "biggest_expense"
    # 96.00 GBP at 0.80 a euro — not the 100.00 that wins on raw magnitude.
    assert a["value"] == pytest.approx(120.0)
    assert a["entity"] == "London Landlord"


@pytest.mark.asyncio
async def test_biggest_income_ranks_in_eur_not_raw(
    client: AsyncClient, db_session: AsyncSession, monkeypatch
):
    _pin(monkeypatch)
    await _seed(db_session, sign=1)

    a = await _ask(client, "What was my biggest income this month?")
    assert a["intent"] == "biggest_income"
    assert a["value"] == pytest.approx(120.0)
    assert a["entity"] == "London Landlord"


@pytest.mark.asyncio
async def test_a_currency_without_a_rate_makes_the_superlative_unanswerable(
    client: AsyncClient, db_session: AsyncSession, monkeypatch
):
    """A rate we do not have is not a reason to answer with the biggest one we could convert.

    `fx.to_eur` yields NaN for a missing rate, and a bare `max` absorbs it — every comparison
    against NaN is False, so the running maximum simply survives and second place is returned
    wearing the name of the answer. The copilot withholds instead.
    """
    _pin(monkeypatch)
    await _seed(db_session, sign=-1, rate_for_gbp=None)

    a = await _ask(client, "What was my biggest expense this month?")
    assert a["intent"] == "biggest_expense"
    # Withheld, never a biggest expense of 0 (#1849), with the currency that stopped it named.
    assert a["value"] is None
    assert a["unconvertible_currencies"] == ["GBP"]
    assert a.get("entity") in (None, "")
