"""Every answer with a base amount names its base, and the `_eur` names become `_base` (#1850).

ADR-0045 decision 6 and the owner's choice 3 on plan #1811 (30 September 2026): an answer that
carries a figure in the installation's base currency says which in `base_currency`; the nine
fields named after the euro are renamed `_base` (the investment snapshot's `value_eur`, which is
in the holding's own currency, becomes `value`), and each old name is still sent beside the new
one for one release, with the same value. The OpenAPI snapshot names both, the old one deprecated
with its end. And the phone shortcuts' figures stay JSON numbers (plan #1811, choice 2).

Measured before the change: no answer below carried `base_currency`, the snapshot held neither
`base_currency` on them nor a `_base` name, and the Safe-to-spend answer said `currency: "EUR"` on
a dollar installation.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.crypto_wallet import CryptoWallet
from app.models.exchange_rate import ExchangeRate
from app.models.investment import Investment
from app.models.transaction import Transaction
from app.schemas.base_currency import EUR_NAMES_SENT_UNTIL
from app.services import budget_envelopes
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

pytestmark = pytest.mark.asyncio

SNAPSHOT = Path(__file__).resolve().parents[1] / "openapi.snapshot.json"

#: Schema → (old name → new name): the nine renamed fields.
RENAMED: dict[str, dict[str, str]] = {
    "CurrencyExposure": {"balance_eur": "balance_base"},
    "ReconciliationOrphan": {"amount_eur": "amount_base"},
    "InternalTransferReconciliation": {"residual_eur": "residual_base"},
    "CryptoWalletRead": {"balance_eur": "balance_base"},
    "TransactionSummary": {"total_abs_eur": "total_abs_base", "net_eur": "net_base"},
    "InvestmentSnapshotRead": {"value_eur": "value"},
    "InvestmentSnapshotCreate": {"value_eur": "value"},
    "InvestmentSnapshotUpdate": {"value_eur": "value"},
}
#: The answers that carry a base amount and name the base.
NAMES_THE_BASE = (
    "DashboardSummary",
    "SafeToSpend",
    "BudgetEnvelopeBoard",
    "TransactionSummary",
    "CurrencyExposure",
    "InternalTransferReconciliation",
    "CryptoWalletRead",
    # Their totals became `Money` with #1850, and a total in no named currency is no total.
    "ManualAssetSummary",
    "EnvelopeClosePreview",
    # The dashboard board's answers (#1849, #1850): a list names it on each item.
    "CashflowPoint",
    "NetWorthPoint",
    "DailySpendResponse",
    "CategoryBreakdownResponse",
    "RecurringExpense",
    "RecurringIncome",
    "MonthForecast",
    # Net worth over time, the trends and the annual report, in `Money` of the base with #1849.
    "AnnualReport",
    "CategoryTrendMonth",
    "CategoryTrendMultiItem",
    "DashboardInsight",
    "IncomeSource",
    "NetWorthHistoryPoint",
    "SavingsGoal",
    # The budgets' answers and the accounts' totals, in `Money` of the base with #1849.
    "AutoAssignPreview",
    "AutoAssignResult",
    "BudgetEnvelopeRead",
    "EnvelopeCloseMonthResult",
    "EnvelopeMoveResult",
    "EnvelopeMovementRead",
    "EnvelopeReopenMonthResult",
    "EnvelopeTrendMonthRead",
    "AccountsSummary",
    "AccountFlows",
    # The Insights page and its years table, in `Money` of the base with #1849.
    "InsightsMonth",
    "InsightsYears",
    # An alert names the base on the kinds that carry money (#1849, #1850).
    "Alert",
)


def _schemas() -> dict[str, Any]:
    return json.loads(SNAPSHOT.read_text(encoding="utf-8"))["components"]["schemas"]


def _schema(schemas: dict[str, Any], name: str) -> dict[str, Any]:
    """A schema by name, or its response half where FastAPI split it into -Input and -Output."""
    return schemas.get(name) or schemas[f"{name}-Output"]


async def test_the_snapshot_names_base_currency_on_every_answer_with_a_base_amount() -> None:
    schemas = _schemas()
    missing = [name for name in NAMES_THE_BASE if "base_currency" not in _schema(schemas, name)["properties"]]
    assert missing == []


async def test_the_snapshot_names_each_renamed_field_and_its_old_name_with_its_end() -> None:
    schemas = _schemas()
    for name, renames in RENAMED.items():
        properties = _schema(schemas, name)["properties"]
        for old, new in renames.items():
            assert new in properties, f"{name}.{new}"
            alias = properties.get(old)
            assert alias is not None, f"{name}.{old}"
            assert alias.get("deprecated") is True, f"{name}.{old}"
            assert EUR_NAMES_SENT_UNTIL in alias["description"], f"{name}.{old}"
            assert f"`{new}`" in alias["description"], f"{name}.{old}"


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


async def _ledger(db: AsyncSession, base: str) -> None:
    """An account in the base with a month of bookings and a budget, so every figure is one; the
    dollar's quote is there, as a dollar base needs it (conftest)."""
    today = today_local()
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add(
        Account(
            id="acc_main",
            iban="NL00BANK0000000009",
            name="Checking",
            balance=2500.0,
            currency=base,
            is_active=True,
            is_manual=False,
            is_own_account=True,
        )
    )
    db.add(Category(id="cat_food", name="Food", monthly_budget=300.0))
    await db.flush()
    db.add_all(
        [
            Transaction(
                id="t_salary", account_id="acc_main", booking_date=today.replace(day=1),
                value_date=today.replace(day=1), amount=3000.0, currency=base,
                description="Salary", is_internal_transfer=False,
            ),
            Transaction(
                id="t_food", account_id="acc_main", booking_date=today.replace(day=1),
                value_date=today.replace(day=1), amount=-45.5, currency=base,
                description="Groceries", category_id="cat_food", is_internal_transfer=False,
            ),
        ]
    )
    await db.commit()


async def test_the_phone_shortcuts_get_numbers_and_the_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _ledger(db_session, base_currency.code)
    month = budget_envelopes.normalize_month_key(None)
    allocated = await client.post(
        "/api/v1/budgets/envelopes/allocate",
        json={"month_key": month, "category_id": "cat_food", "amount": 300.0},
    )
    assert allocated.status_code == 200, allocated.text

    safe = (await client.get("/api/v1/dashboard/safe-to-spend")).json()
    summary = (await client.get("/api/v1/dashboard/summary")).json()
    board = (await client.get("/api/v1/budgets/envelopes", params={"month_key": month})).json()

    figures = {
        "safe_to_spend": safe["safe_to_spend"],
        "per_day": safe["per_day"],
        "monthly_burn": safe["monthly_burn"],
        "buffer": safe["buffer"],
        "net_worth": summary["net_worth"],
        "cashflow_month": summary["cashflow_month"],
        "ready_to_assign": board["ready_to_assign"],
    }
    assert {name: _is_number(value) for name, value in figures.items()} == dict.fromkeys(figures, True)
    assert [safe["base_currency"], summary["base_currency"], board["base_currency"]] == [base_currency.code] * 3
    # The Safe-to-spend answer's own `currency` said EUR whatever the base was.
    assert safe["currency"] == base_currency.code


async def test_the_transaction_summary_sends_both_names_and_the_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _ledger(db_session, base_currency.code)
    body = (await client.get("/api/v1/transactions/summary")).json()
    assert body["base_currency"] == base_currency.code
    assert (body["net_eur"], body["total_abs_eur"]) == (body["net_base"], body["total_abs_base"])
    assert _is_number(body["net_base"]) and _is_number(body["total_abs_base"])


async def test_currency_exposure_and_wallets_send_both_names_and_the_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _ledger(db_session, base_currency.code)
    db_session.add(
        CryptoWallet(id="cw_1", label="Cold", blockchain="BTC", address="bc1qexample", balance_eur=1250.0)
    )
    await db_session.commit()

    exposure = (await client.get("/api/v1/dashboard/currency-exposure")).json()
    assert [(row["currency"], row["base_currency"]) for row in exposure] == [(base_currency.code,) * 2]
    assert _is_number(exposure[0]["balance_base"])
    assert exposure[0]["balance_eur"] == exposure[0]["balance_base"]

    wallets = (await client.get("/api/v1/crypto/wallets")).json()
    assert [(w["balance_base"], w["balance_eur"], w["base_currency"]) for w in wallets] == [
        (1250.0, 1250.0, base_currency.code)
    ]


async def test_the_reconciliation_sends_both_names_and_the_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _ledger(db_session, base_currency.code)
    body = (await client.get("/api/v1/dashboard/internal-transfer-reconciliation")).json()
    assert body["base_currency"] == base_currency.code
    assert body["residual_eur"] == body["residual_base"]


async def test_an_investment_snapshot_is_sent_and_taken_under_both_names(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(
        Investment(id="inv_1", name="Fund", kind="etf", current_value=1000.0, currency="USD", is_active=True)
    )
    await db_session.commit()

    new = await client.post(
        "/api/v1/investments/inv_1/snapshots", json={"snapshot_date": "2026-06-01", "value": 1100.0}
    )
    assert new.status_code == 201, new.text
    assert (new.json()["value"], new.json()["value_eur"]) == (1100.0, 1100.0)
    old = await client.post(
        "/api/v1/investments/inv_1/snapshots", json={"snapshot_date": "2026-06-02", "value_eur": 1200.0}
    )
    assert old.status_code == 201, old.text
    assert old.json()["value"] == 1200.0
    patched = await client.patch(
        f"/api/v1/investments/inv_1/snapshots/{old.json()['id']}", json={"value": 1250.0}
    )
    assert patched.status_code == 200, patched.text
    listed = (await client.get("/api/v1/investments/inv_1/snapshots")).json()
    assert [(s["value"], s["value_eur"]) for s in listed] == [(1250.0, 1250.0), (1100.0, 1100.0)]


async def test_the_summary_and_the_exposure_are_in_the_base_they_name(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """Measured on a dollar base with a ledger in dollars, before both sums converted into the base
    (#1849): `net_base` 2363.60 for 2954.50, and `balance_base` 2000.00 for 2500.00, while
    `base_currency` said USD. A strict xfail held the gap until then; this fails if it comes back.
    Mixed currencies on both bases: `test_the_summary_exposure_insights_and_pool_are_in_the_base.py`."""
    from app.models.app_setting import AppSetting

    db_session.add(AppSetting(key="BASE_CURRENCY", value="USD"))
    await _ledger(db_session, "USD")
    summary = (await client.get("/api/v1/transactions/summary")).json()
    exposure = (await client.get("/api/v1/dashboard/currency-exposure")).json()
    assert (summary["net_base"], exposure[0]["balance_base"]) == (
        pytest.approx(2954.5),
        pytest.approx(2500.0),
    )
