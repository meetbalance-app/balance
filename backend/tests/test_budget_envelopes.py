from __future__ import annotations

from datetime import date

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import event, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services.budget_envelopes import (
    PLANS_RECORDED_KEY,
    ensure_month_envelopes,
    record_month_plan,
)
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency, test_engine

# THE MONTH THESE TESTS READ IS THE ONE WE ARE IN, or the one just ended whose recording has not run
# yet: a recorded past month without its row reads 0 assigned (#2260), so a test that reads June's
# plan travels into June, and one that records a month to close it travels to after it with the
# marker before it, as the box stands on the 1st before the recording runs.
_IN_JUNE = "2026-06-20 12:00:00"
_IN_JULY = "2026-07-15 12:00:00"


def _plans_recorded_through(db_session: AsyncSession, month_key: str) -> None:
    db_session.add(AppSetting(key=PLANS_RECORDED_KEY, value=month_key))


async def _seed_account(db_session: AsyncSession) -> Account:
    """The account the bookings below are on, in EUR, and the dollar's quote, so every test with a
    `base_currency` runs with EUR and with USD as the base (#1849): a budget is in the base, a
    booking in euros is converted into it once (`BaseCurrency.of`)."""
    db_session.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    account = Account(
        id="acc_envelope_tests",
        iban="NL91ABNA0417164300",
        name="Envelope test account",
        balance=0.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
        is_own_account=True,
    )
    db_session.add(account)
    await db_session.flush()
    return account


@pytest.mark.asyncio
@time_machine.travel(_IN_JUNE, tick=False)
async def test_envelope_board_returns_budget_and_spend(
    client: AsyncClient,
    db_session: AsyncSession,
    base_currency: BaseCurrency,
) -> None:
    account = await _seed_account(db_session)
    db_session.add(
        Transaction(
            id="txn_env_board_june",
            account_id=account.id,
            booking_date=date(2026, 6, 10),
            value_date=date(2026, 6, 10),
            amount=-120.0,
            currency="EUR",
            category_id="cat_groceries",
        )
    )
    await db_session.commit()

    resp = await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})
    assert resp.status_code == 200

    payload = resp.json()
    groceries = next(item for item in payload["items"] if item["category_id"] == "cat_groceries")
    assert groceries["status"] == "open"
    assert groceries["budgeted_amount"] == pytest.approx(400.0)
    assert groceries["spent_amount"] == pytest.approx(base_currency.of(120.0))
    assert groceries["available_amount"] == pytest.approx(400.0 - base_currency.of(120.0))


@pytest.mark.asyncio
@time_machine.travel(_IN_JUNE, tick=False)
async def test_the_board_suggests_the_three_month_median(
    client: AsyncClient,
    db_session: AsyncSession,
    base_currency: BaseCurrency,
) -> None:
    """Each budgeted category's `suggested_allocation` is its 3-month median (A5), beside the
    static monthly_budget seed it does not replace."""
    account = await _seed_account(db_session)
    # €250 spent in groceries in each of the 3 months before June → median 250. On the 1st, so the
    # ledger saw all three whole and the median is taken over three (#1622).
    for month in (3, 4, 5):
        db_session.add(
            Transaction(
                id=f"txn_sugg_{month}",
                account_id=account.id,
                booking_date=date(2026, month, 1),
                value_date=date(2026, month, 1),
                amount=-250.0,
                currency="EUR",
                category_id="cat_groceries",
            )
        )
    await db_session.commit()

    # June seeds groceries at its monthly_budget (400) but suggests the median (250).
    board0 = (await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})).json()
    g0 = next(i for i in board0["items"] if i["category_id"] == "cat_groceries")
    assert g0["budgeted_amount"] == pytest.approx(400.0)
    assert g0["suggested_allocation"] == pytest.approx(base_currency.of(250.0))


@pytest.mark.asyncio
@time_machine.travel(_IN_JUNE, tick=False)
async def test_envelope_allocate_and_adjust(
    client: AsyncClient,
    db_session: AsyncSession,
    base_currency: BaseCurrency,
) -> None:
    await _seed_account(db_session)
    await db_session.commit()

    alloc = await client.post(
        "/api/v1/budgets/envelopes/allocate",
        json={
            "month_key": "2026-06",
            "category_id": "cat_groceries",
            "amount": 100.0,
            "notes": "Extra groceries for guests",
        },
    )
    assert alloc.status_code == 200
    assert alloc.json()["budgeted_amount"] == pytest.approx(500.0)

    adjust = await client.post(
        "/api/v1/budgets/envelopes/adjust",
        json={
            "month_key": "2026-06",
            "category_id": "cat_groceries",
            "amount": -75.0,
            "notes": "Trim budget down",
        },
    )
    assert adjust.status_code == 200
    assert adjust.json()["budgeted_amount"] == pytest.approx(425.0)

    board = await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})
    groceries = next(item for item in board.json()["items"] if item["category_id"] == "cat_groceries")
    assert groceries["budgeted_amount"] == pytest.approx(425.0)


@pytest.mark.asyncio
@time_machine.travel(_IN_JUNE, tick=False)
async def test_close_month_rolls_over_positive_balance(
    client: AsyncClient,
    db_session: AsyncSession,
    base_currency: BaseCurrency,
) -> None:
    account = await _seed_account(db_session)
    # May has ended and its recording has not run: the plan it writes stands there.
    _plans_recorded_through(db_session, "2026-04")
    # Every envelope's surplus rolls since #1774, so groceries (budget 400) is left the one budget:
    # the seed's other budgets would roll theirs into `rolled_over_total` below.
    for category in (await db_session.execute(select(Category))).scalars().all():
        if category.id != "cat_groceries":
            category.monthly_budget = 0.0

    db_session.add(
        Transaction(
            id="txn_env_roll_may",
            account_id=account.id,
            booking_date=date(2026, 5, 15),
            value_date=date(2026, 5, 15),
            amount=-100.0,
            currency="EUR",
            category_id="cat_groceries",
        )
    )
    await db_session.commit()
    # May's plan, as its recording writes it once the month has ended: the preview counts the rows
    # the close closes, and neither writes one (#1643, #1655).
    await record_month_plan(db_session, "2026-05")
    await db_session.commit()

    preview = await client.get(
        "/api/v1/budgets/envelopes/close-preview",
        params={"month_key": "2026-05", "carry_deficit": False},
    )
    assert preview.status_code == 200
    preview_groceries = next(
        item for item in preview.json()["items"] if item["category_id"] == "cat_groceries"
    )
    left = 400.0 - base_currency.of(100.0)
    assert preview_groceries["pre_close_balance"] == pytest.approx(left)
    assert preview_groceries["rollover_out"] == pytest.approx(left)
    assert preview_groceries["next_opening_balance"] == pytest.approx(left)

    close = await client.post(
        "/api/v1/budgets/envelopes/close-month",
        json={"month_key": "2026-05", "carry_deficit": False},
    )
    assert close.status_code == 200
    assert close.json()["closed_count"] >= 1
    assert close.json()["rolled_over_total"] == pytest.approx(left)

    next_month = await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})
    groceries_next = next(
        item for item in next_month.json()["items"] if item["category_id"] == "cat_groceries"
    )
    assert groceries_next["opening_balance"] == pytest.approx(left)
    assert groceries_next["budgeted_amount"] == pytest.approx(400.0)
    assert groceries_next["available_amount"] == pytest.approx(400.0 + left)


@pytest.mark.asyncio
@time_machine.travel(_IN_JUNE, tick=False)
async def test_close_month_can_carry_deficit_when_enabled(
    client: AsyncClient,
    db_session: AsyncSession,
    base_currency: BaseCurrency,
) -> None:
    account = await _seed_account(db_session)
    # May has ended and its recording has not run: the plan it writes stands there.
    _plans_recorded_through(db_session, "2026-04")
    groceries = await db_session.get(Category, "cat_groceries")
    assert groceries is not None
    groceries.rollover_enabled = True

    db_session.add(
        Transaction(
            id="txn_env_deficit_may",
            account_id=account.id,
            booking_date=date(2026, 5, 11),
            value_date=date(2026, 5, 11),
            amount=-550.0,
            currency="EUR",
            category_id="cat_groceries",
        )
    )
    await db_session.commit()
    # May's plan, as its recording writes it: the preview counts the rows the close closes, the
    # close writes none, and a close that closed nothing would hold neither half of what follows
    # (#1643, #1655).
    await record_month_plan(db_session, "2026-05")
    await db_session.commit()

    preview_without_carry = await client.get(
        "/api/v1/budgets/envelopes/close-preview",
        params={"month_key": "2026-05", "carry_deficit": False},
    )
    assert preview_without_carry.status_code == 200
    no_carry = next(
        item
        for item in preview_without_carry.json()["items"]
        if item["category_id"] == "cat_groceries"
    )
    short = 400.0 - base_currency.of(550.0)
    assert no_carry["pre_close_balance"] == pytest.approx(short)
    assert no_carry["rollover_out"] == pytest.approx(0.0)

    preview_with_carry = await client.get(
        "/api/v1/budgets/envelopes/close-preview",
        params={"month_key": "2026-05", "carry_deficit": True},
    )
    assert preview_with_carry.status_code == 200
    with_carry = next(
        item
        for item in preview_with_carry.json()["items"]
        if item["category_id"] == "cat_groceries"
    )
    assert with_carry["rollover_out"] == pytest.approx(short)

    close = await client.post(
        "/api/v1/budgets/envelopes/close-month",
        json={"month_key": "2026-05", "carry_deficit": True},
    )
    assert close.status_code == 200

    # THE CLOSE STILL RECORDS THE CARRY -- that is what the two previews above measure, and it is
    # unchanged. What the READER is shown is no longer that column: since B2 the board derives its
    # figures, and since the owner's decision of 9 September 2026 a shortfall does not open the
    # next month. So June opens at zero, and May keeps its own -150 where it happened.
    #
    # THE TWO ARE NOT IN CONFLICT, they are two eras of one number. `carry_deficit` writes a
    # close-era column that nothing reads any more; B3 removes the close and the column with it.
    # Until then this test holds both halves so that neither can move unnoticed.
    next_month = await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})
    groceries_next = next(
        item for item in next_month.json()["items"] if item["category_id"] == "cat_groceries"
    )
    assert groceries_next["opening_balance"] == pytest.approx(0.0), (
        "a shortfall does not roll: June starts clean and the pool carries it"
    )

    may = await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-05"})
    groceries_may = next(
        item for item in may.json()["items"] if item["category_id"] == "cat_groceries"
    )
    assert groceries_may["available_amount"] == pytest.approx(short), (
        "and the month it happened keeps its red -- nothing is rewritten"
    )


@pytest.mark.asyncio
@time_machine.travel(_IN_JULY, tick=False)
async def test_dashboard_categories_uses_envelope_rollover_budget(
    client: AsyncClient,
    db_session: AsyncSession,
    base_currency: BaseCurrency,
) -> None:
    account = await _seed_account(db_session)
    # May and June have ended unrecorded: the plans written below stand there.
    _plans_recorded_through(db_session, "2026-04")
    groceries = await db_session.get(Category, "cat_groceries")
    assert groceries is not None
    groceries.rollover_enabled = True

    db_session.add_all(
        [
            Transaction(
                id="txn_env_dash_may",
                account_id=account.id,
                booking_date=date(2026, 5, 10),
                value_date=date(2026, 5, 10),
                amount=-100.0,
                currency="EUR",
                category_id="cat_groceries",
            ),
            Transaction(
                id="txn_env_dash_june",
                account_id=account.id,
                booking_date=date(2026, 6, 10),
                value_date=date(2026, 6, 10),
                amount=-50.0,
                currency="EUR",
                category_id="cat_groceries",
            ),
        ]
    )
    await db_session.commit()

    await record_month_plan(db_session, "2026-05")  # May's plan, as its recording writes it (#1643)
    await db_session.commit()
    close = await client.post(
        "/api/v1/budgets/envelopes/close-month",
        json={"month_key": "2026-05", "carry_deficit": False},
    )
    assert close.status_code == 200
    # June's rows, as its recording writes them once June has ended: the close writes next month's
    # row only while that month is the one we are in (#1655).
    await record_month_plan(db_session, "2026-06")
    await db_session.commit()

    categories = await client.get(
        "/api/v1/dashboard/categories",
        params={"from_date": "2026-06-01", "to_date": "2026-06-30"},
    )
    assert categories.status_code == 200
    payload = categories.json()["items"]
    groceries_row = next(item for item in payload if item["category_id"] == "cat_groceries")

    budget = 400.0 + 400.0 - base_currency.of(100.0)
    assert groceries_row["total"] == pytest.approx(base_currency.of(50.0))
    assert groceries_row["budget"] == pytest.approx(budget)
    assert groceries_row["effective_budget"] == pytest.approx(budget)
    assert groceries_row["budget_used_pct"] == pytest.approx(base_currency.of(50.0) / budget * 100.0)


async def _seed_budgeted_categories(db_session: AsyncSession, n: int) -> None:
    db_session.add_all(
        Category(
            id=f"cat_perf_{i}",
            name=f"Perf category {i}",
            color="#71717a",
            monthly_budget=100.0 + i,
            icon="tag",
            rollover_enabled=(i % 2 == 0),
        )
        for i in range(n)
    )
    await db_session.commit()


@pytest.mark.asyncio
@pytest.mark.parametrize("n_categories", [5, 20])
async def test_ensure_month_envelopes_select_count_is_constant(
    db_session: AsyncSession, n_categories: int
) -> None:
    """`ensure_month_envelopes` must not issue a SELECT per budgeted category — a
    regression guard against the O(categories) N+1 the 2026-07-23 audit found (#73)."""
    await _seed_budgeted_categories(db_session, n_categories)

    selects = {"n": 0}

    def _on_exec(conn, cursor, statement, params, context, executemany):  # noqa: ANN001
        if statement.lstrip().upper().startswith("SELECT"):
            selects["n"] += 1

    event.listen(test_engine.sync_engine, "before_cursor_execute", _on_exec)
    try:
        rows = await ensure_month_envelopes(db_session, "2026-08")
    finally:
        event.remove(test_engine.sync_engine, "before_cursor_execute", _on_exec)
    await db_session.commit()

    assert len(rows) >= n_categories
    # Constant handful (categories, this-month lookup, previous-month rollover lookup,
    # final joined select, plus the fixture's own default seeded categories), NOT
    # ~n_categories. The old code issued up to two SELECTs per category (existing-envelope
    # check + rollover lookup) — measured 8 constant at both 5 and 20 synthetic categories.
    # SINCE #1257 THE WALK IS INSIDE: the rows are the walk's keys, so `ensure_month_envelopes`
    # runs `derived_board` (board categories, holding candidates, anchors, the series) before it
    # can say which rows there are — measured 18 at both 5 and 20 categories, still constant in
    # the number of categories, which is what this guard is about. SINCE #1643 the walk also reads
    # where the recorded plans end (`unrecorded_months`): one statement more, and still constant.
    # SINCE #1849 the series' sum reads the base currency it is in (`money_agg`): one more again,
    # measured 21 at both 5 and 20 categories.
    assert selects["n"] <= 21, f"{selects['n']} SELECTs for {n_categories} categories — N+1 regressed"


@pytest.mark.asyncio
async def test_a_month_refuses_to_close_while_an_older_one_is_open(
    client: AsyncClient,
    db_session: AsyncSession,
    base_currency: BaseCurrency,
) -> None:
    """Issue #273. Closing out of order does not fail loudly — it loses money quietly.

    The rollover is credited to the next month only while that month is still `open`, but the
    `rollover_out` posting is written and counted in `rolled_over_total` either way. So closing
    May before April left April's surplus credited nowhere while the API reported it as
    transferred. Ordering used to be a convention, and a convention is a second way of doing it;
    now there is one way.
    """
    account = await _seed_account(db_session)
    groceries = await db_session.get(Category, "cat_groceries")
    assert groceries is not None
    groceries.rollover_enabled = True
    for month, day in (("2026-04", date(2026, 4, 15)), ("2026-05", date(2026, 5, 15))):
        db_session.add(
            Transaction(
                id=f"txn_order_{month}", account_id=account.id, booking_date=day, value_date=day,
                amount=-100.0, currency="EUR", category_id="cat_groceries",
            )
        )
    await db_session.commit()

    # Both months recorded, so each holds open rows: a look writes none (#1643).
    for month in ("2026-04", "2026-05"):
        await record_month_plan(db_session, month)
    await db_session.commit()

    out_of_order = await client.post(
        "/api/v1/budgets/envelopes/close-month",
        json={"month_key": "2026-05", "carry_deficit": False},
    )
    assert out_of_order.status_code != 200, "May closed while April was still open"
    assert "2026-04" in out_of_order.text, "the refusal must name the month that comes first"


@pytest.mark.asyncio
@time_machine.travel(_IN_JUNE, tick=False)
async def test_two_missed_months_close_oldest_first_and_the_carry_arrives(
    client: AsyncClient,
    db_session: AsyncSession,
    base_currency: BaseCurrency,
) -> None:
    """A box off across two 1sts. In order, the surplus reaches the month after the last one."""
    account = await _seed_account(db_session)
    # April and May have ended unrecorded: the plans written below stand there.
    _plans_recorded_through(db_session, "2026-03")
    groceries = await db_session.get(Category, "cat_groceries")
    assert groceries is not None
    groceries.rollover_enabled = True
    for month, day in (("2026-04", date(2026, 4, 15)), ("2026-05", date(2026, 5, 15))):
        db_session.add(
            Transaction(
                id=f"txn_catchup_{month}", account_id=account.id, booking_date=day, value_date=day,
                amount=-100.0, currency="EUR", category_id="cat_groceries",
            )
        )
    await db_session.commit()

    # Each month's plan, as its recording writes it: the close writes none (#1643).
    for month in ("2026-04", "2026-05"):
        await record_month_plan(db_session, month)
    await db_session.commit()
    for month in ("2026-04", "2026-05"):
        closed = await client.post(
            "/api/v1/budgets/envelopes/close-month",
            json={"month_key": month, "carry_deficit": False},
        )
        assert closed.status_code == 200, closed.text

    june = await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})
    groceries_june = next(
        item for item in june.json()["items"] if item["category_id"] == "cat_groceries"
    )
    # April carried 300 into May, which budgeted 400 and spent 100 → 600 into June (in EUR).
    assert groceries_june["opening_balance"] == pytest.approx(800.0 - 2 * base_currency.of(100.0))


@pytest.mark.asyncio
async def test_closing_the_same_month_twice_changes_nothing(
    client: AsyncClient,
    db_session: AsyncSession,
    base_currency: BaseCurrency,
) -> None:
    """The startup catch-up runs on EVERY boot, so idempotence stopped being an implementation
    detail. It rests on one `status == "closed"` check and was pinned nowhere: `BudgetEnvelopePosting`
    has no unique constraint on its deterministic `source_id`, so a second pass would duplicate the
    postings and credit the next month's opening balance twice."""
    account = await _seed_account(db_session)
    groceries = await db_session.get(Category, "cat_groceries")
    assert groceries is not None
    groceries.rollover_enabled = True
    db_session.add(
        Transaction(
            id="txn_idem_may", account_id=account.id, booking_date=date(2026, 5, 15),
            value_date=date(2026, 5, 15), amount=-100.0, currency="EUR",
            category_id="cat_groceries",
        )
    )
    await db_session.commit()
    await record_month_plan(db_session, "2026-05")  # the rows the close then closes (#1643)
    await db_session.commit()

    first = await client.post(
        "/api/v1/budgets/envelopes/close-month",
        json={"month_key": "2026-05", "carry_deficit": False},
    )
    assert first.status_code == 200
    opening_after_first = next(
        item
        for item in (
            await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})
        ).json()["items"]
        if item["category_id"] == "cat_groceries"
    )["opening_balance"]

    second = await client.post(
        "/api/v1/budgets/envelopes/close-month",
        json={"month_key": "2026-05", "carry_deficit": False},
    )
    assert second.status_code == 200
    assert second.json()["closed_count"] == 0, "a second close must close nothing"
    opening_after_second = next(
        item
        for item in (
            await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})
        ).json()["items"]
        if item["category_id"] == "cat_groceries"
    )["opening_balance"]
    assert opening_after_second == pytest.approx(opening_after_first), "the carry was applied twice"


@pytest.mark.asyncio
@time_machine.travel(_IN_JUNE, tick=False)
async def test_a_multi_month_period_adds_up_the_envelopes_it_covers(
    client: AsyncClient,
    db_session: AsyncSession,
    base_currency: BaseCurrency,
) -> None:
    """One category, one definition — whatever period the reader picks.

    `effective_budget` calls itself "the single source of truth for the budget figure", and its own
    docstring scopes that to "the same category-MONTH". Outside a single month the breakdown fell
    back to `monthly_budget * months_in_period` and the envelopes stopped existing: a reader who
    budgeted 100 in May and 250 in June, and then widened the period to cover both, was told 800 —
    twice a number nobody had assigned since. Nothing on the card says which of the two readings it
    is showing, so the figure changes when the period does and the change looks like the data.
    """
    account = await _seed_account(db_session)
    # May has ended unrecorded, so a change there starts from its plan (#2260).
    _plans_recorded_through(db_session, "2026-04")
    # A row only appears in the breakdown when the period holds spend for it.
    db_session.add_all(
        [
            Transaction(
                id=f"txn_multi_{month}",
                account_id=account.id,
                booking_date=date(2026, month, 10),
                value_date=date(2026, month, 10),
                amount=-40.0,
                currency="EUR",
                category_id="cat_groceries",
            )
            for month in (5, 6)
        ]
    )
    await db_session.commit()

    # `cat_groceries` seeds each envelope at its monthly_budget of 400; move each month off it.
    for month_key, delta in (("2026-05", -300.0), ("2026-06", -150.0)):
        moved = await client.post(
            "/api/v1/budgets/envelopes/adjust",
            json={"month_key": month_key, "category_id": "cat_groceries", "amount": delta},
        )
        assert moved.status_code == 200

    may = await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-05"})
    june = await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})
    budgets = [
        next(i for i in r.json()["items"] if i["category_id"] == "cat_groceries")["budgeted_amount"]
        for r in (may, june)
    ]
    assert budgets == pytest.approx([100.0, 250.0]), "the two months were set apart on purpose"

    both = await client.get(
        "/api/v1/dashboard/categories",
        params={"from_date": "2026-05-01", "to_date": "2026-06-30"},
    )
    assert both.status_code == 200
    row = next(i for i in both.json()["items"] if i["category_id"] == "cat_groceries")

    assert row["budget"] == pytest.approx(sum(budgets)), (
        "a period that covers two months must add up those two months' envelopes, not multiply a "
        "number the envelopes replaced"
    )


@pytest.mark.asyncio
async def test_reading_the_breakdown_creates_no_envelopes(
    client: AsyncClient,
    db_session: AsyncSession,
    base_currency: BaseCurrency,
) -> None:
    """A GET that materialises rows is a GET that decides something.

    `get_month_envelopes` is `ensure_month_envelopes` under another name, and it wrote a row for
    every budgeted category until #1643. The breakdown covers every month the reader's period
    holds, so reading through it would have written a year of envelopes — future months included —
    for a card nobody asked to budget with, on a request that only needed a number.
    """
    account = await _seed_account(db_session)
    db_session.add(
        Transaction(
            id="txn_no_write",
            account_id=account.id,
            booking_date=date(2026, 6, 10),
            value_date=date(2026, 6, 10),
            amount=-25.0,
            currency="EUR",
            category_id="cat_groceries",
        )
    )
    await db_session.commit()

    async def envelope_count() -> int:
        return len((await db_session.execute(select(BudgetEnvelope))).scalars().all())

    before = await envelope_count()

    spanning_a_year = await client.get(
        "/api/v1/dashboard/categories",
        params={"from_date": "2026-01-01", "to_date": "2026-12-31"},
    )
    assert spanning_a_year.status_code == 200

    assert await envelope_count() == before, (
        "reading a twelve-month breakdown must not budget twelve months on the reader's behalf"
    )


@pytest.mark.asyncio
@time_machine.travel(_IN_JUNE, tick=False)
async def test_moving_money_between_envelopes_is_one_handling(
    client: AsyncClient,
    db_session: AsyncSession,
    base_currency: BaseCurrency,
) -> None:
    """The move envelope budgeting is built on, and the one step of it we did not have.

    "This category is short, take it from that one" is the handling a reader does most: it repairs
    coverage without redoing the month's allocation. Before this it was two separate adjustments,
    and nothing in the postings said they belonged together — so a month's audit trail showed one
    envelope losing money and another gaining it, for no recorded reason.

    Both sides carry the same `source_id`, which is what makes it one handling rather than two that
    happen to cancel. `posting_type` stays `adjust` and `source_type` stays `manual`: both columns
    are CHECK-constrained, and a new value in either is a migration this does not need.
    """
    await _seed_account(db_session)
    await db_session.commit()

    before = await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})
    start = {
        item["category_id"]: item["budgeted_amount"] for item in before.json()["items"]
    }
    assert "cat_groceries" in start and "cat_fixed_costs" in start, "two budgeted categories"

    moved = await client.post(
        "/api/v1/budgets/envelopes/move",
        json={
            "month_key": "2026-06",
            "from_category_id": "cat_groceries",
            "to_category_id": "cat_fixed_costs",
            "amount": 75.0,
            "notes": "Cover the energy bill",
        },
    )
    assert moved.status_code == 200

    after = await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})
    now = {item["category_id"]: item["budgeted_amount"] for item in after.json()["items"]}

    assert now["cat_groceries"] == pytest.approx(start["cat_groceries"] - 75.0)
    assert now["cat_fixed_costs"] == pytest.approx(start["cat_fixed_costs"] + 75.0)

    # THE POOL IS UNTOUCHED, measured around a SECOND move rather than across the first.
    # The board's GET materialises envelopes under a best-effort commit; the read-before-write gate
    # runs the suite with every one of those skipped, so a reading taken before the first move and
    # one taken after it sit on either side of a persistence boundary that gate deliberately
    # breaks — and the difference it showed was the envelopes appearing, not the move. Both
    # readings here are taken with the same rows on disk, which is what the claim is about.
    pool_before = after.json()["ready_to_assign"]
    again = await client.post(
        "/api/v1/budgets/envelopes/move",
        json={
            "month_key": "2026-06",
            "from_category_id": "cat_groceries",
            "to_category_id": "cat_fixed_costs",
            "amount": 25.0,
        },
    )
    assert again.status_code == 200
    final = await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})
    assert final.json()["ready_to_assign"] == pytest.approx(pool_before)
    settled = {item["category_id"]: item["budgeted_amount"] for item in final.json()["items"]}
    assert settled["cat_groceries"] == pytest.approx(now["cat_groceries"] - 25.0)
    assert settled["cat_fixed_costs"] == pytest.approx(now["cat_fixed_costs"] + 25.0)

    # And the two sides are one handling, not two that happen to cancel.
    postings = (await db_session.execute(select(BudgetEnvelopePosting))).scalars().all()
    linked = [p for p in postings if (p.source_id or "").startswith("mv_")]
    assert len(linked) == 4, "two moves, two postings each"
    by_move: dict[str, list[float]] = {}
    for posting in linked:
        by_move.setdefault(str(posting.source_id), []).append(round(posting.amount, 2))
    assert len(by_move) == 2, "each move has its own id"
    assert sorted(sorted(v) for v in by_move.values()) == [[-75.0, 75.0], [-25.0, 25.0]]


@pytest.mark.asyncio
async def test_a_move_to_the_same_envelope_is_refused(
    client: AsyncClient,
    db_session: AsyncSession,
    base_currency: BaseCurrency,
) -> None:
    """Moving money to where it already is is not a handling; it is a mistake with an audit trail."""
    await _seed_account(db_session)
    await db_session.commit()

    same = await client.post(
        "/api/v1/budgets/envelopes/move",
        json={
            "month_key": "2026-06",
            "from_category_id": "cat_groceries",
            "to_category_id": "cat_groceries",
            "amount": 10.0,
        },
    )
    assert same.status_code == 422

    negative = await client.post(
        "/api/v1/budgets/envelopes/move",
        json={
            "month_key": "2026-06",
            "from_category_id": "cat_groceries",
            "to_category_id": "cat_fixed_costs",
            "amount": -10.0,
        },
    )
    assert negative.status_code == 422, "a negative move is the same move backwards, written twice"


@pytest.mark.asyncio
@time_machine.travel(_IN_JUNE, tick=False)
async def test_the_board_publishes_what_the_screen_has_to_say(
    client: AsyncClient,
    db_session: AsyncSession,
    base_currency: BaseCurrency,
) -> None:
    """Her §3 and §4 need figures the board computed but never handed out.

    THE SCREEN MUST NOT DO THIS ARITHMETIC ITSELF. Deriving them in the client would put a second
    definition of each on the far side of the wire, and this repository has paid for that before:
    two screens that disagree about one number are two definitions, not one bug.

      * `accounts_total` — the first term of her §3 sentence, *"van het geld op je rekeningen zit
                           € X in enveloppen"*. Since B2 the pool is a stock, so the sentence names
                           the accounts and the envelopes rather than four monthly terms.
      * `as_of`          — the peildatum that total was measured on. Today on the current month,
                           the month's last day on any other; without it the figure on a past month
                           is today's balance under yesterday's heading.
      * `total_to_target`— §4's fourth gauge: what every envelope still lacks toward its target,
                           summed. An envelope over its target lacks nothing and contributes 0 —
                           never a negative that would quietly fund another envelope's shortfall.

    THREE FIELDS LEFT WITH B2 and are asserted absent below rather than silently dropped: `income`,
    `carried_surplus` and `carried_deficit` were the monthly flow's own terms, and two of the three
    were written by a close nothing reads any more.
    """
    account = await _seed_account(db_session)
    groceries = await db_session.get(Category, "cat_groceries")
    assert groceries is not None
    groceries.target_amount = 600.0
    # THE KIND, NOT ONLY THE AMOUNT. `target_amount` alone cannot be read — 600 means six different
    # things — and an envelope whose kind is unset asks for nothing at all.
    groceries.target_type = "refill"
    db_session.add_all([
        Transaction(
            id="txn_board_income", account_id=account.id,
            booking_date=date(2026, 6, 1), value_date=date(2026, 6, 1),
            amount=2000.0, currency="EUR",
        ),
        Transaction(
            id="txn_board_spend", account_id=account.id,
            booking_date=date(2026, 6, 10), value_date=date(2026, 6, 10),
            amount=-120.0, currency="EUR", category_id="cat_groceries",
        ),
    ])
    await db_session.commit()

    payload = (
        await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})
    ).json()

    assert payload["accounts_total"] is not None
    assert payload["as_of"] is not None
    assert "income" not in payload
    assert "carried_surplus" not in payload
    assert "carried_deficit" not in payload

    # groceries: budgeted 400, spent 120, so 280 available against a 600 target — 320 short.
    groceries_row = next(i for i in payload["items"] if i["category_id"] == "cat_groceries")
    assert groceries_row["available_amount"] == pytest.approx(400.0 - base_currency.of(120.0))
    assert groceries_row["target_needed"] == pytest.approx(200.0 + base_currency.of(120.0))
    assert groceries_row["target_type"] == "refill"
    assert payload["total_to_target"] == pytest.approx(200.0 + base_currency.of(120.0))


@pytest.mark.asyncio
@time_machine.travel(_IN_JUNE, tick=False)
async def test_an_envelope_past_its_target_lacks_nothing(
    client: AsyncClient,
    db_session: AsyncSession,
    base_currency: BaseCurrency,
) -> None:
    """A negative shortfall is not a contribution. An envelope holding more than its target would
    otherwise cancel out another envelope's real gap, and the gauge would report a household closer
    to its targets than it is — the one direction a figure like this must never round toward."""
    await _seed_account(db_session)
    groceries = await db_session.get(Category, "cat_groceries")
    fixed = await db_session.get(Category, "cat_fixed_costs")
    assert groceries is not None and fixed is not None
    # Groceries is 400 available against a 100 target: 300 OVER, and it lacks nothing.
    groceries.target_amount = 100.0
    groceries.target_type = "refill"
    # Fixed costs is 1500 available against a 2000 target: 500 short.
    fixed.target_amount = 2000.0
    fixed.target_type = "refill"
    await db_session.commit()

    payload = (
        await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})
    ).json()

    assert payload["total_to_target"] == pytest.approx(500.0), (
        "groceries' 300 over target must not pay for the 500 that fixed costs is short"
    )


@pytest.mark.asyncio
@time_machine.travel(_IN_JUNE, tick=False)
async def test_the_gauge_reads_a_target_through_its_kind_and_not_through_one_formula(
    client: AsyncClient,
    db_session: AsyncSession,
    base_currency: BaseCurrency,
) -> None:
    """THE DEFECT #943 SHIPPED, measured through the endpoint that printed it.

    `total_to_target` was `max(0, target_amount - available)` for every envelope, which is
    `refill`'s question asked of all six kinds. Here two envelopes carry the SAME amount and
    different kinds, so one formula cannot produce both answers:

      * groceries, `monthly` 400: 400 is already assigned this month, so it needs nothing. Under
        the old line it read 400 - 280 available = 120 short.
      * fixed costs, `refill` 400: 1500 is available, so it is past its target and needs nothing
        either.

    A `balance` target is in the fold as well, because it is the kind that must contribute zero
    while still having an amount a reader can see.
    """
    account = await _seed_account(db_session)
    groceries = await db_session.get(Category, "cat_groceries")
    fixed = await db_session.get(Category, "cat_fixed_costs")
    assert groceries is not None and fixed is not None
    groceries.target_amount = 400.0
    groceries.target_type = "monthly"
    fixed.target_amount = 400.0
    fixed.target_type = "balance"
    db_session.add(
        Transaction(
            id="txn_kind_spend", account_id=account.id,
            booking_date=date(2026, 6, 10), value_date=date(2026, 6, 10),
            amount=-120.0, currency="EUR", category_id="cat_groceries",
        )
    )
    await db_session.commit()

    payload = (
        await client.get("/api/v1/budgets/envelopes", params={"month_key": "2026-06"})
    ).json()
    rows = {item["category_id"]: item for item in payload["items"]}

    assert rows["cat_groceries"]["available_amount"] == pytest.approx(400.0 - base_currency.of(120.0))
    assert rows["cat_groceries"]["target_needed"] == pytest.approx(0.0), (
        "a monthly target with its month's amount already assigned needs nothing"
    )
    assert rows["cat_fixed_costs"]["target_needed"] == pytest.approx(0.0), (
        "a balance target has no month that is behind"
    )
    assert payload["total_to_target"] == pytest.approx(0.0)
