"""Integration smoke test for the forecast endpoint (F3)."""
from __future__ import annotations

from datetime import date, timedelta

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.merchant import Merchant, MerchantAlias
from app.models.transaction import Transaction


@pytest.mark.asyncio
@time_machine.travel("2026-06-10 12:00:00", tick=False)
async def test_forecast_endpoint_returns_current_month(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The card's month from a ledger small enough to work out by hand (#1726). It asked for ranges
    only — a projection at or above what was spent, a score between 0 and 1 — and a projection that
    read one month of history, or none, passed them as well as the right one.

    Asked on 10 June, 20 of 30 days left. The ledger begins on 1 April, so April and May are whole
    months seen (#763): 300 spent in April, 600 in May, 120 so far in June, no income, no bill that
    recurs (each row goes to another payee).
    """
    account = Account(
        id="acc_forecast",
        iban="NL90ABNA0123456780",
        name="Forecast Account",
        balance=5000.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
    )
    db_session.add(account)
    await db_session.flush()

    for tid, day, amount, payee in (
        ("txn_forecast_april", date(2026, 4, 1), -300.0, "NL00EXTERN0000011"),
        # A row outside the running month must not affect the actuals.
        ("txn_forecast_prev", date(2026, 5, 31), -600.0, "NL00EXTERN0000012"),
        ("txn_forecast_expense", date(2026, 6, 1), -120.0, "NL00EXTERN0000013"),
    ):
        db_session.add(
            Transaction(
                id=tid,
                account_id=account.id,
                booking_date=day,
                value_date=day,
                amount=amount,
                currency="EUR",
                counterparty_iban=payee,
            )
        )
    await db_session.flush()

    resp = await client.get("/api/v1/dashboard/forecast")
    assert resp.status_code == 200
    data = resp.json()

    assert data["month"] == "2026-06"
    assert (data["days_total"], data["days_elapsed"], data["remaining_days"]) == (30, 10, 20)
    assert data["remaining_fraction"] == pytest.approx(20 / 30)
    assert data["actual_expenses"] == pytest.approx(120.0)
    assert data["current_net_worth"] == pytest.approx(5000.0)
    # The baseline is the mean of the two whole months, (300 + 600) / 2 = 450, and the 20 days
    # left spend two thirds of it: 120 + 450 × 20/30 = 420. Nothing comes in.
    assert data["based_on_months"] == 2
    assert data["baseline_expenses"] == pytest.approx(450.0)
    assert data["projected_expenses"] == pytest.approx(420.0)
    assert data["projected_income"] == pytest.approx(0.0)
    assert data["projected_net"] == pytest.approx(-420.0)
    # 5,000 now, less the 300 still to be spent.
    assert data["projected_net_worth"] == pytest.approx(4700.0)
    # Confidence, factor by factor: two of six months seen (0.35 × 2/6), a third of the month gone
    # (0.2 × 1/3), no income yet and none expected (0.2 × 0.5), and 300 against 600 — a spread of
    # a third of the mean, scored 1 − (1/3)/0.8 (0.25 × 7/12).
    factors = {f["key"]: f["score"] for f in data["confidence_factors"]}
    assert factors == {
        "history_coverage": pytest.approx(2 / 6),
        "month_progress": pytest.approx(1 / 3),
        "income_visibility": pytest.approx(0.5),
        "expense_stability": pytest.approx(7 / 12),
    }
    assert data["confidence_score"] == pytest.approx(
        0.35 * 2 / 6 + 0.2 / 3 + 0.2 * 0.5 + 0.25 * 7 / 12
    )
    assert data["confidence_level"] == "low"


@pytest.mark.asyncio
@time_machine.travel("2026-06-10 12:00:00", tick=False)
async def test_forecast_upcoming_recurring_normalizes_merchant_labels(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    today = today_local()

    account = Account(
        id="acc_forecast_recurring_label",
        iban="NL90ABNA0123456789",
        name="Forecast Recurring Labels",
        balance=1000.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
    )
    db_session.add(account)
    await db_session.flush()

    for idx, days_ago in enumerate([20, 13, 6], start=1):
        booking_day = today - timedelta(days=days_ago)
        db_session.add(
            Transaction(
                id=f"txn_forecast_recurring_label_{idx}",
                account_id=account.id,
                booking_date=booking_day,
                value_date=booking_day,
                amount=-12.99,
                currency="EUR",
                counterparty_name="SpotifyAB",
                counterparty_iban="NL00EXTERN0000100",
                description="Spotify Premium",
                is_internal_transfer=False,
            )
        )
    await db_session.commit()

    resp = await client.get("/api/v1/dashboard/forecast")
    assert resp.status_code == 200
    data = resp.json()
    assert any(item["label"] == "Spotify" for item in data["upcoming_recurring"])


@pytest.mark.asyncio
@time_machine.travel("2026-06-10 12:00:00", tick=False)
async def test_forecast_upcoming_recurring_prefers_latest_amount_when_higher(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    today = today_local()

    account = Account(
        id="acc_forecast_recurring_latest_amount",
        iban="NL90ABNA0123456798",
        name="Forecast Recurring Latest Amount",
        balance=2500.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
    )
    db_session.add(account)
    await db_session.flush()

    recurring_samples = [
        ("txn_forecast_latest_amount_1", 20, -75.0),
        ("txn_forecast_latest_amount_2", 13, -75.0),
        ("txn_forecast_latest_amount_3", 6, -95.0),
    ]

    for tx_id, days_ago, amount in recurring_samples:
        booking_day = today - timedelta(days=days_ago)
        db_session.add(
            Transaction(
                id=tx_id,
                account_id=account.id,
                booking_date=booking_day,
                value_date=booking_day,
                amount=amount,
                currency="EUR",
                counterparty_name="Gym Club",
                counterparty_iban="NL00EXTERN0000101",
                description="Gym membership",
                is_internal_transfer=False,
            )
        )

    await db_session.commit()

    resp = await client.get("/api/v1/dashboard/forecast")
    assert resp.status_code == 200
    data = resp.json()

    upcoming = [item for item in data["upcoming_recurring"] if item["label"] == "Gym Club"]
    assert upcoming, "Expected Gym Club in upcoming recurring list"
    assert upcoming[0]["amount"] == 95.0


@pytest.mark.asyncio
@time_machine.travel("2026-06-10 12:00:00", tick=False)
async def test_forecast_upcoming_recurring_keeps_specific_label_when_canonical_is_generic(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    today = today_local()

    account = Account(
        id="acc_forecast_generic_canonical",
        iban="NL90ABNA0123456797",
        name="Forecast Generic Canonical",
        balance=3500.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
    )
    db_session.add(account)
    await db_session.flush()

    recurring_groups = [
        (
            "Gemeente Voorbeeldstad",
            "Gemeente",
            "NL00EXTERN0000201",
            -100.0,
        ),
        (
            "City Kliniek Voorbeeldstad",
            "City",
            "NL00EXTERN0000202",
            -50.0,
        ),
    ]

    for group_idx, (display_name, canonical_name, iban, amount) in enumerate(recurring_groups, start=1):
        merchant = Merchant(
            clean_name=canonical_name,
            category_id="cat_fixed_costs",
            source="test",
        )
        db_session.add(merchant)
        await db_session.flush()
        db_session.add(
            MerchantAlias(
                merchant_id=merchant.id,
                category_id="cat_fixed_costs",
                search_string=display_name.lower(),
                alias_type="name",
                source="test",
            )
        )

        for tx_idx, days_ago in enumerate([20, 13, 6], start=1):
            booking_day = today - timedelta(days=days_ago)
            db_session.add(
                Transaction(
                    id=f"txn_forecast_generic_{group_idx}_{tx_idx}",
                    account_id=account.id,
                    booking_date=booking_day,
                    value_date=booking_day,
                    amount=amount,
                    currency="EUR",
                    counterparty_name=display_name,
                    counterparty_iban=iban,
                    description=f"{display_name} maandbetaling",
                    is_internal_transfer=False,
                )
            )

    await db_session.commit()

    resp = await client.get("/api/v1/dashboard/forecast")
    assert resp.status_code == 200
    data = resp.json()

    labels = {item["label"] for item in data["upcoming_recurring"]}
    assert "Gemeente Voorbeeldstad" in labels
    assert "City Kliniek Voorbeeldstad" in labels


@pytest.mark.asyncio
@time_machine.travel("2026-06-10 12:00:00", tick=False)
async def test_the_baseline_averages_observed_months_only(client: AsyncClient, db_session: AsyncSession) -> None:
    """#763 (forecast): a month the ledger only partly saw is not an averaged month. Rows on the
    28th–30th of April and all through May, forecast asked on 10 June: April is not observed (the
    ledger began on the 28th), May is, so the average is based on ONE month, not two — and the same
    ledger with its first row on 1 April averages two."""
    account = Account(
        id="acc_observed", iban="NL90ABNA0123456781", name="Observed", balance=1000.0,
        currency="EUR", is_active=True, is_manual=False,
    )
    db_session.add(account)
    await db_session.flush()
    rows = [
        ("txn_apr_28", date(2026, 4, 28), -40.0),
        ("txn_apr_30", date(2026, 4, 30), -60.0),
        ("txn_may_02", date(2026, 5, 2), -500.0),
        ("txn_may_20", date(2026, 5, 20), 2500.0),
        ("txn_jun_03", date(2026, 6, 3), -80.0),
    ]
    for txn_id, day, amount in rows:
        db_session.add(
            Transaction(
                id=txn_id, account_id=account.id, booking_date=day, value_date=day, amount=amount,
                currency="EUR", counterparty_iban="NL00EXTERN0000001",
            )
        )
    await db_session.commit()

    resp = await client.get("/api/v1/dashboard/forecast")
    assert resp.status_code == 200, resp.text
    assert resp.json()["based_on_months"] == 1, "April was seen for three days; it is not a month"

    # The same ledger, syncing from the first of April: April counts.
    db_session.add(
        Transaction(
            id="txn_apr_01", account_id=account.id, booking_date=date(2026, 4, 1), value_date=date(2026, 4, 1),
            amount=-10.0, currency="EUR", counterparty_iban="NL00EXTERN0000001",
        )
    )
    await db_session.commit()
    resp = await client.get("/api/v1/dashboard/forecast")
    assert resp.json()["based_on_months"] == 2


@pytest.mark.asyncio
@time_machine.travel("2026-06-10 12:00:00", tick=False)
async def test_the_projection_prices_a_bill_as_the_card_and_safe_to_spend_do(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1578: one price per bill. An energy bill of 100 went up to 120 in May and is due again
    around 19 June. The card's list and Safe to spend set 120 aside (`projected_bill`: the
    last amount when it rose); the projection under the card, which the copilot's
    `forecast_month` reads as well, took the average and set 100 aside."""
    from app.api.v1.endpoints import _dashboard_helpers

    account = Account(
        id="acc_one_price", iban="NL90ABNA0123456783", name="One price", balance=2500.0,
        currency="EUR", is_active=True, is_manual=False,
    )
    db_session.add(account)
    await db_session.flush()
    for month, amount in ((1, 100.0), (2, 100.0), (3, 100.0), (4, 100.0), (5, 120.0)):
        day = date(2026, month, 20)
        db_session.add(
            Transaction(
                id=f"txn_one_price_{month}", account_id=account.id, booking_date=day,
                value_date=day, amount=-amount, currency="EUR", counterparty_name="Energie Co",
                counterparty_iban="NL00EXTERN0000102", description="Energy",
                is_internal_transfer=False,
            )
        )
    await db_session.commit()

    handed: list[float] = []
    real_build_forecast = _dashboard_helpers.build_forecast_in_base

    def _spy(**kwargs):
        # The bills reach the exact forecast as Money in the base (#1849).
        handed.append(float(kwargs["upcoming_fixed"].amount))
        return real_build_forecast(**kwargs)

    monkeypatch.setattr(_dashboard_helpers, "build_forecast_in_base", _spy)

    forecast = (await client.get("/api/v1/dashboard/forecast")).json()
    assert [item["amount"] for item in forecast["upcoming_recurring"]] == [pytest.approx(120.0)]
    assert handed == [pytest.approx(120.0)], "the projection set the average aside, not the card's price"
    safe = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    assert safe["upcoming_bills"] == pytest.approx(120.0)
