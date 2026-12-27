"""The savings pace is read from the goal account's own history, not from manual edits (#457).

`recent_monthly_rate` summed `AccountBalanceAdjustment` rows only — the deltas a person types
when they correct a manual account's balance by hand. A savings account that a bank syncs has
none of those, ever. So on the normal setup the pace was unmeasurable, `on_track` came back
null, and the card said so for every goal a reader had: the one figure the card exists to give
was missing precisely where the data was richest.

The deposits into a savings account are usually transfers from the reader's own current account,
so the internal-transfer flag must NOT filter them out — excluding them would empty the very
window this reads.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import now_utc, today_local
from app.models.account import Account
from app.models.account_balance_adjustment import AccountBalanceAdjustment
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction


def _fifteenth(months_ago: int) -> date:
    """The 15th of the month ``months_ago`` months before the running one: the pace averages whole
    months (#1741), so each deposit lands in one."""
    first = today_local().replace(day=1)
    for _ in range(months_ago):
        first = (first - timedelta(days=1)).replace(day=1)
    return first.replace(day=15)


#: Added seven months ago, so six whole months are seen whatever the bookings (#1741).
_ADDED_LONG_AGO = datetime.combine(_fifteenth(7), time(9, 0))


def _goal_account(account_id: str, iban: str, **kw: object) -> Account:
    return Account(
        id=account_id,
        iban=iban,
        name="Emergency fund",
        balance=kw.pop("balance", 4000.0),
        currency=kw.pop("currency", "EUR"),
        is_active=True,
        is_manual=kw.pop("is_manual", False),
        savings_goal=10000.0,
        savings_target_date=today_local() + timedelta(days=365),
        # Added now on Python's clock: SQLite's default stays behind under --travel-to (#1929).
        created_at=kw.pop("created_at", now_utc()),
        **kw,
    )


def _deposit(account_id: str, months_ago: int, amount: float, **kw: object) -> Transaction:
    return Transaction(
        id=f"txn_{account_id}_{months_ago}_{amount}",
        account_id=account_id,
        booking_date=_fifteenth(months_ago),
        amount=amount,
        currency=kw.pop("currency", "EUR"),
        description="Monthly transfer",
        **kw,
    )


class TestPaceFromHistory:
    @pytest.mark.asyncio
    async def test_a_synced_account_has_a_measured_pace(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Six months of EUR 200 transfers is a pace of EUR 200, and answers "on track?"."""
        db_session.add(_goal_account("acc_synced_goal", "NL01TEST0000000101"))
        db_session.add_all(
            [_deposit("acc_synced_goal", m, 200.0) for m in range(6)]
        )
        await db_session.flush()

        goals = (await client.get("/api/v1/dashboard/savings-goals")).json()

        goal = next(row for row in goals if row["account_id"] == "acc_synced_goal")
        assert goal["recent_monthly_rate"] == pytest.approx(200.0), (
            "the pace read only manual balance edits, of which a synced account has none"
        )
        assert goal["on_track"] is not None, (
            "with a measured pace the card can answer; it used to say it could not tell"
        )

    @pytest.mark.asyncio
    async def test_transfers_into_savings_are_not_filtered_as_internal(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Money moved from the reader's own current account IS the saving."""
        db_session.add(_goal_account("acc_internal_goal", "NL02TEST0000000102"))
        db_session.add_all(
            [_deposit("acc_internal_goal", m, 150.0, is_internal_transfer=True) for m in range(6)]
        )
        await db_session.flush()

        goals = (await client.get("/api/v1/dashboard/savings-goals")).json()

        goal = next(row for row in goals if row["account_id"] == "acc_internal_goal")
        assert goal["recent_monthly_rate"] == pytest.approx(150.0)

    @pytest.mark.asyncio
    async def test_a_withdrawal_does_not_count_as_saving(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """Only what came IN, matching what the adjustment sum has always counted."""
        db_session.add(
            _goal_account("acc_mixed_goal", "NL03TEST0000000103", created_at=_ADDED_LONG_AGO)
        )
        db_session.add_all(
            [
                _deposit("acc_mixed_goal", 1, 600.0),
                _deposit("acc_mixed_goal", 2, -300.0),
            ]
        )
        await db_session.flush()

        goals = (await client.get("/api/v1/dashboard/savings-goals")).json()

        goal = next(row for row in goals if row["account_id"] == "acc_mixed_goal")
        assert goal["recent_monthly_rate"] == pytest.approx(100.0), "600 in over six months"

    @pytest.mark.asyncio
    async def test_history_older_than_the_window_is_not_counted(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        db_session.add(_goal_account("acc_old_goal", "NL44RABO0123456789"))
        db_session.add(_deposit("acc_old_goal", 12, 6000.0))
        await db_session.flush()

        goals = (await client.get("/api/v1/dashboard/savings-goals")).json()

        goal = next(row for row in goals if row["account_id"] == "acc_old_goal")
        assert goal["recent_monthly_rate"] is None, "a year-old deposit is not this month's pace"

    @pytest.mark.asyncio
    async def test_a_foreign_account_reports_its_pace_in_euro(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """`required_monthly` is EUR-derived, so the pace compared against it must be too."""
        db_session.add(
            _goal_account("acc_usd_pace", "NL05TEST0000000105", currency="USD", balance=3000.0)
        )
        db_session.add(ExchangeRate(currency="USD", rate=0.5, source="test"))
        db_session.add_all(
            [_deposit("acc_usd_pace", m, 400.0, currency="USD") for m in range(6)]
        )
        await db_session.flush()

        goals = (await client.get("/api/v1/dashboard/savings-goals")).json()

        goal = next(row for row in goals if row["account_id"] == "acc_usd_pace")
        assert goal["recent_monthly_rate"] == pytest.approx(200.0), (
            "2400 USD over six months is EUR 200 a month at 0.5, not USD 400"
        )

    @pytest.mark.asyncio
    async def test_a_manual_account_still_counts_its_hand_typed_corrections(
        self, client: AsyncClient, db_session: AsyncSession
    ) -> None:
        """The old source keeps working — a manual account has no transactions to read."""
        db_session.add(
            _goal_account(
                "acc_manual_goal",
                "NL06TEST0000000106",
                is_manual=True,
                manual_account_kind="savings",
                created_at=_ADDED_LONG_AGO,
            )
        )
        db_session.add(
            AccountBalanceAdjustment(
                account_id="acc_manual_goal",
                old_balance=2200.0,
                new_balance=4000.0,
                delta=1800.0,
                reason="correction",
                # Stamped from the clock the pace window is measured by, not left to the database's
                # CURRENT_TIMESTAMP: one clock should decide whether a correction is recent. In the
                # last whole month, the newest the pace counts (#1741).
                created_at=datetime.combine(_fifteenth(1), time(12, 0)),
            )
        )
        await db_session.flush()

        goals = (await client.get("/api/v1/dashboard/savings-goals")).json()

        goal = next(row for row in goals if row["account_id"] == "acc_manual_goal")
        assert goal["recent_monthly_rate"] == pytest.approx(300.0)
