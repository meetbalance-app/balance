"""Seven more figures that counted time which had not passed (#911).

#904 bounded the two trend endpoints and the annual report, and moved the rule into
`core/month_bounds.elapsed_year_end`. A sweep of the whole tree then found the shape in twenty-two
places. These are the reader-visible ones that survived an adversarial refutation pass, each with
the consequence it had:

* THE SAVINGS PACE divides the window's credits by a FIXED 6.0 months. A deposit booked ahead lands
  in the numerator while the denominator stays six, so the card reads a rate nobody has saved — and
  `projected_completion` then extrapolates that same money forward a second time.
* THE BUDGET WINDOW took its end from the calendar, so a scheduled debit counted against this
  month's budget before the money left, and the overrun alert fired on it. #1020 (owner's decision
  of 12 September 2026) gave the alert the board's whole calendar month instead; since #1578
  (27 September 2026) the board and the alert both end the running month today, so a debit
  pre-booked later this month counts on neither until its day, and one dated past the month's end
  stays out as ever.
* THE SUBSCRIPTION ANOMALY takes the newest row as "the latest charge". A forward-dated row took
  that slot and pushed the real last charge down into the median it was being compared against.
* PRICE CREEP says "now charges EUR X" — a claim about money already taken. A forward-dated row
  displaced the oldest of the three payments the current price is a median over.
* THE OUTLIER DETECTOR built its median and MAD from every row in 120 days, then reported the last
  30. Bounding only the reported set would have left a charge that has not happened inside the
  baseline it was measured against, so the bound sits in the query.
* THE COPILOT'S PERIOD resolved "September", asked on the 7th, to 1-30 September: the panel printed
  an end date three weeks ahead, and `spending_per_day` divided by thirty days instead of seven.
  "in 2026" and "this year" — one question asked two ways — resolved to two different periods.
* THE TOP MOVER compares this month against last. Last month is finished; the current side was not
  bounded, so the ranking reordered and the sign flipped.

EACH TEST WAS PROBED RED against the code it replaces. The fixtures date one row ahead of
`today_local()` and are otherwise ordinary, because that is the whole mechanism: a bank can send a
forward value date (which `sync_service` promotes to the booking date when the provider sends
none), a standing order arrives pre-booked, and a statement import carries whatever the file says.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction

TODAY = today_local()
AHEAD = TODAY + timedelta(days=20)
#: A day that is inside this month AND has already passed, so a "this month" window holds it.
SETTLED = TODAY.replace(day=1)


def _account(db: AsyncSession, aid: str, iban: str, **kw: object) -> Account:
    acc = Account(
        id=aid, iban=iban, name="Main", balance=kw.pop("balance", 1000.0),
        currency="EUR", is_active=True, is_manual=False, **kw,
    )
    db.add(acc)
    return acc


def _txn(tid: str, aid: str, when: date, amount: float, **kw: object) -> Transaction:
    return Transaction(
        id=tid, account_id=aid, booking_date=when, value_date=when, amount=amount,
        currency="EUR", is_internal_transfer=kw.pop("is_internal_transfer", False), **kw,
    )


# ── 1. the savings pace ───────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_a_deposit_that_has_not_arrived_is_not_a_saving_pace(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    # One deposit on the 15th of each of the six whole months before this one, on an account added
    # before them: the pace averages whole months (#1741).
    months = [TODAY.replace(day=1)]
    for _ in range(7):
        months.append((months[-1] - timedelta(days=1)).replace(day=1))
    db_session.add(
        Account(
            id="acc_pace", iban="NL01TEST0000000901", name="Emergency fund", balance=4000.0,
            currency="EUR", is_active=True, is_manual=False, savings_goal=10000.0,
            savings_target_date=TODAY + timedelta(days=365),
            created_at=datetime.combine(months[7], time(9, 0)),
        )
    )
    db_session.add_all(
        [
            _txn(f"pace_{m}", "acc_pace", months[m].replace(day=15), 200.0,
                 description="Monthly transfer")
            for m in range(1, 7)
        ]
        + [_txn("pace_ahead", "acc_pace", AHEAD, 200.0, description="Standing order")]
    )
    await db_session.flush()

    goals = (await client.get("/api/v1/dashboard/savings-goals")).json()
    goal = next(row for row in goals if row["account_id"] == "acc_pace")

    # Six real deposits of 200 over six months. The seventh has not happened; counting it would
    # make the pace 233.33 — the numerator grows, the divisor stays 6.0.
    assert goal["recent_monthly_rate"] == pytest.approx(200.0), (
        f"the pace counted a deposit dated {AHEAD}: {goal['recent_monthly_rate']}"
    )


# ── 2. the budget window ──────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_a_budget_is_not_overrun_by_a_debit_that_has_not_left(
    db_session: AsyncSession
) -> None:
    from app.core.month_bounds import month_bounds_exclusive
    from app.services.alerts import budget_overrun_alerts

    # THE WINDOW ENDS TODAY since #1578, on the board and in the alert alike
    # (`test_board_alert_and_card_agree.py` pins that); from #1020 until then it was the whole
    # calendar month. A debit dated past the month's end stayed out under both, so this one sits on
    # the first day of next month. `AHEAD` (today + 20) only reached next month from about the 11th
    # on, so this test was green late in a month and red from the 1st to the 11th.
    next_month = month_bounds_exclusive(TODAY)[1]

    _account(db_session, "acc_bud", "NL01TEST0000000902")
    db_session.add(Category(id="cat_911_bud", name="Groceries", monthly_budget=100.0))
    await db_session.flush()
    db_session.add_all(
        [
            _txn("bud_settled", "acc_bud", SETTLED, -30.0, category_id="cat_911_bud",
                 counterparty_name="Albert Heijn", description="Boodschappen"),
            _txn("bud_ahead", "acc_bud", next_month, -200.0, category_id="cat_911_bud",
                 counterparty_name="Albert Heijn", description="Ingepland"),
        ]
    )
    await db_session.flush()

    alerts = await budget_overrun_alerts(db_session, TODAY)
    # BY `category_id`, THE FIELD THE ALERT CARRIES. `Alert` has no `meta` and no `title`, so the
    # old filter raised AttributeError on the first alert returned and this assertion never spoke.
    mine = [a for a in alerts if a.category_id == "cat_911_bud"]
    assert mine == [], (
        "EUR 30 of a EUR 100 budget is not an overrun; the EUR 200 dated "
        f"{next_month} belongs to next month: {[(a.amount, a.limit, a.pct) for a in mine]}"
    )


# ── 3. the subscription anomaly ───────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_a_charge_dated_ahead_is_not_the_latest_charge(db_session: AsyncSession) -> None:
    from app.services.alerts import _subscription_anomaly_alerts

    _account(db_session, "acc_sub", "NL01TEST0000000903")
    await db_session.flush()
    rows = [
        _txn(f"sub_{m}", "acc_sub", TODAY - timedelta(days=30 * (m + 1)), -10.0,
             counterparty_name="Streamer", description="Abonnement", is_subscription=True)
        for m in range(5)
    ]
    # Five times the normal amount, and it has not been debited.
    rows.append(
        _txn("sub_ahead", "acc_sub", AHEAD, -50.0, counterparty_name="Streamer",
             description="Abonnement", is_subscription=True)
    )
    db_session.add_all(rows)
    await db_session.flush()

    alerts = await _subscription_anomaly_alerts(db_session, TODAY)
    # THE FIELD MATTERS. This alert carries `label`, never `message`; the first version of this
    # test read `message`, found nothing whatever the code did, and so agreed with the defect.
    mine = [a for a in alerts if (a.label or "") == "Streamer"]
    assert mine == [], (
        "the newest row was a charge dated ahead, so it became 'the latest charge' and the real "
        f"one fell into the median it was compared against: {[(a.amount, a.limit, a.pct) for a in mine]}"
    )


# ── 4. price creep ────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_a_price_step_that_has_not_been_charged_is_not_a_price_step(
    db_session: AsyncSession
) -> None:
    from app.services.insights import detect_insights

    _account(db_session, "acc_creep", "NL01TEST0000000904")
    await db_session.flush()
    # THE CURRENT PRICE IS THE MEDIAN OF THE LAST THREE CHARGES, so a single odd row cannot move
    # it — which is why the first version of this fixture (one huge future charge) passed on the
    # bug too. The reproduction is the real one: a price step that has settled ONCE, and the same
    # new price booked ahead. Unbounded, two of the last three points carry it and the step is
    # announced a whole billing period before the second payment has been made.
    for i in range(14):
        when = TODAY - timedelta(days=30 * (15 - i))
        db_session.add(
            _txn(f"creep_{i}", "acc_creep", when, -30.0, counterparty_name="Vitens",
                 sepa_mandate_ref="MND-911-CREEP", description="Water")
        )
    db_session.add(
        _txn("creep_settled_step", "acc_creep", TODAY - timedelta(days=30), -36.0,
             counterparty_name="Vitens", sepa_mandate_ref="MND-911-CREEP", description="Water")
    )
    db_session.add(
        _txn("creep_ahead", "acc_creep", AHEAD, -36.0, counterparty_name="Vitens",
             sepa_mandate_ref="MND-911-CREEP", description="Water")
    )
    await db_session.flush()

    insights = await detect_insights(db_session, reference=TODAY, limit=12)
    creep = [i for i in insights if i.kind == "price_creep" and i.merchant == "Vitens"]
    assert creep == [], (
        '"now charges EUR X" is a claim about money already taken, and half the evidence for '
        f"this one is dated {AHEAD}: {[i.detail for i in creep]}"
    )


# ── 5. the outlier, baseline and report at once ───────────────────────────────────────────────
@pytest.mark.asyncio
async def test_an_outlier_dated_ahead_is_neither_reported_nor_part_of_the_baseline(
    db_session: AsyncSession
) -> None:
    from app.services.insights import detect_insights

    _account(db_session, "acc_out", "NL01TEST0000000905")
    await db_session.flush()
    # Twenty ordinary transactions, so the median and MAD exist at all (the analyzer needs 12).
    for i in range(20):
        db_session.add(
            _txn(f"out_{i}", "acc_out", TODAY - timedelta(days=i + 1), -20.0 - i,
                 counterparty_name=f"Shop {i}", description="Aankoop")
        )
    db_session.add(
        _txn("out_ahead", "acc_out", AHEAD, -4000.0, counterparty_name="Aanbetaling keuken",
             description="Ingepland")
    )
    await db_session.flush()

    insights = await detect_insights(db_session, reference=TODAY, limit=12)
    large = [i for i in insights if i.kind == "large_unusual"]
    assert [i for i in large if "keuken" in (i.detail or "").lower()] == [], (
        f"an expense dated {AHEAD} was reported as a recent unusual one: "
        f"{[i.detail for i in large]}"
    )


# ── 5b. the month we are in, up to today ──────────────────────────────────────────────────────
@pytest.mark.asyncio
@time_machine.travel("2026-06-05 12:00:00", tick=False)
async def test_this_month_s_cell_stops_at_today_not_at_the_calendar(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#904 stopped the LOOP at the right month; this stops the last month at the right DAY.

    `_last_elapsed_month` bounds which months are queried, but each one was then queried from its
    calendar first to its calendar last — so a booking dated later THIS month was summed into the
    current cell and into the year total. The existing coverage dates its row into a future MONTH
    and so never met this. The figure matters twice over: the card compares this year's total
    against last year's, and this is the current side of that comparison.

    The clock is pinned to the 5th, so a booking five days ahead is this month's whatever day the
    suite runs on; it skipped itself after the 20th (#2013).
    """
    today = today_local()

    _account(db_session, "acc_thismonth", "NL01TEST0000000907")
    db_session.add(Category(id="cat_911_month", name="Holiday", is_excluded_from_cashflow=False))
    await db_session.flush()
    db_session.add_all(
        [
            _txn("month_settled", "acc_thismonth", today.replace(day=1), -40.0,
                 category_id="cat_911_month", counterparty_name="Reisbureau",
                 description="Aanbetaling"),
            _txn("month_ahead", "acc_thismonth", today + timedelta(days=5), -5000.0,
                 category_id="cat_911_month", counterparty_name="Reisbureau",
                 description="Restbetaling"),
        ]
    )
    await db_session.flush()

    rows = (await client.get(
        "/api/v1/dashboard/multi-category-trend", params={"year": today.year}
    )).json()
    mine = next((r for r in rows if r["category_id"] == "cat_911_month"), None)
    assert mine is not None, "the settled expense vanished — this test then measures nothing"
    assert mine["months"][today.month - 1] == pytest.approx(40.0), (
        f"this month's cell counted a booking dated {today + timedelta(days=5)}: "
        f"{mine['months'][today.month - 1]}"
    )

    single = await client.get(
        "/api/v1/dashboard/category-trend",
        params={"year": today.year, "category_id": "cat_911_month"},
    )
    if single.status_code == 200:
        by_month = {r["month"]: r["total"] for r in single.json()}
        assert by_month.get(today.month, 0.0) == pytest.approx(40.0), (
            "/category-trend counts the rest of this month too"
        )


# ── 6. the period a question resolves to ──────────────────────────────────────────────────────
def test_a_question_about_now_resolves_to_time_that_has_passed() -> None:
    from app.services.assistant import resolve_period

    month_names = ["january", "february", "march", "april", "may", "june", "july",
                   "august", "september", "october", "november", "december"]
    this_month = month_names[TODAY.month - 1]

    _, to_month, _ = resolve_period(f"what did I spend on {this_month}", "en", TODAY)
    assert to_month == TODAY, (
        f"'{this_month}' asked during {this_month} must end today, not "
        f"{to_month} — spending_per_day divides by this span"
    )

    _, to_year, _ = resolve_period("what did I spend in 2026", "en", TODAY) if TODAY.year == 2026 \
        else resolve_period(f"what did I spend in {TODAY.year}", "en", TODAY)
    assert to_year == TODAY, f"the current year must end today, not {to_year}"

    # THE OTHER DIRECTION, which is the half that keeps the bound honest: a finished year keeps
    # every one of its days, and a finished month keeps its real last day.
    past = TODAY.year - 1
    _, to_past_year, _ = resolve_period(f"what did I spend in {past}", "en", TODAY)
    assert to_past_year == date(past, 12, 31), f"a finished year was clipped to {to_past_year}"

    _, to_this_month_word, _ = resolve_period("what did I spend this month", "en", TODAY)
    assert to_this_month_word == TODAY, (
        "'this month' and the month's own name must agree — they are one question asked two ways"
    )


# ── 7. the top mover ──────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
@time_machine.travel("2026-06-05 12:00:00", tick=False)
async def test_the_top_mover_compares_two_periods_that_both_happened(
    db_session: AsyncSession
) -> None:
    """Last month is finished. An unbounded current side asks "more than last month?" of a period
    that has not happened, and the answer reorders. Pinned to the 5th like 5b (#2013)."""
    from app.schemas.assistant import AssistantQuery
    from app.services.assistant import _execute_query

    today = today_local()

    _account(db_session, "acc_mov", "NL01TEST0000000906")
    db_session.add_all(
        [
            Category(id="cat_911_steady", name="Rent"),
            Category(id="cat_911_ahead", name="Holiday"),
        ]
    )
    await db_session.flush()

    prev_end = today.replace(day=1) - timedelta(days=1)
    db_session.add_all(
        [
            # A category that genuinely moved: 100 last month, 300 this month, both settled.
            _txn("mov_prev", "acc_mov", prev_end, -100.0, category_id="cat_911_steady",
                 counterparty_name="Verhuurder", description="Huur"),
            _txn("mov_cur", "acc_mov", today.replace(day=1), -300.0, category_id="cat_911_steady",
                 counterparty_name="Verhuurder", description="Huur"),
            # And one dated ahead, inside this month but not yet paid.
            _txn("mov_ahead", "acc_mov", today + timedelta(days=5), -9000.0,
                 category_id="cat_911_ahead", counterparty_name="Reisbureau",
                 description="Vakantie"),
        ]
    )
    await db_session.flush()

    answer = await _execute_query(
        db_session,
        AssistantQuery(intent="biggest_change", date_from=today.replace(day=1), date_to=today),
        source="local",
    )
    labels = [row.label for row in (answer.rows or [])]
    assert not any("Holiday" in (label or "") for label in labels), (
        f"a EUR 9.000 booking dated {today + timedelta(days=5)} took the top-mover slot: {labels}"
    )
