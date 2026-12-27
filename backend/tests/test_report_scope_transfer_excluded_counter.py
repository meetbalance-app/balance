"""Her G9: a transfer stays a transfer when the report filter unticks its counter-account.

G8 says a transfer between own accounts is neither income nor expense; G9 repeats G8 with the
savings account unticked, because that leaves the current-account leg VISIBLE while hiding the leg
that proves it is a transfer. A scope deciding "transfer or not" on the accounts the reader kept,
rather than on the matched pair, would print the monthly savings order as EUR 400 of spending
under a stamp that says transfers are excluded — the quietest wrong number a filter can produce.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.models.category import Category
from app.models.transaction import Transaction

pytestmark = pytest.mark.asyncio

FROM_DATE = date(2026, 3, 1)
TO_DATE = date(2026, 3, 31)
DAY = date(2026, 3, 14)

CURRENT_IBAN = "NL90ABNA0123456750"
SAVINGS_IBAN = "NL22RABO0987654330"

SALARY = 3_000.00
GROCERIES = 120.00
INTEREST = 5.00  # on the savings account: the row that proves the filter reached the figure
SAVINGS_ORDER = 400.00  # the monthly transfer from current to savings, both legs flagged

# The figures, written down so a reader can check them without reading the assertions.
INCOME_BOTH_ACCOUNTS = SALARY + INTEREST  # 3005.00 — the order is on neither side
INCOME_WITHOUT_SAVINGS = SALARY  # 3000.00 — the interest left with its account
EXPENSE = GROCERIES  # 120.00 in both states, never GROCERIES + SAVINGS_ORDER


async def _seed(db: AsyncSession) -> None:
    """Two payment accounts, one ordinary row on each side, one matched transfer between them.

    THE PAIR FLAG IS THE ONLY CLAUSE HOLDING THE TRANSFER OUT, deliberately. The cashflow scope
    also drops a transfer through two safety nets — the own-counterparty clause and the
    excluded-category net — and `test_report_scope` measures each of those on its own. A leg that
    carried the savings IBAN, or sat in a category excluded from cashflow, would keep this file
    green with the pair check gone. So both legs carry no counterparty IBAN and no category: the
    matcher's name-fallback shape ("some providers do not send a counterparty IBAN, but do send an
    account name that matches an own account"), flagged and cross-linked exactly as it leaves them.
    """
    current = Account(
        id="acc_g9_current",
        iban=CURRENT_IBAN,
        name="Current",
        balance=1_000.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
        is_own_account=True,
    )
    savings = Account(
        id="acc_g9_savings",
        iban=SAVINGS_IBAN,
        name="Savings",
        balance=5_000.0,
        currency="EUR",
        is_active=True,
        is_manual=False,
        is_own_account=True,
    )
    salary = Category(id="cat_g9_salary", name="Salary", is_excluded_from_cashflow=False)
    groceries = Category(id="cat_g9_groceries", name="Groceries", is_excluded_from_cashflow=False)
    db.add_all([current, savings, salary, groceries])
    await db.flush()

    def _txn(
        txn_id: str,
        account_id: str,
        amount: float,
        *,
        category_id: str | None,
        counterparty_name: str,
        day: date = DAY,
        is_internal_transfer: bool = False,
    ) -> Transaction:
        return Transaction(
            id=txn_id,
            account_id=account_id,
            booking_date=day,
            value_date=day,
            amount=amount,
            currency="EUR",
            counterparty_name=counterparty_name,
            counterparty_iban=None,
            description="Row",
            category_id=category_id,
            is_internal_transfer=is_internal_transfer,
            is_manual_override=False,
        )

    order_out = _txn(
        "txn_g9_order_out",
        current.id,
        -SAVINGS_ORDER,
        category_id=None,
        counterparty_name="Savings",
        day=FROM_DATE,
        is_internal_transfer=True,
    )
    order_in = _txn(
        "txn_g9_order_in",
        savings.id,
        SAVINGS_ORDER,
        category_id=None,
        counterparty_name="Current",
        day=FROM_DATE,
        is_internal_transfer=True,
    )
    db.add_all(
        [
            _txn(
                "txn_g9_salary",
                current.id,
                SALARY,
                category_id=salary.id,
                counterparty_name="Employer",
            ),
            _txn(
                "txn_g9_groceries",
                current.id,
                -GROCERIES,
                category_id=groceries.id,
                counterparty_name="Grocer",
            ),
            # ON THE SAVINGS ACCOUNT AND NOT A TRANSFER: the one figure the filter is allowed to
            # move. Without it, a filter that was silently ignored would pass every G9 line below.
            _txn(
                "txn_g9_interest", savings.id, INTEREST, category_id=None, counterparty_name="Bank"
            ),
            order_out,
            order_in,
        ]
    )
    await db.flush()
    order_out.matched_transfer_id = order_in.id
    order_in.matched_transfer_id = order_out.id
    await db.commit()


async def _no_setup(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _always_not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _always_not_setup)


def _preview_body(
    key: str,
    dimensions: list[str],
    metrics: list[str],
    *,
    exclude_account_ids: list[str] | None = None,
) -> dict[str, Any]:
    config: dict[str, Any] = {
        "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 12, "h": 4}],
        "widgets": [
            {
                "id": "w1",
                "type": "table",
                "datasource": {
                    "key": key,
                    "dimensions": dimensions,
                    "metrics": metrics,
                    "filters": {"exclude_internal": True},
                },
            }
        ],
    }
    if exclude_account_ids is not None:
        # The report filter (her section 23) lives on the config, where the planner reads it.
        config["filters"] = {"exclude_account_ids": exclude_account_ids}
    return {
        "from_date": FROM_DATE.isoformat(),
        "to_date": TO_DATE.isoformat(),
        "locale": "en",
        "runtime_filters": {},
        "config_json": config,
    }


async def _resolved(client: AsyncClient, body: dict[str, Any]) -> dict[str, Any]:
    response = await client.post("/api/v1/reports/preview", json=body)
    assert response.status_code == 200, response.text
    widget: dict[str, Any] = response.json()["resolved_widgets"][0]
    return widget


def _income_and_expense(dataset: list[dict[str, Any]]) -> tuple[float, float]:
    return (
        sum(float(row["income"] or 0.0) for row in dataset),
        sum(float(row["expense"] or 0.0) for row in dataset),
    )


async def test_the_monthly_savings_order_stays_a_transfer_when_savings_is_unticked(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """G8 with both accounts in, then G8 again with the savings account unticked — her G9.

    Between the two, exactly one figure may move: the interest on the savings account leaves the
    income total, which is what proves the filter reached the figure at all. The expense total may
    not move by a cent: the current-account leg of the order is still a transfer, even though the
    leg that proves it now sits on an account the report no longer reads.
    """
    await _no_setup(monkeypatch)
    await _seed(db_session)
    trend = ("income_vs_expense_trend", ["month"], ["income", "expense"])

    both = await _resolved(client, _preview_body(*trend))
    income, expense = _income_and_expense(both["dataset"])
    assert abs(income - INCOME_BOTH_ACCOUNTS) < MONEY_EPSILON, (
        f"with both accounts in, income is {income:.2f}, not {INCOME_BOTH_ACCOUNTS:.2f}"
    )
    assert abs(expense - EXPENSE) < MONEY_EPSILON, (
        f"with both accounts in, the expense total is {expense:.2f}, not {EXPENSE:.2f}: "
        f"the {SAVINGS_ORDER:.2f} savings order counted as spending (G8)"
    )

    unticked = await _resolved(
        client, _preview_body(*trend, exclude_account_ids=["acc_g9_savings"])
    )
    # THE FIGURE WAS DRAWN. An empty block would satisfy every "not counted" line below.
    assert unticked["empty_reason"] is None
    assert unticked["total_rows"] == 1
    income, expense = _income_and_expense(unticked["dataset"])
    # THE FILTER REACHED THE FIGURE: the interest left with its account.
    assert abs(income - INCOME_WITHOUT_SAVINGS) < MONEY_EPSILON, (
        f"with Savings unticked, income is {income:.2f}, not {INCOME_WITHOUT_SAVINGS:.2f}: "
        "the filter did not reach the figure, so nothing below measures G9"
    )
    # AND THE ORDER STAYED A TRANSFER (G9).
    assert abs(expense - EXPENSE) < MONEY_EPSILON, (
        f"with Savings unticked, the expense total is {expense:.2f}, not {EXPENSE:.2f}: "
        f"the {SAVINGS_ORDER:.2f} savings order counted as spending of the current account"
    )
    assert abs(float(unticked["question"]["totals"]["expense"]) - EXPENSE) < MONEY_EPSILON

    # AND THE STAMP SAYS SO: transfers out, savings out, current the only account read.
    scope = unticked["question"]["scope"]
    assert scope["excludes_internal_transfers"] is True
    assert scope["restricts_accounts"] is True
    assert scope["excluded_account_ids"] == ["acc_g9_savings"]
    assert scope["account_ids"] == ["acc_g9_current"]
    assert scope["account_names"] == ["Current"]


async def test_the_top_categories_figure_grows_no_bar_for_the_order_when_savings_is_unticked(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same rule on the figure that draws spending as bars.

    An unfiled savings order that slipped through would be drawn as an `Uncategorized` bar of
    400.00 — the largest on the sheet, above the one real purchase. Asserted as the list of bars
    rather than a total, so the bar the sheet would grow is named.
    """
    await _no_setup(monkeypatch)
    await _seed(db_session)

    resolved = await _resolved(
        client,
        _preview_body(
            "top_categories_by_spend",
            ["category"],
            ["expense", "transaction_count"],
            exclude_account_ids=["acc_g9_savings"],
        ),
    )
    bars = [str(row["category"]) for row in resolved["dataset"]]
    assert bars == ["Groceries"], (
        f"with Savings unticked the sheet draws {bars}: the savings order became a bar"
    )
    assert abs(float(resolved["dataset"][0]["expense"]) - GROCERIES) < MONEY_EPSILON
    assert int(resolved["dataset"][0]["transaction_count"]) == 1
    scope = resolved["question"]["scope"]
    assert scope["excludes_internal_transfers"] is True
    assert scope["excluded_account_ids"] == ["acc_g9_savings"]
