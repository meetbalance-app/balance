"""Insights' floors are the same money on every base (#1917).

The feed's floors (`insights.py`) and the page's "about the same" (`insights_page.SAME_BELOW`, the
designer's 15) were counted in whole units of the base, so on a yen base fifteen yen (about nine
euro cents) was a difference worth naming and a charge of ¥100 a month was news. They now go
through the copilot's one rule, `assistant.base_threshold`: as written on a euro or a dollar base,
a hundred times it on a yen base. Each floor is held just under its bound and on it, on EUR, USD
and JPY; an amount below is written in euro-sized units and scaled the same way.
"""
from __future__ import annotations

import itertools
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
import pytest_asyncio
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.schemas.insight_feed import Insight
from app.services import insights
from app.services.recurring_expenses import RecurringExpenseGroup
from tests.conftest import USD_QUOTE
from tests.recurring_stub import figures

pytestmark = pytest.mark.asyncio

NOW = "2026-09-15 12:00:00"
TODAY = date(2026, 9, 15)
#: One euro-sized unit on each base, as `assistant.base_threshold` reads it from the base's quote:
#: a dollar at 1.25 to the euro is one, a yen at 160 to the euro is a hundred.
_SCALE = {"EUR": 1, "USD": 1, "JPY": 100}
_QUOTE = {"USD": USD_QUOTE, "JPY": Decimal(160)}
_ids = itertools.count()


@pytest_asyncio.fixture(params=["EUR", "USD", "JPY"])
async def base(request: pytest.FixtureRequest, db_session: AsyncSession) -> str:
    """The installation's base, its own quote seeded where it is not the euro."""
    code: str = request.param
    if code != "EUR":
        quote = _QUOTE[code]
        db_session.add_all([
            AppSetting(key="BASE_CURRENCY", value=code),
            ExchangeRate(currency=code, rate=1.0 / float(quote), quote=str(quote), source="ecb"),
        ])
        await db_session.commit()
    return code


def _units(base: str, amount: str) -> float:
    """``amount`` euro-sized units as an amount of ``base``."""
    return float(Decimal(amount) * _SCALE[base])


async def _ledger(db: AsyncSession, base: str, rows: list[tuple[date, str, str | None, str]]) -> None:
    """An account in the base and its bookings: (day, euro-sized units, category, counterparty)."""
    db.add(Account(id="acc_floor", iban="NL00TEST0000000001", name="Current", balance=1500.0,
                   currency=base, is_active=True, is_manual=False, is_own_account=True))
    await db.flush()
    db.add_all(
        Transaction(id=f"txn_floor_{next(_ids)}", account_id="acc_floor", booking_date=day,
                    amount=_units(base, amount), currency=base, category_id=category_id,
                    counterparty_name=name)
        for day, amount, category_id, name in rows
    )
    await db.commit()


async def _feed(
    db: AsyncSession, monkeypatch: pytest.MonkeyPatch, groups: list[RecurringExpenseGroup]
) -> list[Insight]:
    """The feed on ``TODAY`` with ``groups`` as the recurring set the detector hands it."""

    async def detect(_db: AsyncSession, **_kwargs: Any) -> list[RecurringExpenseGroup]:
        return groups

    monkeypatch.setattr(insights, "detect_recurring_expenses", detect)
    return await insights.detect_insights(db, reference=TODAY)


def _of(found: list[Insight], kind: str) -> list[str]:
    return [i.severity for i in found if i.kind == kind]


def _charge(
    base: str, monthly: str, *, year_ago: str | None = None, active: bool = True, label: str = "Charge"
) -> RecurringExpenseGroup:
    """A monthly charge of ``monthly`` euro-sized units: first seen sixty days ago, or a bill of
    four hundred days when it has a figure a year back or has stopped (twenty days ago or ninety)."""
    old = year_ago is not None or not active
    return RecurringExpenseGroup(
        key_kind="name", key_value=label.lower(), label=label, counterparty_iban=None,
        category_id=None, category_name=None, cadence="monthly", occurrences=4,
        first_date=TODAY - timedelta(days=400 if old else 60),
        last_date=TODAY - timedelta(days=20 if active else 90),
        next_expected_date=TODAY + timedelta(days=10), is_active=active, amount_trend=None,
        confidence=0.9, is_subscription=True, is_fixed_cost=False,
        figures=figures(
            _units(base, monthly),
            year_ago=None if year_ago is None else _units(base, year_ago),
            base=base,
        ),
    )


async def _seen_since_january(db: AsyncSession, base: str) -> None:
    """A ledger seen whole since January, so a charge first seen in July is new (#1781)."""
    await _ledger(db, base, [(date(2026, 1, 1), "-1", None, "Opening")])


@pytest.mark.parametrize(("difference", "same"), [("14.99", True), ("15", False)])
@time_machine.travel(NOW, tick=False)
async def test_the_page_reads_about_the_same_under_fifteen_euro_sized_units(
    client: AsyncClient, db_session: AsyncSession, base: str, difference: str, same: bool
) -> None:
    """September against August: spending up by ``difference``, income the same. Under fifteen
    reads "about the same" on every base, ¥1,499 on a yen base where ¥15 did."""
    september = str(Decimal(1000) + Decimal(difference))
    await _ledger(db_session, base, [
        (date(2026, 8, 10), "-1000", "cat_groceries", "Shop"),
        (date(2026, 9, 10), f"-{september}", "cat_groceries", "Shop"),
        (date(2026, 8, 1), "5000", "cat_salary", "Employer"),
        (date(2026, 9, 1), "5000", "cat_salary", "Employer"),
    ])
    resp = await client.get("/api/v1/insights/month")
    assert resp.status_code == 200, resp.text
    prev = resp.json()["compare"]["prev"]
    assert (prev["same_spent"], prev["same_over"], prev["same_income"]) == (same, same, True)


@pytest.mark.parametrize(("monthly", "severities"), [("7.99", []), ("8", ["notice"])])
async def test_a_new_charge_is_news_from_eight_euro_sized_units(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, base: str, monthly: str,
    severities: list[str],
) -> None:
    """The issue's own case: ¥799 a month was news on a yen base."""
    await _seen_since_january(db_session, base)
    found = await _feed(db_session, monkeypatch, [_charge(base, monthly)])
    assert _of(found, "new_recurring") == severities


@pytest.mark.parametrize(("monthly", "severities"), [("4.99", []), ("5", ["info"])])
async def test_a_stopped_charge_is_named_from_five_euro_sized_units(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, base: str, monthly: str,
    severities: list[str],
) -> None:
    found = await _feed(db_session, monkeypatch, [_charge(base, monthly, active=False)])
    assert _of(found, "dormant_recurring") == severities


@pytest.mark.parametrize(
    ("now", "year_ago", "severities"),
    [
        # A rise of 0.99 a month is 11.88 a year, under the yearly floor of 12; 1.00 is on it.
        ("10.99", "10", []),
        ("11", "10", ["warning"]),
        # A bill of 4.99 a month is under the floor of 5 whatever it rose by; 5 is on it.
        ("4.99", "2.49", []),
        ("5", "2.5", ["warning"]),
    ],
)
async def test_a_price_rise_counts_from_twelve_a_year_on_a_bill_of_five(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, base: str, now: str, year_ago: str,
    severities: list[str],
) -> None:
    found = await _feed(db_session, monkeypatch, [_charge(base, now, year_ago=year_ago)])
    assert _of(found, "price_creep") == severities


@pytest.mark.parametrize(
    ("charges", "severities"),
    [
        # Together under 15 a month is no climb; 15 is.
        (("7.49", "7.5"), []),
        (("7.5", "7.5"), ["notice"]),
        # From 50 a month the climb is a warning.
        (("25", "24.99"), ["notice"]),
        (("25", "25"), ["warning"]),
        # A charge under 2 a month is not one of them, which leaves one: no climb.
        (("1.99", "15"), []),
        (("2", "15"), ["notice"]),
    ],
)
async def test_new_charges_climb_from_fifteen_a_month_and_warn_from_fifty(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, base: str, charges: tuple[str, str],
    severities: list[str],
) -> None:
    await _seen_since_january(db_session, base)
    found = await _feed(
        db_session, monkeypatch,
        [_charge(base, monthly, label=f"Charge {k}") for k, monthly in enumerate(charges)],
    )
    assert _of(found, "subscription_creep") == severities


@pytest.mark.parametrize(
    ("before", "lately", "severities"),
    [
        # Three months of 19.99 sum to under 60; of 20 to 60 (and the rise to 120, on both floors).
        ("19.99", "60", []),
        ("20", "60", ["warning"]),
        # A rise of 39.99 a month is 119.97 over the three, under 120; 40 is on it.
        ("100", "139.99", []),
        ("100", "140", ["notice"]),
    ],
)
async def test_a_category_rises_from_sixty_over_three_months_by_a_hundred_and_twenty(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, base: str, before: str, lately: str,
    severities: list[str],
) -> None:
    """March to May at ``before`` a month, June to August at ``lately``."""
    months = [date(2026, m, 1) for m in range(3, 9)]
    await _ledger(db_session, base, [
        (day, f"-{before if day.month < 6 else lately}", "cat_groceries", "Shop") for day in months
    ])
    found = await _feed(db_session, monkeypatch, [])
    assert _of(found, "category_trend") == severities


@pytest.mark.parametrize(("amount", "pairs"), [("24.99", 0), ("25", 1)])
async def test_a_double_charge_is_named_from_twenty_five_euro_sized_units(
    db_session: AsyncSession, base: str, amount: str, pairs: int
) -> None:
    await _ledger(db_session, base, [
        (TODAY - timedelta(days=10), f"-{amount}", None, "Webshop"),
        (TODAY - timedelta(days=8), f"-{amount}", None, "Webshop"),
    ])
    found = await insights.duplicate_charge_signals(db_session, reference=TODAY)
    assert len(found) == pairs


@pytest.mark.parametrize(("amount", "severities"), [("149.99", []), ("150", ["notice"])])
async def test_an_unusual_expense_is_named_from_a_hundred_and_fifty_euro_sized_units(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, base: str, amount: str,
    severities: list[str],
) -> None:
    """Twelve payments of 1 make the typical one 1, so the floor of 150 is the bound."""
    await _ledger(db_session, base, [
        *((TODAY - timedelta(days=100 - k), "-1", None, f"Kiosk {k}") for k in range(12)),
        (TODAY - timedelta(days=5), f"-{amount}", None, "Furniture"),
    ])
    found = await _feed(db_session, monkeypatch, [])
    assert _of(found, "large_unusual") == severities
