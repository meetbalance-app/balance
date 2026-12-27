"""Phase-3 auditable-numbers (Part 2, item 3): the financial-health score, moved server-side.

Verbatim mirror of ``use-financial-health.ts`` (owner-blessed C1/C2/C3: keep current, make
auditable). The composite trace records the four component scores, which are available, and the
net-worth branch taken; the **total** is the rescaled sum of the available component scores — the
weak self-check pinned here (band lookups stay human review).
"""
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.core.timezone import today_local
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.category import Category
from app.models.transaction import Transaction
from app.services import budget_envelopes, financial_health


def _eur(text: str) -> Money:
    """A money input as the endpoint hands it over since #1849: `Money` in the base."""
    return Money(Decimal(text), "EUR")


def test_compute_mirrors_the_client_scoring():
    result = financial_health.compute_financial_health(
        goals=[(True, 0.8), (None, 0.6), (False, 0.3)],  # on-track: 1 of the 2 measured (#2012)
        budget_usages=[50.0, 120.0, 80.0],  # within budget: 50, 80 = 2 of 3
        monthly_recurring=_eur("300.00"),
        recurring_count=4,
        observed_month_income=_eur("1000.00"),  # ratio 0.30 → 25
        net_worth_delta_pct=None,
        net_worth=_eur("1100.00"),
        nw_balances=[_eur("1000.00"), _eur("1100.00")],  # trend +0.10 → 25
        net_worth_delta_spans_time=True, trend_spans_a_month=True,
    )
    scores = {c.key: c.score for c in result.components}
    assert scores["goals"] == pytest.approx(1 / 2 * 25)
    assert scores["budget"] == pytest.approx(2 / 3 * 25)
    assert scores["networth"] == pytest.approx(25.0)
    assert scores["fixed_costs"] == pytest.approx(25.0)
    # All four available → total is the rounded plain sum.
    assert result.total == round(1 / 2 * 25 + 2 / 3 * 25 + 25 + 25)  # 79
    assert result.grade == "B"
    # The net-worth branch is recorded.
    nw = next(c for c in result.components if c.key == "networth")
    assert nw.detail["branch"] == "trend_4m"


def test_rescaling_when_a_component_is_unavailable():
    """Three of four measured → the total rescales over those three.

    REWRITTEN 30 AUGUST 2026, AND WHAT IT USED TO ASSERT IS THE DEFECT. The old body passed
    `goals=[], budget_usages=[], monthly_recurring=0.0` and pinned `result.total == 100` — a
    PERFECT SCORE built from two components, one of which was full only because no recurring
    charge had been detected yet. It was a faithful transcription of the client hook, so it went
    green for six weeks over the exact arithmetic that graded a three-day-old install an A.

    The rescaling itself was never wrong and is still pinned here; what changed is that a
    component with nothing to measure now leaves the score, and a score needs
    MIN_AVAILABLE_COMPONENTS of them. The unavailable one is `goals`, which is genuinely empty.
    """
    result = financial_health.compute_financial_health(
        goals=[], budget_usages=[40.0, 60.0], monthly_recurring=_eur("250.00"), recurring_count=2,
        observed_month_income=_eur("1000.00"), net_worth_delta_pct=10.0, net_worth=_eur("5000.00"),
        nw_balances=[],
        net_worth_delta_spans_time=True, trend_spans_a_month=True,
    )
    available = [c for c in result.components if c.available]
    assert {c.key for c in available} == {"budget", "networth", "fixed_costs"}
    # budget 2-of-2 → 25, networth delta_pct 10 → 25, fixed_costs ratio 0.25 → 25; over 3 × 25.
    assert result.total == round((25 + 25 + 25) / (3 * 25) * 100)  # 100
    # Weak self-check: total is exactly the rescaling of the component scores.
    assert result.total == financial_health.rescaled_total(result.components)


def test_build_health_traced_is_composite_and_self_consistent():
    result = financial_health.compute_financial_health(
        goals=[(True, 1.0)], budget_usages=[40.0], monthly_recurring=_eur("500.00"), recurring_count=3,
        observed_month_income=_eur("1000.00"), net_worth_delta_pct=3.0, net_worth=_eur("2000.00"),
        nw_balances=[],
        net_worth_delta_spans_time=True, trend_spans_a_month=True,
    )
    trace = financial_health.build_health_traced(result, datetime(2026, 7, 21, 9, 0, 0))
    assert trace.figure_id == "insights.financial_health_score"
    assert trace.operation == "composite"
    # Independent oracle, not the rescaling code under test: goals 1/1 → 25, budget 1/1 → 25,
    # net worth delta_pct 3% → 20 (delta_pct_month branch), fixed-cost ratio 0.5 → 14; all four
    # available → total = 25 + 25 + 20 + 14 = 84, grade B (70 ≤ 84 < 85).
    assert result.total == 84
    assert result.grade == "B"
    assert trace.result == 84.0
    assert trace.recomputes()  # composite: display-only, vacuously true
    assert {i.name for i in trace.inputs} == {"goals", "budget", "networth", "fixed_costs"}
    # Secondary self-check: the emitted total equals the rescaling of the trace's component scores.
    assert result.total == financial_health.rescaled_total(result.components)


def test_one_available_component_publishes_no_score_at_all():
    """One measured part cannot carry a grade — REWRITTEN, and the old assertion was the bug.

    It pinned `total == 60, grade == "C"`: a middling verdict on someone's finances, extrapolated
    from the single fact that their net worth is a positive number. Rescaling hands the three
    missing components' 75 points to the one survivor, so a 15-of-25 sign check became a C.
    """
    result = financial_health.compute_financial_health(
        goals=[], budget_usages=[], monthly_recurring=_eur("0.00"), recurring_count=0,
        observed_month_income=_eur("0.00"), net_worth_delta_pct=None, net_worth=_eur("2000.00"),
        nw_balances=[],
        net_worth_delta_spans_time=False, trend_spans_a_month=True,
    )
    available = [c for c in result.components if c.available]
    assert {c.key for c in available} == {"networth"}
    assert available[0].detail["branch"] == "sign"
    assert result.total is None, "one of four components is not a financial-health score"
    assert result.grade is None, "no total, no letter"


def test_three_available_components_rescale_over_seventy_five():
    # Income 0 → fixed_costs unavailable; the other three carry hand-derived scores.
    result = financial_health.compute_financial_health(
        goals=[(True, 1.0), (False, 0.2)],  # on-track 1 of 2 → 12.5
        budget_usages=[50.0, 150.0],  # within 1 of 2 → 12.5
        monthly_recurring=_eur("0.00"),
        recurring_count=0,
        observed_month_income=_eur("0.00"),
        net_worth_delta_pct=None,
        net_worth=_eur("1100.00"),
        nw_balances=[_eur("1000.00"), _eur("1100.00")],  # trend +0.10 ≥ 0.05 → 25
        net_worth_delta_spans_time=True, trend_spans_a_month=True,
    )
    available = [c for c in result.components if c.available]
    assert {c.key for c in available} == {"goals", "budget", "networth"}
    # Hand-derived: round((12.5 + 12.5 + 25) / (3 * 25) * 100) = round(66.66…) = 67, grade C.
    assert result.total == 67
    assert result.grade == "C"


@pytest.mark.asyncio
async def test_financial_health_endpoint_emits_registered_trace(
    client: AsyncClient, db_session: AsyncSession
):
    account = Account(
        id="acc_health", iban="NL00HEALTH00001", name="Health", balance=5000.0,
        currency="EUR", is_active=True, is_manual=False, is_own_account=True,
    )
    db_session.add(account)
    await db_session.flush()
    db_session.add(
        Transaction(id="health_exp", account_id=account.id, booking_date=date.today().replace(day=1),
                    amount=-120.0, currency="EUR", category_id="cat_groceries", is_internal_transfer=False),
    )
    await db_session.commit()

    body = (await client.get("/api/v1/dashboard/financial-health")).json()
    # THIS FIXTURE IS THE FRESH INSTALL, which is why the assertions inverted on 30 August 2026.
    # One account and one grocery charge: no goals, no detected recurring charges, and no second
    # net-worth snapshot to date a change against — two of four parts measurable. It used to
    # assert `0 <= total <= 100` and a letter in A–F, and it passed, because the two missing parts
    # handed their 50 points to the two that were full for want of anything to fall short of.
    assert body["total"] is None, "two of four components cannot produce a health score"
    assert body["grade"] is None
    assert len(body["components"]) == 4
    assert sum(1 for c in body["components"] if c["available"]) < 3
    trace = body["financial_health_trace"]
    assert trace is not None and trace["figure_id"] == "insights.financial_health_score"
    assert trace["operation"] == "composite"
    # The trace says withheld rather than carrying a number the response does not publish.
    assert trace["result"] is None
    assert "withheld" in trace["formula"]


@pytest.mark.asyncio
async def test_financial_health_endpoint_publishes_a_score_once_three_parts_measure(
    client: AsyncClient, db_session: AsyncSession
):
    """The other half of the rule: enough measured parts and the score comes back as before.

    Without this, the withholding test above could be satisfied by an endpoint that never answers.
    Three savings goals make `goals` available alongside `budget` and the net-worth sign branch.
    """
    account = Account(
        id="acc_health_ok", iban="NL00HEALTH00002", name="Health OK", balance=9000.0,
        currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        savings_goal=5000.0, manual_account_kind="savings",
    )
    db_session.add(account)
    await db_session.flush()
    db_session.add(
        Transaction(id="health_ok_exp", account_id=account.id,
                    booking_date=today_local().replace(day=1),
                    amount=-90.0, currency="EUR", category_id="cat_groceries",
                    is_internal_transfer=False),
    )
    await db_session.commit()

    body = (await client.get("/api/v1/dashboard/financial-health")).json()
    available = sum(1 for c in body["components"] if c["available"])
    assert available >= 3, f"fixture did not make three components measurable ({available})"
    assert 0 <= body["total"] <= 100
    assert body["grade"] in {"A", "B", "C", "D", "F"}
    assert body["financial_health_trace"]["result"] == pytest.approx(float(body["total"]))


# June is the month we are in: a recorded past month without its envelope rows assigns 0 (#2260).
@time_machine.travel("2026-06-15 12:00:00", tick=False)
@pytest.mark.asyncio
async def test_an_envelope_that_spent_nothing_counts_in_the_budget_part(
    client: AsyncClient, db_session: AsyncSession
):
    """#1578: the budget part counts every envelope with a ceiling, not only the ones that spent.

    Two envelopes of 100 in June 2026: one spent 150 on a linked account, the other nothing. The
    breakdown has a row for the first only, so the part scored 0 of 1, as if every budget the
    reader set had gone over. It is 1 of 2.
    """
    # The test database ships budgeted categories; the part would count theirs too.
    for category in (await db_session.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    db_session.add_all(
        [
            Category(id="cat_health_over", name="Health over", monthly_budget=100.0),
            Category(id="cat_health_quiet", name="Health quiet", monthly_budget=100.0),
            Account(
                id="acc_health_env", iban="NL00HEALTH00003", name="Health envelopes",
                balance=1000.0, currency="EUR", is_active=True, is_manual=False,
                is_own_account=True,
            ),
        ]
    )
    await db_session.flush()
    db_session.add(
        Transaction(id="health_env_over", account_id="acc_health_env",
                    booking_date=date(2026, 6, 10), amount=-150.0, currency="EUR",
                    category_id="cat_health_over", is_internal_transfer=False),
    )
    await db_session.commit()

    body = (
        await client.get(
            "/api/v1/dashboard/financial-health",
            params={"from_date": "2026-06-01", "to_date": "2026-06-30"},
        )
    ).json()
    budget = next(c for c in body["components"] if c["key"] == "budget")
    assert budget["available"] is True
    assert budget["measured"] == pytest.approx(0.5), "the envelope that spent nothing is within"
    assert budget["score"] == pytest.approx(12.5)


@time_machine.travel("2026-07-15 12:00:00", tick=False)
@pytest.mark.asyncio
async def test_an_archived_envelope_and_one_put_aside_are_not_in_the_budget_part(
    client: AsyncClient, db_session: AsyncSession
):
    """#1716: the budget part reads the board's envelopes, and the board leaves out an archived
    envelope and one put aside.

    Last month, three envelopes on one linked account: a live one of 100 that spent 50, an archived
    one of 100 that spent 150, and one of 200 put aside that spent 50. The breakdown gives every
    row a ceiling from its budget, so the part counted the archived one at 150 % and the one put
    aside at 25 %: 2 of 3 within. It is 1 of 1.
    """
    for category in (await db_session.execute(select(Category))).scalars().all():
        category.monthly_budget = 0.0
    # Last month's plan is not recorded yet (the recording runs once a month has ended), so the plan
    # stands in it for every envelope, the archived one and the one put aside too: a recorded past
    # month without its rows assigns 0 (#2260), and the breakdown would give neither a ceiling.
    db_session.add(AppSetting(key=budget_envelopes.PLANS_RECORDED_KEY, value="2026-05"))
    last_month_end = today_local().replace(day=1) - timedelta(days=1)
    first = last_month_end.replace(day=1)
    db_session.add_all(
        [
            Category(id="cat_health_live", name="Health live", monthly_budget=100.0),
            Category(id="cat_health_archived", name="Health archived", monthly_budget=100.0,
                     is_archived=True),
            Category(id="cat_health_aside", name="Health aside", monthly_budget=200.0,
                     is_hidden_from_budgets=True),
            Account(
                id="acc_health_board", iban="NL00HEALTH00004", name="Health board",
                balance=1000.0, currency="EUR", is_active=True, is_manual=False,
                is_own_account=True,
            ),
        ]
    )
    await db_session.flush()
    db_session.add_all(
        [
            Transaction(id=f"health_board_{category_id}", account_id="acc_health_board",
                        booking_date=first.replace(day=10), amount=-spent, currency="EUR",
                        category_id=category_id, is_internal_transfer=False)
            for category_id, spent in (
                ("cat_health_live", 50.0), ("cat_health_archived", 150.0), ("cat_health_aside", 50.0)
            )
        ]
    )
    await db_session.commit()

    body = (
        await client.get(
            "/api/v1/dashboard/financial-health",
            params={"from_date": first.isoformat(), "to_date": last_month_end.isoformat()},
        )
    ).json()
    budget = next(c for c in body["components"] if c["key"] == "budget")
    assert budget["available"] is True
    assert budget["measured"] == pytest.approx(1.0), "only the live envelope, and it is within"
    assert budget["score"] == pytest.approx(25.0), "the bar under the part"
    traced = next(i for i in body["financial_health_trace"]["inputs"] if i["name"] == "budget")
    assert (traced["detail"]["within"], traced["detail"]["total"]) == (1, 1)
