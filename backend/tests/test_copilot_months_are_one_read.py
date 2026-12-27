"""The copilot's chart and its variation read their months once, over a bounded range (#1597).

The chart of a named category asked the board's Spent once for every month of its range, and the
variation asked the category card's totals once a month, so the reads grew with the range. And a
range the model wrote itself was not bounded: a model that opened it in 1970 walked some six
hundred empty months before the first booking. These hold the done-sentence: the reads do not
depend on the number of months, a range starts where the ledger does, and every figure is the one
the month-by-month reading gave, compared exactly (#1849).
"""
from __future__ import annotations

import calendar
import json
from collections.abc import Awaitable, Callable
from datetime import date, timedelta
from decimal import Decimal
from statistics import fmean, pstdev
from typing import Any

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.category import Category
from app.models.money_minor_triggers import BASE_CURRENCY_CACHE_KEY
from app.models.transaction import Transaction
from app.services import assistant, exact_figures
from tests.conftest import test_engine

pytestmark = pytest.mark.asyncio

GROCERIES = "cat_groceries"  # the groceries category of the test tree
BAKERY = "cat_bakery_1597"
FIRST_MONTH = date(2024, 7, 1)
LAST_DAY = date(2026, 6, 20)


def _txn(tid: str, day: date, amount: float, category_id: str) -> Transaction:
    return Transaction(
        id=f"txn_1597_{tid}", account_id="acc_1597", booking_date=day, value_date=day,
        amount=amount, currency="EUR", category_id=category_id, counterparty_name="Shop",
    )


async def _account(db: AsyncSession) -> None:
    db.add(Account(id="acc_1597", iban="NL91MNTH0000015971", name="Payment", balance=0.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db.flush()


def _months() -> list[date]:
    """The first day of each of the twenty-four months from July 2024 to June 2026."""
    months = [FIRST_MONTH]
    while len(months) < 24:
        months.append((months[-1] + timedelta(days=32)).replace(day=1))
    return months


async def _groceries(db: AsyncSession) -> None:
    """Groceries in every month, a bakery under them every third month and a refund every fifth:
    the board's Spent folds the branch and nets what came back."""
    await _account(db)
    db.add(Category(id=BAKERY, name="Bakery 1597", parent_id=GROCERIES, monthly_budget=0.0))
    await db.flush()
    for index, month in enumerate(_months()):
        db.add(_txn(f"g{index}", month.replace(day=10), -(100.0 + index), GROCERIES))
        if index % 3 == 0:
            db.add(_txn(f"b{index}", month.replace(day=12), -25.0, BAKERY))
        if index % 5 == 0:
            db.add(_txn(f"r{index}", month.replace(day=14), 20.0, GROCERIES))
    await db.commit()


async def _selects(db: AsyncSession, work: Callable[[], Awaitable[Any]]) -> tuple[int, Any]:
    """How many SELECTs ``work`` sends, from a session that starts empty."""
    db.expunge_all()
    selects = {"n": 0}

    def _on_exec(conn: Any, cursor: Any, statement: str, *rest: Any) -> None:
        if statement.lstrip().upper().startswith("SELECT"):
            selects["n"] += 1

    event.listen(test_engine.sync_engine, "before_cursor_execute", _on_exec)
    try:
        result = await work()
    finally:
        event.remove(test_engine.sync_engine, "before_cursor_execute", _on_exec)
    return selects["n"], result


async def test_a_category_chart_asks_as_much_for_two_years_as_for_three_months(
    db_session: AsyncSession,
) -> None:
    await _groceries(db_session)
    filters = await assistant._cashflow_filters(db_session)
    conversion = await exact_figures.conversion(db_session)
    # The base currency is read once a session (#1849) and kept in its info; known up front here,
    # so the counts compare the spans and not that one first read.
    db_session.info[BASE_CURRENCY_CACHE_KEY] = "EUR"

    def chart(date_from: date) -> Callable[[], Awaitable[list[tuple[str, Money | None]]]]:
        return lambda: assistant.build_monthly_series(
            db_session, intent="spend_by_category", entity="Boodschappen", date_from=date_from,
            date_to=LAST_DAY, filters=filters, conversion=conversion,
        )

    short_reads, short = await _selects(db_session, chart(date(2026, 4, 1)))
    long_reads, long = await _selects(db_session, chart(FIRST_MONTH))

    assert (len(short), len(long)) == (3, 24)
    # Measured (a count of nothing would pass as well), and the same for eight times the months.
    assert 0 < long_reads == short_reads
    # Every month is the board's Spent over that month, as `_board_spend` reads it on its own.
    for label, value in long:
        first = date(int(label[:4]), int(label[5:]), 1)
        last = min(LAST_DAY, first.replace(day=calendar.monthrange(first.year, first.month)[1]))
        alone = await assistant._board_spend(db_session, GROCERIES, first, last, conversion)
        assert alone is not None and value == alone, label
    # July 2024: 100 of groceries and 25 at the bakery, 20 of it back.
    assert dict(long)["2024-07"] == Money(Decimal(105), "EUR")


async def test_the_variation_asks_as_much_for_two_years_as_for_three_months(
    db_session: AsyncSession,
) -> None:
    await _account(db_session)
    db_session.add_all([
        Category(id="cat_steady_1597", name="Steady 1597"),
        Category(id="cat_swing_1597", name="Swing 1597"),
    ])
    await db_session.flush()
    for index, month in enumerate(_months()):
        db_session.add(_txn(f"s{index}", month.replace(day=5), -500.0, "cat_steady_1597"))
    # 10 in September 2024 and 2000 in February 2026: eighteen months from the first to the last,
    # the sixteen between them counted as nothing spent.
    db_session.add_all([
        _txn("w1", date(2024, 9, 5), -10.0, "cat_swing_1597"),
        _txn("w2", date(2026, 2, 5), -2000.0, "cat_swing_1597"),
    ])
    await db_session.commit()
    filters = await assistant._cashflow_filters(db_session)
    conversion = await exact_figures.conversion(db_session)
    # The base currency is read once a session (#1849) and kept in its info; known up front here,
    # so the counts compare the spans and not that one first read.
    db_session.info[BASE_CURRENCY_CACHE_KEY] = "EUR"

    def variation(date_from: date) -> Callable[[], Awaitable[list[dict]]]:
        return lambda: assistant.category_spend_variation(
            db_session, date_from=date_from, date_to=LAST_DAY, filters=filters, conversion=conversion,
        )

    short_reads, _ = await _selects(db_session, variation(date(2026, 4, 1)))
    long_reads, ranked = await _selects(db_session, variation(FIRST_MONTH))

    assert 0 < long_reads == short_reads
    assert [row["category"] for row in ranked] == ["Swing 1597", "Steady 1597"]
    swing, steady = ranked
    window = [10.0, *[0.0] * 16, 2000.0]
    assert swing["months"] == 18
    assert float(swing["std"].amount) == pytest.approx(round(pstdev(window), 2))
    assert float(swing["mean"].amount) == pytest.approx(round(fmean(window), 2))
    assert (swing["min"], swing["max"]) == (Money(Decimal(0), "EUR"), Money(Decimal(2000), "EUR"))
    assert steady["months"] == 24
    assert (steady["std"], steady["mean"]) == (Money(Decimal(0), "EUR"), Money(Decimal(500), "EUR"))


@time_machine.travel("2026-06-20 12:00:00", tick=False)
async def test_a_range_the_model_opens_in_1970_starts_where_the_ledger_does(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`chart` and `category_variation` walked every month of a range the model wrote, from 1970
    some six hundred before the first booking. They start it at the ledger's first month now, and
    what the reader and the model get is what a range opened there gives."""
    await _groceries(db_session)
    monkeypatch.setattr(
        "app.services.llm_providers.active_config", lambda: ("openai", "k", "gpt-4o-mini")
    )
    starts: list[tuple[str, date]] = []
    real_series, real_variation = assistant.build_monthly_series, assistant.category_spend_variation

    async def series(db: AsyncSession, **kwargs: Any) -> list[tuple[str, float | None]]:
        starts.append(("chart", kwargs["date_from"]))
        return await real_series(db, **kwargs)

    async def variation(db: AsyncSession, **kwargs: Any) -> list[dict]:
        starts.append(("variation", kwargs["date_from"]))
        return await real_variation(db, **kwargs)

    monkeypatch.setattr(assistant, "build_monthly_series", series)
    monkeypatch.setattr(assistant, "category_spend_variation", variation)
    replies: list[str] = []
    last_messages: list[str] = []

    async def fake_chat(*args: Any, **kwargs: Any) -> str:
        last_messages.append(str(kwargs["messages"][-1]["content"]))
        return replies.pop(0)

    monkeypatch.setattr("app.services.llm_providers.chat_completion", fake_chat)

    async def ask(date_from: str) -> tuple[dict, list[str]]:
        span = {"period": "custom", "date_from": date_from, "date_to": LAST_DAY.isoformat()}
        replies.extend([
            json.dumps({"tool": "chart", "args": {"intent": "spend_by_category", "entity": "Boodschappen", **span}}),
            json.dumps({"tool": "category_variation", "args": span}),
            json.dumps({"final": {"reply": "Done.", "actions": []}}),
        ])
        last_messages.clear()
        response = await client.post(
            "/api/v1/assistant/chat",
            json={"messages": [{"role": "user", "content": "chart my groceries"}], "locale": "en"},
        )
        assert response.status_code == 200, response.text
        return response.json(), [m for m in last_messages if m.startswith("TOOL_RESULT")]

    from_1970, results_from_1970 = await ask("1970-01-01")
    assert starts == [("chart", FIRST_MONTH), ("variation", FIRST_MONTH)]

    from_the_ledger, results_from_the_ledger = await ask(FIRST_MONTH.isoformat())
    assert len(from_1970["answer"]["series"]) == 24
    assert from_1970["answer"] == from_the_ledger["answer"]
    assert len(results_from_1970) == 2
    assert results_from_1970 == results_from_the_ledger
