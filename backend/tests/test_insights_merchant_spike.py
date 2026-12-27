from __future__ import annotations

from datetime import date

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction

_TODAY = date(2026, 6, 20)


def _pin_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "app.api.v1.endpoints.dashboard_trends.today_local", lambda: _TODAY
    )


async def _seed_account(db_session: AsyncSession) -> Account:
    account = Account(
        id="acc_spike",
        iban="NL91TESTSPIKE00001",
        name="Spike account",
        balance=0.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
        is_own_account=True,
    )
    db_session.add(account)
    await db_session.flush()
    return account


def _txn(txn_id: str, *, day: date, amount: float, name: str) -> Transaction:
    return Transaction(
        id=txn_id,
        account_id="acc_spike",
        booking_date=day,
        value_date=day,
        amount=amount,
        currency="EUR",
        counterparty_name=name,
        is_internal_transfer=False,
    )


@pytest.mark.asyncio
async def test_insights_merchant_spike(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _pin_today(monkeypatch)
    await _seed_account(db_session)

    db_session.add_all(
        [
            # The ledger reaches 1 April, so April counts as a whole month (#1568): a month the
            # ledger began inside is not one of "the previous three".
            _txn("ledger_start", day=date(2026, 3, 30), amount=-5.0, name="Kiosk"),
            # Habitual merchant: ~€30/month in April and May, then €120 in June.
            _txn("spk_apr", day=date(2026, 4, 10), amount=-30.0, name="Coffee Bar"),
            _txn("spk_may", day=date(2026, 5, 10), amount=-30.0, name="Coffee Bar"),
            _txn("spk_jun", day=date(2026, 6, 5), amount=-120.0, name="Coffee Bar"),
            # Stable merchant: should not spike.
            _txn("stb_apr", day=date(2026, 4, 12), amount=-50.0, name="Grocer"),
            _txn("stb_may", day=date(2026, 5, 12), amount=-50.0, name="Grocer"),
            _txn("stb_jun", day=date(2026, 6, 6), amount=-52.0, name="Grocer"),
        ]
    )
    await db_session.commit()

    resp = await client.get("/api/v1/dashboard/insights")
    assert resp.status_code == 200
    insights = resp.json()

    spikes = [i for i in insights if i["type"] == "merchant_spike"]
    assert len(spikes) == 1
    spike = spikes[0]
    assert spike["params"]["name"] == "Coffee Bar"
    assert spike["params"]["ratio"] == pytest.approx(4.0)
    assert spike["params"]["current"] == pytest.approx(120.0)
    assert spike["params"]["avg"] == pytest.approx(30.0)


@pytest.mark.asyncio
async def test_insights_no_spike_for_one_off_merchant(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _pin_today(monkeypatch)
    await _seed_account(db_session)

    # A large one-off at a merchant with no history → covered by large_debit, not a spike.
    db_session.add(_txn("oneoff_jun", day=date(2026, 6, 5), amount=-300.0, name="New Shop"))
    await db_session.commit()

    resp = await client.get("/api/v1/dashboard/insights")
    assert resp.status_code == 200
    insights = resp.json()

    assert not [i for i in insights if i["type"] == "merchant_spike"]


@pytest.mark.asyncio
async def test_a_month_the_ledger_began_inside_is_not_a_usual_month(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A ledger begun on 10 April: April is a sliver, so the shop has one usual month, not two,
    and no spike is claimed (#1568)."""
    _pin_today(monkeypatch)
    await _seed_account(db_session)
    db_session.add_all([
        _txn("spk_apr", day=date(2026, 4, 10), amount=-30.0, name="Coffee Bar"),
        _txn("spk_may", day=date(2026, 5, 10), amount=-30.0, name="Coffee Bar"),
        _txn("spk_jun", day=date(2026, 6, 5), amount=-120.0, name="Coffee Bar"),
    ])
    await db_session.commit()

    insights = (await client.get("/api/v1/dashboard/insights")).json()

    assert [i for i in insights if i["type"] == "merchant_spike"] == []
