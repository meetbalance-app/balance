from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import exact_figures
from app.services.safe_to_spend import build_safe_to_spend_in_base
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency
from tests.recurring_stub import figures

_TODAY = date(2026, 6, 20)


def _m(amount: str, base: str):
    return exact_figures.read(amount, base)


@pytest.mark.parametrize("base", ["EUR", "USD"])
def test_build_safe_to_spend_basic(base):
    res = build_safe_to_spend_in_base(
        base=base, buffer=_m("3000", base), upcoming_bills=_m("800", base), remaining_days=10,
        monthly_burn=_m("2000", base), card_balances_due=_m("0", base),
    )
    assert res.safe_to_spend == _m("2200", base)
    assert res.per_day == _m("220", base)
    assert res.runway_months == 1.5


@pytest.mark.parametrize("base", ["EUR", "USD"])
def test_build_safe_to_spend_negative_and_zero_burn(base):
    res = build_safe_to_spend_in_base(
        base=base, buffer=_m("500", base), upcoming_bills=_m("900", base), remaining_days=10,
        monthly_burn=_m("0", base), card_balances_due=_m("0", base),
    )
    assert res.safe_to_spend == _m("-400", base)
    assert res.per_day == _m("0", base)  # not positive → no per-day figure
    assert res.runway_months is None  # burn 0 → undefined runway


def _pin_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.api.v1.endpoints.dashboard.today_local", lambda: _TODAY)
    monkeypatch.setattr(
        "app.api.v1.endpoints._dashboard_helpers.today_local", lambda: _TODAY
    )


async def _seed(db_session: AsyncSession) -> None:
    db_session.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db_session.add_all(
        [
            Account(
                id="acc_pay",
                iban="NL91PAY0000000001",
                name="Checking",
                balance=3000.0,
                currency="EUR",
                is_active=True,
                is_manual=False,
                is_own_account=True,
            ),
            Account(
                id="acc_sav",
                iban="NL91SAV0000000001",
                name="Savings",
                balance=10000.0,
                currency="EUR",
                is_active=True,
                is_manual=True,
                manual_account_kind="savings",
                is_own_account=True,
            ),
        ]
    )
    await db_session.flush()

    # Six complete prior months of -2000 expenses → robust burn 2000. The first is booked on its
    # 1st, so the ledger saw all six whole (#1622).
    months = [
        date(2025, 12, 1),
        date(2026, 1, 10),
        date(2026, 2, 10),
        date(2026, 3, 10),
        date(2026, 4, 10),
        date(2026, 5, 10),
    ]
    db_session.add_all(
        [
            Transaction(
                id=f"burn_{i}",
                account_id="acc_pay",
                booking_date=d,
                value_date=d,
                amount=-2000.0,
                currency="EUR",
                is_internal_transfer=False,
            )
            for i, d in enumerate(months)
        ]
    )
    await db_session.commit()


@pytest.mark.asyncio
async def test_safe_to_spend_endpoint(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    base_currency: BaseCurrency,
) -> None:
    _pin_today(monkeypatch)
    await _seed(db_session)

    async def _fake_recurring(_session, *, reference=None, lookback_days=400, loan_payments=False):  # noqa: ANN001
        # A hand-built stub drifts from the dataclass it stands in for — this one did, and the
        # endpoint 500'd on a field the stub had never heard of. It carries every field the caller
        # reads, `unconvertible_currency` included: None, because this bill is in the base.
        return [
            SimpleNamespace(
                key_kind="name",
                key_value="rent",
                label="Rent",
                figures=figures(800.0, base=base_currency),
                cadence="monthly",
                last_date=date(2026, 5, 25),
                next_expected_date=date(2026, 6, 25),
                usual_day=25,
                parts=(),
                as_one=None,
                ranked=False,
                every_days=None,
                paid_through=None,
                new_price_run=False,
                pays_a_loan=False,
                payment_in_doubt=None,
                duplicate=None,
                account_id=None,
                category_id=None,
                unconvertible_currency=None,
                is_active=True,
            )
        ]

    monkeypatch.setattr(
        "app.services.recurring_expenses.detect_recurring_expenses", _fake_recurring
    )

    resp = await client.get("/api/v1/dashboard/safe-to-spend")
    assert resp.status_code == 200, resp.text
    data = resp.json()

    # The accounts and the burn are in euros, converted once into the base; the stub's bill is a
    # figure of the base already.
    buffer, burn = base_currency.of(3000.0), base_currency.of(2000.0)
    assert data["base_currency"] == base_currency.code
    assert data["buffer"] == buffer  # savings excluded
    assert data["upcoming_bills"] == 800.0
    assert data["safe_to_spend"] == buffer - 800.0
    assert data["remaining_days"] == 11  # June 20..30 inclusive
    assert data["per_day"] == round((buffer - 800.0) / 11, 2)
    assert data["monthly_burn"] == burn
    assert data["runway_months"] == pytest.approx(1.5)
    assert len(data["bills"]) == 1
    assert data["bills"][0]["label"] == "Rent"
