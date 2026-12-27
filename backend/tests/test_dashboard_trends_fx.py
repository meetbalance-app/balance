"""Dashboard figures that mixed a native amount with a EUR one (#253 and its siblings).

`Transaction.amount` and `Account.balance` are stored in the row's OWN currency —
`money_agg` exists precisely because raw SQL sums add unlike currencies 1:1. Two handlers in
`dashboard_trends.py` read those columns and published or compared them as if they were
already euros. Both are silent on an all-EUR install, which is every install until it is not,
and both produce a number a person acts on.

The currencies here are chosen to make the failure loud in opposite directions: HUF (~0.0025
EUR) inflates a native figure ~400x, and USD (~0.5 EUR) doubles one. A test written only
against a currency near parity would pass with the bug still in place.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import now_utc, today_local
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction


def _insight(payload: list[dict], kind: str) -> dict | None:
    return next((row for row in payload if row["type"] == kind), None)


class TestLargeDebitInsight:
    """The pill selects, ranks AND publishes — a fix to only the last one is not a fix."""

    @pytest.mark.asyncio
    async def test_a_weak_currency_debit_is_not_reported_as_a_huge_one(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """The measured failure: a 10,000 HUF coffee shown as "Large debit: €10,000".

        10,000 HUF is EUR 25 — BELOW the EUR 40 threshold this window produces, so it should
        not be selected at all. Before the fix it was selected (native 10,000 beats a EUR
        threshold of 40), ranked first (native ordering), and published as its native number,
        which the frontend then euro-formats. A 400x overstatement that also HID the genuine
        EUR 2,500 debit behind it.
        """
        today = today_local()
        db_session.add_all(
            [
                Account(
                    id="acc_eur_ld",
                    iban="NL95TEST0000000095",
                    name="Main",
                    balance=5000.0,
                    currency="EUR",
                    is_active=True,
                    is_own_account=True,
                ),
                Account(
                    id="acc_huf_ld",
                    iban="NL96TEST0000000096",
                    name="Budapest",
                    balance=500000.0,
                    currency="HUF",
                    is_active=True,
                    is_own_account=True,
                ),
                ExchangeRate(currency="HUF", rate=0.0025, source="test"),
            ]
        )
        # Twelve EUR 50 debits -> EUR 600 over 30 days -> daily_avg 20 -> threshold EUR 40. Twelve, not six:
        # below twelve debits the window has no normal and the pill says nothing (#763).
        for i in range(12):
            db_session.add(
                Transaction(
                    id=f"ld_base_{i}",
                    account_id="acc_eur_ld",
                    booking_date=today - timedelta(days=i + 1),
                    amount=-50.0,
                    currency="EUR",
                    counterparty_name="Supermarket",
                )
            )
        # EUR 25 in HUF — under the threshold, and the largest NATIVE number in the window.
        db_session.add(
            Transaction(
                id="ld_huf_small",
                account_id="acc_huf_ld",
                booking_date=today - timedelta(days=2),
                amount=-10000.0,
                currency="HUF",
                counterparty_name="Budapest Cafe",
            )
        )
        await db_session.flush()

        payload = (await client.get("/api/v1/dashboard/insights")).json()
        insight = _insight(payload, "large_debit")

        assert insight is None or "Budapest Cafe" not in insight["text"], (
            f"a EUR 25 debit was reported as a large one: {insight}"
        )
        if insight is not None:
            assert insight["value"] < 1000, (
                f"a native amount was published as euros: {insight['value']}"
            )

    @pytest.mark.asyncio
    async def test_the_genuinely_largest_debit_wins_across_currencies(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Ranking is by EUR value, so a big native number cannot outrank a bigger real one."""
        today = today_local()
        db_session.add_all(
            [
                Account(
                    id="acc_eur_rank",
                    iban="NL97TEST0000000097",
                    name="Main",
                    balance=5000.0,
                    currency="EUR",
                    is_active=True,
                    is_own_account=True,
                ),
                Account(
                    id="acc_huf_rank",
                    iban="NL98TEST0000000098",
                    name="Budapest",
                    balance=500000.0,
                    currency="HUF",
                    is_active=True,
                    is_own_account=True,
                ),
                ExchangeRate(currency="HUF", rate=0.0025, source="test"),
            ]
        )
        for i in range(12):
            db_session.add(
                Transaction(
                    id=f"rank_base_{i}",
                    account_id="acc_eur_rank",
                    booking_date=today - timedelta(days=i + 1),
                    amount=-50.0,
                    currency="EUR",
                    counterparty_name="Supermarket",
                )
            )
        db_session.add_all(
            [
                # EUR 2,500 — the real answer.
                Transaction(
                    id="rank_real",
                    account_id="acc_eur_rank",
                    booking_date=today - timedelta(days=3),
                    amount=-2500.0,
                    currency="EUR",
                    counterparty_name="Roof Repair",
                ),
                # 200,000 HUF = EUR 500. Bigger number, smaller amount.
                Transaction(
                    id="rank_huf",
                    account_id="acc_huf_rank",
                    booking_date=today - timedelta(days=2),
                    amount=-200000.0,
                    currency="HUF",
                    counterparty_name="Budapest Hotel",
                ),
            ]
        )
        await db_session.flush()

        payload = (await client.get("/api/v1/dashboard/insights")).json()
        insight = _insight(payload, "large_debit")

        assert insight is not None, "the EUR 2,500 debit should have produced an insight"
        assert "Roof Repair" in insight["text"], (
            f"the largest EUR debit lost to a larger native number: {insight['text']}"
        )
        assert insight["value"] == pytest.approx(2500.0)

    @pytest.mark.asyncio
    async def test_an_all_eur_install_is_unaffected(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """The common case must behave exactly as before — every rate is 1.0."""
        today = today_local()
        db_session.add(
            Account(
                id="acc_only_eur",
                iban="NL99TEST0000000099",
                name="Main",
                balance=5000.0,
                currency="EUR",
                is_active=True,
                is_own_account=True,
            )
        )
        for i in range(12):
            db_session.add(
                Transaction(
                    id=f"eur_base_{i}",
                    account_id="acc_only_eur",
                    booking_date=today - timedelta(days=i + 1),
                    amount=-50.0,
                    currency="EUR",
                    counterparty_name="Supermarket",
                )
            )
        db_session.add(
            Transaction(
                id="eur_big",
                account_id="acc_only_eur",
                booking_date=today - timedelta(days=2),
                amount=-900.0,
                currency="EUR",
                counterparty_name="Dentist",
            )
        )
        await db_session.flush()

        insight = _insight((await client.get("/api/v1/dashboard/insights")).json(), "large_debit")

        assert insight is not None
        assert "Dentist" in insight["text"]
        assert insight["value"] == pytest.approx(900.0)


class TestSavingsGoals:
    """#253: the balance is native, the goal is EUR by the model's own contract."""

    @pytest.mark.asyncio
    async def test_a_foreign_balance_is_converted_before_meeting_a_eur_goal(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """3,000 USD against a 10,000 EUR goal is 15% of the way, not 30%.

        `Account.savings_goal` is documented as "a savings target in EUR" while
        `Account.balance` is "in `currency` units", so the raw comparison overstated progress
        by the whole exchange rate — and /dashboard/networth valued the same account at half
        what this card claimed.
        """
        db_session.add_all(
            [
                Account(
                    id="acc_usd_goal",
                    iban="NL90TEST0000000090",
                    name="Travel fund",
                    balance=3000.0,
                    currency="USD",
                    is_active=True,
                    is_manual=True,
                    manual_account_kind="savings",
                    savings_goal=10000.0,
                    savings_target_date=date(today_local().year + 1, 1, 1),
                ),
                ExchangeRate(currency="USD", rate=0.5, source="test"),
            ]
        )
        await db_session.flush()

        goals = (await client.get("/api/v1/dashboard/savings-goals")).json()

        goal = next(row for row in goals if row["account_id"] == "acc_usd_goal")
        assert goal["current_balance"] == pytest.approx(1500.0), (
            "the USD balance was published as euros — the card overstates savings by the rate"
        )
        assert goal["progress"] == pytest.approx(0.15, abs=0.001), (
            f"progress reads {goal['progress']:.0%} instead of 15%"
        )

    @pytest.mark.asyncio
    async def test_a_eur_account_is_unchanged(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        db_session.add(
            Account(
                id="acc_eur_goal",
                iban="NL89TEST0000000089",
                name="Buffer",
                balance=2500.0,
                currency="EUR",
                is_active=True,
                is_manual=True,
                manual_account_kind="savings",
                savings_goal=10000.0,
            )
        )
        await db_session.flush()

        goals = (await client.get("/api/v1/dashboard/savings-goals")).json()

        goal = next(row for row in goals if row["account_id"] == "acc_eur_goal")
        assert goal["current_balance"] == pytest.approx(2500.0)
        assert goal["progress"] == pytest.approx(0.25, abs=0.001)

    @pytest.mark.asyncio
    async def test_a_deposit_in_another_currency_is_converted_in_its_own(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """#1727: 400 USD arriving on a EUR account is EUR 200 of pace, not EUR 400.

        The deposits were summed per account and the sum converted with the ACCOUNT's currency,
        so a booking in another currency counted as if it were in the account's own.
        """
        first_of_last_month = (today_local().replace(day=1) - timedelta(days=1)).replace(day=1)
        db_session.add_all(
            [
                Account(
                    id="acc_eur_goal_usd_in",
                    iban="NL88TEST0000000088",
                    name="House fund",
                    balance=2500.0,
                    currency="EUR",
                    is_active=True,
                    savings_goal=10000.0,
                    savings_target_date=date(today_local().year + 2, 1, 1),
                    # Added now on Python's clock: SQLite's default stays behind under --travel-to,
                    # and an account added a year ago has six whole months to divide by (#1929).
                    created_at=now_utc(),
                ),
                # Seen from the 1st of last month: one whole month, so the pace is that month's.
                Transaction(
                    id="goal_usd_deposit",
                    account_id="acc_eur_goal_usd_in",
                    booking_date=first_of_last_month,
                    amount=400.0,
                    currency="USD",
                    counterparty_name="Brokerage",
                ),
                ExchangeRate(currency="USD", rate=0.5, source="test"),
            ]
        )
        await db_session.flush()

        goals = (await client.get("/api/v1/dashboard/savings-goals")).json()

        goal = next(row for row in goals if row["account_id"] == "acc_eur_goal_usd_in")
        assert goal["recent_monthly_rate"] == pytest.approx(200.0), (
            "the USD deposit was counted as euros — the pace overstates what arrived by the rate"
        )
