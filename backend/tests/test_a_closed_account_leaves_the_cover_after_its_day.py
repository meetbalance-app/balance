"""A report names a closed account as covered only for a period it was open in (#2172, item 7).

The cashflow scope lists every linked account that counts while open, a closed one included, and
put all their names on its descriptor whatever the report's dates: a cover for March named an
account closed on 31 January, none of whose rows count in March. The names now leave out an account
closed before the first day the block reads: its own start, or its comparison window's when it
compares, and never for a block that reads every row. What the scope COUNTS does not move: its
account list and its clauses stay as they were, because one scope object also answers a widget's
comparison window, and a March report compared with January still counts the closed account's
January rows.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.report_scope import SCOPE_CASHFLOW, build_scope

pytestmark = pytest.mark.asyncio

CLOSED_ON = date(2026, 1, 31)


async def _ledger(db: AsyncSession) -> None:
    db.add_all(
        [
            Account(id="acc_open", iban="NL01BANK0000002172", name="Current", balance=0.0,
                    currency="EUR", is_active=True, is_manual=False, is_own_account=True),
            Account(id="acc_closed", iban="NL02BANK0000002172", name="Old current", balance=0.0,
                    currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                    closed_on=CLOSED_ON),
        ]
    )
    await db.flush()
    for txn_id, account_id, day in (
        ("t_jan_closed", "acc_closed", date(2026, 1, 20)),
        ("t_jan_open", "acc_open", date(2026, 1, 21)),
        ("t_mar_open", "acc_open", date(2026, 3, 14)),
    ):
        db.add(Transaction(id=txn_id, account_id=account_id, booking_date=day, value_date=day,
                           amount=-10.0, currency="EUR", counterparty_name="Shop"))
    await db.commit()


async def test_the_names_leave_out_an_account_closed_before_the_period(db_session: AsyncSession) -> None:
    await _ledger(db_session)
    march = await build_scope(db_session, SCOPE_CASHFLOW, period_from=date(2026, 3, 1))
    january = await build_scope(db_session, SCOPE_CASHFLOW, period_from=date(2026, 1, 1))
    undated = await build_scope(db_session, SCOPE_CASHFLOW)

    assert march.scope.account_names == ("Current",)
    assert january.scope.account_names == ("Current", "Old current")
    assert undated.scope.account_names == ("Current", "Old current")
    # The day after the closing day is the first period that leaves it out.
    after = await build_scope(db_session, SCOPE_CASHFLOW, period_from=date(2026, 2, 1))
    on = await build_scope(db_session, SCOPE_CASHFLOW, period_from=CLOSED_ON)
    assert after.scope.account_names == ("Current",)
    assert on.scope.account_names == ("Current", "Old current")


async def test_what_the_scope_counts_does_not_move_with_the_names(db_session: AsyncSession) -> None:
    """The March scope, asked of January (a comparison window), still counts the closed account."""
    await _ledger(db_session)
    march = await build_scope(db_session, SCOPE_CASHFLOW, period_from=date(2026, 3, 1))
    undated = await build_scope(db_session, SCOPE_CASHFLOW)
    assert march.scope.account_ids == undated.scope.account_ids
    assert "acc_closed" in (march.scope.account_ids or ())

    january = [Transaction.booking_date >= date(2026, 1, 1), Transaction.booking_date <= CLOSED_ON]
    counted = await db_session.scalar(
        select(func.count(Transaction.id))
        .select_from(Transaction)
        .join(Account, Account.id == Transaction.account_id)
        .where(*march.conditions, *january)
    )
    assert counted == 2


_TREND = {
    "key": "income_vs_expense_trend",
    "dimensions": ["month"],
    "metrics": ["income", "expense"],
    "filters": {"exclude_internal": True},
}


def _preview(
    from_date: date,
    to_date: date,
    datasource: dict[str, Any] = _TREND,
    compare: bool | None = None,
) -> dict[str, Any]:
    config: dict[str, Any] = {
        "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
        "widgets": [{"id": "w1", "type": "table", "datasource": datasource}],
    }
    if compare is not None:
        config["compare"] = compare
    return {
        "from_date": from_date.isoformat(),
        "to_date": to_date.isoformat(),
        "locale": "en",
        "runtime_filters": {},
        "config_json": config,
    }


async def test_the_report_names_what_its_own_period_covers(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def _not_set_up(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _not_set_up)
    await _ledger(db_session)

    names = {}
    for label, window in (
        ("march", (date(2026, 3, 1), date(2026, 3, 31))),
        ("january", (date(2026, 1, 1), date(2026, 1, 31))),
    ):
        resp = await client.post("/api/v1/reports/preview", json=_preview(*window))
        assert resp.status_code == 200, resp.text
        names[label] = resp.json()["resolved_widgets"][0]["question"]["scope"]["account_names"]

    assert names == {"march": ["Current"], "january": ["Current", "Old current"]}


FEBRUARY = (date(2026, 2, 1), date(2026, 2, 28))
MARCH = (date(2026, 3, 1), date(2026, 3, 31))
BOTH = ["Current", "Old current"]
_PL = {"key": "profit_loss", "dimensions": ["line"], "metrics": ["amount", "previous"], "filters": {}}
_STATEMENT = {**_PL, "key": "cashflow_statement"}


@pytest.mark.parametrize(
    ("datasource", "window", "compare", "named"),
    [
        # The default comparison reads January beside February, the closed account's row with it.
        (_PL, FEBRUARY, None, BOTH),
        (_STATEMENT, FEBRUARY, None, BOTH),
        # A comparison window after the closing day (April's is March, March's is February: the
        # previous calendar month, #2752), or none at all, reads no row of it.
        (_STATEMENT, (date(2026, 4, 1), date(2026, 4, 30)), None, ["Current"]),
        (_STATEMENT, MARCH, None, ["Current"]),
        ({**_PL, "filters": {"compare_to": "none"}}, FEBRUARY, None, ["Current"]),
        (_PL, FEBRUARY, False, ["Current"]),
        # Age of money walks every row ever booked, whatever the window it prints (two months, so
        # the block keeps its own start instead of widening to twelve).
        (
            {"key": "age_of_money", "dimensions": ["month"], "metrics": ["age_days"], "filters": {}},
            (date(2026, 3, 1), date(2026, 4, 30)),
            None,
            BOTH,
        ),
    ],
)
async def test_the_names_reach_back_as_far_as_the_block_reads(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    datasource: dict[str, Any],
    window: tuple[date, date],
    compare: bool | None,
    named: list[str],
) -> None:
    """A cover that names fewer accounts than a figure under it counts is the worse failure: the
    comparison column of a February P&L holds the closed account's January row."""

    async def _not_set_up(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _not_set_up)
    await _ledger(db_session)
    # A first datum before January, so the comparison window opens (her 26.3, third clause).
    db_session.add(Transaction(id="t_dec_open", account_id="acc_open", booking_date=date(2025, 12, 5),
                               value_date=date(2025, 12, 5), amount=-1.0, currency="EUR",
                               counterparty_name="Shop"))
    await db_session.commit()

    resp = await client.post("/api/v1/reports/preview", json=_preview(*window, datasource, compare))
    assert resp.status_code == 200, resp.text
    widget = resp.json()["resolved_widgets"][0]
    assert widget["question"]["scope"]["account_names"] == named
    if datasource is _PL and compare is None:
        expenses = next(row for row in widget["dataset"] if row["label"] == "Total expenses")
        assert expenses["previous"] == pytest.approx(20.0)
