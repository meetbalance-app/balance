"""Three endpoints in exact money, with EUR and with USD as the base (#1849, ADR-0045).

The categories, investments and reports endpoints still decided on floats: the income picker added
each category's amounts as floats and across currencies one to one, the investments endpoint took
a valuation for the holding's figure when the two lay within half a cent of each other, and the
report drilldown rounded every booking to two decimals. Each now reads the whole-minor-unit twins
#1847 keeps beside the money columns.

PARITY: on figures on the grid of a two- or zero-decimal currency, each answer is the one the float
code gave, on both bases. WHERE IT MOVES, each case below says so: a net of float noise, a net
across currencies, and a third decimal (the Kuwaiti dinar has three). The one-budget-per-branch rule
stays the board's own condition on purpose (a budget under half a cent is still one).
"""
from __future__ import annotations

from datetime import datetime, time, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.investment import Investment
from app.models.investment_snapshot import InvestmentSnapshot
from app.models.transaction import Transaction
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

pytestmark = pytest.mark.asyncio


async def _account(db: AsyncSession, currency: str) -> None:
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add(
        Account(
            id="acc_parity", iban="NL00PARI0000000001", name="Parity", balance=0.0,
            currency=currency, is_active=True, is_manual=False, is_own_account=True,
        )
    )
    await db.flush()


# -- The income picker: GET /categories/income-active ---------------------------------------------

#: (category, amount, currency or None for the base). Every category is of the income kind.
_INCOME_ROWS = (
    # PARITY: one currency, a clear sign either way.
    ("cat_pa_salary", 2500.00, None),
    ("cat_pa_salary", -100.00, None),
    ("cat_pa_side", 0.01, None),
    ("cat_pa_back", 50.00, None),
    ("cat_pa_back", -50.01, None),
    # PARITY: a currency without a quote needs none while its totals agree on a sign.
    ("cat_pa_nok_in", 500.00, "NOK"),
    ("cat_pa_nok_back", 10.00, "NOK"),
    ("cat_pa_nok_back", -500.00, "NOK"),
    # MOVES: float noise. 0.1 + 0.2 - 0.3 is 5.55e-17 as floats, above zero; the net is zero.
    ("cat_pa_noise", 0.10, None),
    ("cat_pa_noise", 0.20, None),
    ("cat_pa_noise", -0.30, None),
    # MOVES: across currencies. 100 dollars are 80 euros: the net is 80 - 85 = -5 euros (-6.25
    # dollars), where the float code added 100 - 85 = +15 one to one.
    ("cat_pa_mixed_down", 100.00, "USD"),
    ("cat_pa_mixed_down", -85.00, "EUR"),
    # And the other way: 90 euros less 100 dollars is +10 euros, where one to one said -10.
    ("cat_pa_mixed_up", 90.00, "EUR"),
    ("cat_pa_mixed_up", -100.00, "USD"),
)
_INCOME_CATEGORIES = sorted({category for category, _, _ in _INCOME_ROWS})


async def _seed_income(db: AsyncSession, base: str) -> None:
    await _account(db, base)
    db.add_all(
        Category(id=cid, name=cid, color="#5f8068", icon="tag", parent_id="cat_income")
        for cid in _INCOME_CATEGORIES
    )
    day = today_local() - timedelta(days=20)
    db.add_all(
        Transaction(
            id=f"t_pa_{n}", account_id="acc_parity", booking_date=day, value_date=day,
            amount=amount, currency=currency or base, category_id=category,
            is_internal_transfer=False,
        )
        for n, (category, amount, currency) in enumerate(_INCOME_ROWS)
    )
    await db.commit()


async def _income_active(client: AsyncClient) -> set[str]:
    resp = await client.get("/api/v1/categories/income-active?months=12")
    assert resp.status_code == 200, resp.text
    return {c["id"] for c in resp.json()} & set(_INCOME_CATEGORIES)


async def test_the_income_picker_is_the_float_answer_on_one_currency(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed_income(db_session, base_currency.code)
    offered = await _income_active(client)
    # What the float code offered: net above zero in one currency.
    assert offered & {"cat_pa_salary", "cat_pa_side", "cat_pa_back"} == {"cat_pa_salary", "cat_pa_side"}
    assert offered & {"cat_pa_nok_in", "cat_pa_nok_back"} == {"cat_pa_nok_in"}


async def test_a_net_of_float_noise_is_zero_and_not_income(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed_income(db_session, base_currency.code)
    assert 0.10 + 0.20 - 0.30 > 0, "the float sum the old code decided on"
    assert "cat_pa_noise" not in await _income_active(client)


async def test_a_net_across_currencies_is_weighed_in_the_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed_income(db_session, base_currency.code)
    offered = await _income_active(client)
    assert "cat_pa_mixed_down" not in offered
    assert "cat_pa_mixed_up" in offered


async def test_a_net_the_ledger_cannot_weigh_is_still_offered(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """Totals of both signs, one in a currency without a quote: the kind says income and money came
    in, so a missing rate does not hide it from the picker."""
    await _seed_income(db_session, base_currency.code)
    db_session.add(Category(id="cat_pa_nok_mixed", name="nok mixed", color="#5f8068", icon="tag",
                            parent_id="cat_income"))
    day = today_local() - timedelta(days=20)
    db_session.add_all([
        Transaction(id="t_pa_nm_1", account_id="acc_parity", booking_date=day, value_date=day,
                    amount=500.0, currency="NOK", category_id="cat_pa_nok_mixed",
                    is_internal_transfer=False),
        Transaction(id="t_pa_nm_2", account_id="acc_parity", booking_date=day, value_date=day,
                    amount=-10.0, currency=base_currency.code, category_id="cat_pa_nok_mixed",
                    is_internal_transfer=False),
    ])
    await db_session.commit()
    resp = await client.get("/api/v1/categories/income-active?months=12")
    assert "cat_pa_nok_mixed" in {c["id"] for c in resp.json()}


# -- One budget per branch: the budget read on the base's grid ------------------------------------


async def test_one_budget_per_branch_is_the_float_answer_on_the_grid(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    parent = await client.post("/api/v1/categories", json={"name": "Home", "monthly_budget": 400.0})
    assert parent.status_code == 201, parent.text
    refused = await client.post(
        "/api/v1/categories",
        json={"name": "Rent", "monthly_budget": 100.0, "parent_id": parent.json()["id"]},
    )
    assert refused.status_code == 422, refused.text
    child = await client.post(
        "/api/v1/categories", json={"name": "Garden", "parent_id": parent.json()["id"]}
    )
    assert child.status_code == 201, child.text
    raised = await client.patch(f"/api/v1/categories/{child.json()['id']}", json={"monthly_budget": 0.01})
    assert raised.status_code == 422, raised.text


async def test_a_budget_under_half_a_cent_is_a_budget_where_the_board_says_so(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """PARITY, on purpose. The board picks its envelopes by the stored figure above zero
    (`ensure_month_envelopes`, `board_categories`) and leaves out a budgeted child under a budgeted
    parent (`_without_budgeted_descendants`), so the branch rule asks the board's question. Read
    on the grid instead (0.004 is 0.00), a parent of 0.004 took a child of 100.00, and the board
    then left the child and its 100.00 out of every total."""
    parent = await client.post("/api/v1/categories", json={"name": "Home", "monthly_budget": 0.004})
    assert parent.status_code == 201, parent.text
    child = await client.post(
        "/api/v1/categories",
        json={"name": "Rent", "monthly_budget": 100.0, "parent_id": parent.json()["id"]},
    )
    assert child.status_code == 422, child.text


async def test_a_parent_given_a_budget_under_half_a_cent_over_a_budgeted_child_is_refused(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """PARITY, the same rule from above (see the test before this one)."""
    group = await client.post("/api/v1/categories", json={"name": "Garden"})
    assert group.status_code == 201, group.text
    hedge = await client.post(
        "/api/v1/categories",
        json={"name": "Hedge", "monthly_budget": 50.0, "parent_id": group.json()["id"]},
    )
    assert hedge.status_code == 201, hedge.text
    raised = await client.patch(f"/api/v1/categories/{group.json()['id']}", json={"monthly_budget": 0.004})
    assert raised.status_code == 422, raised.text


# -- Investments: which valuation the holding's figure came from ----------------------------------


async def _holding(db: AsyncSession, currency: str, figure: float, newest: float) -> None:
    """A holding whose figure was stated today by hand, a valuation from yesterday, and an older one.

    The by-value branch of `_carries_the_figure`: yesterday's row is older than the figure's date,
    so it carried the figure only when it holds the same amount (a promotion before #1409 stamped
    the day it was written)."""
    today = today_local()
    db.add(
        Investment(
            id="inv_pa", name="Holding", kind="etf", current_value=figure, currency=currency,
            is_active=True, last_valued=datetime.combine(today, time(12)),
        )
    )
    await db.flush()
    db.add_all([
        InvestmentSnapshot(id="snap_pa_old", investment_id="inv_pa", value_eur=1.0,
                           snapshot_date=today - timedelta(days=2), source="manual"),
        InvestmentSnapshot(id="snap_pa_new", investment_id="inv_pa", value_eur=newest,
                           snapshot_date=today - timedelta(days=1), source="manual"),
    ])
    await db.commit()


async def _figure_after_deleting_the_newest(client: AsyncClient) -> float:
    resp = await client.delete("/api/v1/investments/inv_pa/snapshots/snap_pa_new")
    assert resp.status_code == 204, resp.text
    holdings = (await client.get("/api/v1/investments")).json()
    return next(h["current_value"] for h in holdings if h["id"] == "inv_pa")


@pytest.mark.parametrize(
    ("currency", "figure", "newest", "carried"),
    [
        # PARITY: the same amount carried the figure; a cent apart did not (half a cent either way).
        ("BASE", 10.00, 10.00, True),
        ("BASE", 10.01, 10.00, False),
        ("JPY", 1000.0, 1000.0, True),
        ("JPY", 1001.0, 1000.0, False),
    ],
)
async def test_the_figure_came_from_the_valuation_holding_the_same_amount(
    client: AsyncClient,
    db_session: AsyncSession,
    base_currency: BaseCurrency,
    currency: str,
    figure: float,
    newest: float,
    carried: bool,
) -> None:
    await _holding(db_session, base_currency.code if currency == "BASE" else currency, figure, newest)
    # Carried: the older valuation that remains takes its place. Not: the figure keeps its own date.
    assert await _figure_after_deleting_the_newest(client) == (1.0 if carried else figure)


async def test_a_dinar_a_fils_apart_is_another_amount(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """MOVES. 1.235 and 1.234 dinars lie within half a cent of each other, so the float compare took
    yesterday's 1.234 for the source of today's 1.235 and put the older 1.000 in its place."""
    await _holding(db_session, "KWD", 1.235, 1.234)
    assert await _figure_after_deleting_the_newest(client) == 1.235


# -- The report drilldown: each booking as its twin holds it --------------------------------------


async def _drilldown(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> dict[str, float]:
    async def _not_setup(_db: AsyncSession) -> bool:
        return False

    monkeypatch.setattr("app.services.auth_service.is_setup_complete", _not_setup)
    today = today_local()
    resp = await client.post(
        "/api/v1/reports/drilldown",
        json={
            "datasource_key": "cashflow_by_category",
            "widget_id": "w1",
            "dimensions": ["category"],
            "from_date": (today - timedelta(days=40)).isoformat(),
            "to_date": today.isoformat(),
            "runtime_filters": {"exclude_internal": True},
            "datasource_filters": {},
            "selected_row": {"category_id": "cat_pa_drill"},
            "limit": 50,
        },
    )
    assert resp.status_code == 200, resp.text
    return {row["id"]: row["amount"] for row in resp.json()["rows"]}


_DRILL_ROWS = (
    ("t_pa_d_base", -12.34, None),
    ("t_pa_d_usd", -45.67, "USD"),
    ("t_pa_d_eur", 0.3, "EUR"),
    ("t_pa_d_jpy", -1234.0, "JPY"),
    # A code that names no currency, as an import kept one before #1886: read at a hundredth.
    ("t_pa_d_sign", -5.5, "€"),
    ("t_pa_d_kwd", -1.234, "KWD"),
)


async def _seed_drilldown(db: AsyncSession, base: str) -> None:
    await _account(db, base)
    db.add(Category(id="cat_pa_drill", name="Drill", color="#71717a", icon="tag"))
    day = today_local() - timedelta(days=5)
    db.add_all(
        Transaction(
            id=txn_id, account_id="acc_parity", booking_date=day, value_date=day, amount=amount,
            currency=currency or base, category_id="cat_pa_drill", is_internal_transfer=False,
        )
        for txn_id, amount, currency in _DRILL_ROWS
    )
    await db.commit()


async def test_the_drilldown_sends_each_booking_as_the_float_code_did_to_the_cent(
    client: AsyncClient,
    db_session: AsyncSession,
    base_currency: BaseCurrency,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _seed_drilldown(db_session, base_currency.code)
    amounts = await _drilldown(client, monkeypatch)
    for txn_id, amount, _currency in _DRILL_ROWS[:-1]:
        assert amounts[txn_id] == round(amount, 2), txn_id


async def test_the_drilldown_keeps_a_dinars_third_decimal(
    client: AsyncClient,
    db_session: AsyncSession,
    base_currency: BaseCurrency,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """MOVES. `round(x, 2)` cut 1.234 dinars to 1.23: the third decimal is a fils, not noise."""
    await _seed_drilldown(db_session, base_currency.code)
    amounts = await _drilldown(client, monkeypatch)
    assert Decimal(repr(amounts["t_pa_d_kwd"])) == Decimal("-1.234")
