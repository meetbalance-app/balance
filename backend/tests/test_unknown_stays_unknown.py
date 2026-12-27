"""Unknown stays unknown (#1581): one amount no exchange rate converts is never a 0, a -100 % or a
"nan" at the backend places that used to turn it into one.

`fx.to_eur` yields not-a-number for a currency without a rate, and that is the refusal: a figure the
amount is part of becomes unanswerable where the amounts are added. Each place below lost it on the
way out. Insights dropped the category whole, read a withheld month as a shortfall and a month
without a row as one that kept something; the recurring-costs insight added up the charges it could
convert and stated that as all of them; the weekly digest headlined "Your week: net −€nan"; and an
envelope's expected month-end left the bill out. Each test seeds one such amount and reads what the
reader is handed.

"XYZ" is a currency no test database holds a rate for. Where the day matters the clock stands at
noon on 15 September 2026.
"""
from __future__ import annotations

import itertools
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, from_float
from app.core.timezone import today_local
from app.models.account import Account
from app.models.notification_channel import NotificationChannel
from app.models.transaction import Transaction
from app.services import (
    budget_planned,
    copilot_digest,
    exact_figures,
    insights,
    notification_channels,
)
from app.services.recurring_expenses import RecurringExpenseGroup

NOW = "2026-09-15 12:00:00"
_ids = itertools.count()


def _row(month: str, amount: float, category_id: str, *, currency: str = "EUR") -> Transaction:
    """One booking on the 1st of ``month``, so every month is observed from its start (#1568)."""
    return Transaction(
        id=f"txn_1581_{next(_ids)}", account_id="acc_1581",
        booking_date=date(int(month[:4]), int(month[5:7]), 1), amount=amount, currency=currency,
        category_id=category_id,
    )


def _every_month(category_id: str, amount: float, months: int) -> list[Transaction]:
    """``amount`` out on the 1st of each of the ``months`` months up to September 2026."""
    return [_row(insights.month_shift("2026-09", -k), -amount, category_id) for k in range(months)]


async def _insights_month(
    client: AsyncClient, db: AsyncSession, *rows: Transaction
) -> dict[str, Any]:
    """The running month of the Insights page over ``rows`` on one synced EUR account."""
    db.add(Account(id="acc_1581", iban="NL00TEST0000001581", name="Current", balance=1500.0,
                   currency="EUR", is_active=True, is_manual=False))
    await db.flush()
    db.add_all(rows)
    await db.commit()
    resp = await client.get("/api/v1/insights/month")
    assert resp.status_code == 200, resp.text
    return resp.json()


def _recurring(label: str, monthly: float | None, *, today: date, category_id: str | None = None,
               due: date | None = None) -> RecurringExpenseGroup:
    """A monthly charge first seen 90 days before ``today``. ``monthly`` None is one no rate
    converts, as the detector reports it: its dates and count kept, its figures None."""
    from tests.recurring_stub import figures

    return RecurringExpenseGroup(
        key_kind="name", key_value=label.lower(), label=label, counterparty_iban=None,
        category_id=category_id, category_name=None, cadence="monthly", occurrences=3,
        first_date=today - timedelta(days=90), last_date=today - timedelta(days=20),
        next_expected_date=due or today + timedelta(days=10), is_active=True, amount_trend=None,
        confidence=0.9, is_subscription=True, is_fixed_cost=False,
        unconvertible_currency="XYZ" if monthly is None else None, figures=figures(monthly),
    )


@time_machine.travel(NOW, tick=False)
async def test_insights_keep_a_category_with_one_unconvertible_amount_and_mark_it(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Dining holds one payment in March that no rate converts, and Education's only payments, in
    September of both years, are two more. Both dropped out of the page whole: the row, the grid,
    the findings and the shares, which still added up to 100 %."""
    data = await _insights_month(
        client,
        db_session,
        *_every_month("cat_groceries", 100.0, 13),
        *_every_month("cat_dining", 200.0, 13),
        _row("2026-03", -40.0, "cat_dining", currency="XYZ"),
        _row("2025-09", -60.0, "cat_education", currency="XYZ"),
        _row("2026-09", -60.0, "cat_education", currency="XYZ"),
    )
    by_id = {category["id"]: category for category in data["categories"]}
    groceries, dining, education = by_id["cat_groceries"], by_id["cat_dining"], by_id["cat_education"]

    assert (groceries["unmeasured"], dining["unmeasured"], education["unmeasured"]) == (False, True, True)
    # March is not measured, never 0, and the months around it keep their figures.
    march = data["months"].index("2026-03")
    assert dining["values"][march] is None
    assert [v for i, v in enumerate(dining["values"]) if i != march] == [pytest.approx(200.0)] * 12
    assert dining["value"] == pytest.approx(200.0)
    assert dining["delta_pct"]["prev"] == pytest.approx(0.0)
    # The twelve months behind September hold March: no normal, no band and no comparison with
    # them, rather than figures worked out without it.
    assert (dining["normal"], dining["band"], dining["delta_pct"]["norm"]) == (None, None, None)
    # A month nothing measured has no size: the row of six ranks it after the measured ones.
    assert education["value"] is None
    assert data["default_row"] == ["cat_dining", "cat_groceries", "cat_education"]
    # A share of a whole nobody measured is no share. The year before is still there: it holds
    # spending, one amount of which no rate converts.
    assert data["slope"] is None
    assert data["has_previous_year"] is True


@time_machine.travel(NOW, tick=False)
async def test_insights_count_a_withheld_month_apart_and_an_empty_one_as_not_kept(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """May keeps 700; June holds a payment no rate converts; July has not a single row; August
    comes 300 short; September keeps 300 so far. June counted as a month that fell short, and July
    as one that kept something."""
    data = await _insights_month(
        client,
        db_session,
        _row("2026-05", 1000.0, "cat_salary"), _row("2026-05", -300.0, "cat_groceries"),
        _row("2026-06", 1000.0, "cat_salary"), _row("2026-06", -50.0, "cat_groceries", currency="XYZ"),
        _row("2026-08", 500.0, "cat_salary"), _row("2026-08", -800.0, "cat_groceries"),
        _row("2026-09", 400.0, "cat_salary"), _row("2026-09", -100.0, "cat_groceries"),
    )
    june = next(point for point in data["cashflow"] if point["month"] == "2026-06")
    assert june["income"] == pytest.approx(1000.0)
    assert (june["spent"], june["over"]) == (None, None), "withheld, never a 0"
    assert data["cashflow_summary"] == {
        "kept_months": 2,
        "short_months": 1,
        "withheld_months": 1,
        "widest_month": "2026-05",
    }


def test_no_band_is_read_around_a_month_that_was_not_measured() -> None:
    """Sorting leaves not-a-number wherever it lands, so the middle half read around it was two
    other months, stated with confidence. The normal is unanswerable by itself."""
    series: dict[str, Money | None] = {
        insights.month_shift("2026-09", -k): from_float(100.0 + 10 * k, "EUR") for k in range(1, 13)
    }
    # A month a missing rate withheld is None since #1849, where it was not-a-number.
    series["2026-03"] = None
    assert insights.band_of(series, "2026-09") is None
    assert insights.normal_of(series, "2026-09") is None


async def test_new_recurring_costs_with_one_no_rate_converts_have_no_total(
    db_session: AsyncSession,
) -> None:
    """Two new charges of 12 and 30 a month are news. A third no rate converts may be one of them
    too, so what the new charges add up to is unknown, and an insight is a claim about a figure: it
    was the other two's total, stated as all of them."""
    today = date(2026, 9, 15)
    seen_since = date(2026, 1, 1)  # a ledger seen whole since January (#1713)
    known = [_recurring("Streaming", 12.0, today=today), _recurring("Gym", 30.0, today=today)]
    conversion = await exact_figures.conversion(db_session)
    (climbing,) = await insights._subscription_creep(
        today=today, recurring=known, first_whole=seen_since, conversion=conversion
    )
    assert climbing.evidence["monthly_total"] == pytest.approx(42.0)

    unknown = _recurring("Cloud", None, today=today)
    assert await insights._subscription_creep(
        today=today, recurring=[*known, unknown], first_whole=seen_since, conversion=conversion
    ) == []


async def test_a_bill_no_rate_converts_is_still_coming_and_the_month_end_is_unknown(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Energy 210 on the 10th, and a streaming bill no rate converts on the 20th. The second was
    skipped, and the envelope's month-end read 300 - 210 = 90: higher than the truth by exactly
    that bill."""
    today = date(2026, 6, 5)
    bills = [
        _recurring("Energy", 210.0, today=today, category_id="cat_fixed_costs", due=date(2026, 6, 10)),
        _recurring("Streaming", None, today=today, category_id="cat_fixed_costs", due=date(2026, 6, 20)),
    ]

    async def detected(*_args: object, **_kwargs: object) -> list[RecurringExpenseGroup]:
        return bills

    monkeypatch.setattr(budget_planned, "detect_recurring_expenses", detected)
    planned = await budget_planned.planned_for_month(
        db_session, month_key="2026-06", category_ids=["cat_fixed_costs"], today=today
    )

    charges = planned["cat_fixed_costs"]
    assert charges.count == 2
    energy, streaming = charges.charges_in_base
    assert energy == (date(2026, 6, 10), "Energy", Money(Decimal("210.00"), "EUR"))
    assert streaming == (date(2026, 6, 20), "Streaming", None)
    assert charges.total_in_base == Money(Decimal("210.00"), "EUR"), "the charges that have a price"
    assert budget_planned.expected_end_of_month_in_base(Money(Decimal(300), "EUR"), charges) is None


async def _a_week_with_one_foreign_payment(db: AsyncSession) -> None:
    db.add(Account(id="acc_1581_week", iban="NL00TEST0000015810", name="Main", balance=0.0,
                   currency="EUR", is_active=True, is_manual=False))
    await db.flush()
    today = today_local()
    db.add_all([
        Transaction(id="txn_1581_eur", account_id="acc_1581_week", booking_date=today,
                    value_date=today, amount=-30.0, currency="EUR", category_id="cat_groceries",
                    counterparty_name="Shop", is_internal_transfer=False),
        Transaction(id="txn_1581_xyz", account_id="acc_1581_week", booking_date=today,
                    value_date=today, amount=-40.0, currency="XYZ", category_id="cat_dining",
                    counterparty_name="Cafe", is_internal_transfer=False),
    ])
    await db.flush()


@time_machine.travel(NOW, tick=False)
async def test_a_week_nobody_could_measure_says_so_in_its_headline(db_session: AsyncSession) -> None:
    await _a_week_with_one_foreign_payment(db_session)

    digest = await copilot_digest.build_digest(db_session, period="week")

    assert digest.facts["net"] is None
    assert digest.headline == "Your week: net not measured"


@time_machine.travel(NOW, tick=False)
async def test_and_so_does_the_push_title(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _a_week_with_one_foreign_payment(db_session)
    sent: dict[str, str] = {}

    async def dispatched(
        _db: AsyncSession, *, trigger: str, title: str, body: str, url: str | None = None
    ) -> int:
        sent["title"] = title
        return 1

    monkeypatch.setattr(notification_channels, "dispatch_apprise_notification", dispatched)
    db_session.add(NotificationChannel(name="Phone", target_encrypted="x", triggers="copilot_digest"))
    await db_session.flush()

    assert await copilot_digest.dispatch_digest(db_session, period="week") == 1
    assert sent["title"] == "Your week: net not measured"
