"""Auditable-numbers: dashboard.investments_total carries a reconciling FigureTrace.

Encodes the two enforcement invariants for the Investments-widget headline — (1) the trace's steps
reproduce its result (``trace.reconciles()``) and (2) the emitted number equals its trace — plus
multi-currency valuation and the withholding of a currency without a quote. The endpoint-emission
side is covered generically by the traced-figures reconciliation sweep. Exact, in the base (#1849):
every test runs with EUR and with USD as the base.
"""
from decimal import Decimal

import pytest

from app.models.investment import Investment
from app.services.investments_trace import compute_investments_total_in_base
from tests.conftest import BaseCurrency


def _amount(total):
    return None if total is None else total.amount


@pytest.mark.asyncio
async def test_investments_total_trace_reconciles(db_session, base_currency: BaseCurrency):
    db_session.add_all(
        [
            Investment(id="inv_a", name="World ETF", kind="etf", current_value=10000.0, currency="EUR", is_active=True),
            Investment(id="inv_b", name="Bond fund", kind="bond", current_value=2500.0, currency="EUR", is_active=True),
            # Inactive holdings are excluded, matching the widget's is_active filter.
            Investment(id="inv_old", name="Sold", kind="etf", current_value=999.0, currency="EUR", is_active=False),
        ]
    )
    await db_session.commit()

    total, trace = await compute_investments_total_in_base(db_session, base_currency.conversion)

    # 10000 + 2500 euros; inactive excluded.
    assert _amount(total) == Decimal(repr(base_currency.of(12500.0)))
    assert trace.reconciles()  # invariant (1)
    assert trace.result == float(total.amount)  # invariant (2)
    assert trace.currency == base_currency.code
    assert trace.figure_id == "dashboard.investments_total"
    assert trace.spec_version == "investments_total.v1"
    assert [s.op for s in trace.steps] == ["sum_investments_eur"]
    assert trace.flags == []  # clean EUR-only data trips no degraded flag


@pytest.mark.asyncio
async def test_investments_total_trace_multi_currency_and_fx_fallback(
    db_session, base_currency: BaseCurrency
):
    db_session.add_all(
        [
            Investment(id="inv_eur", name="EUR ETF", kind="etf", current_value=1000.0, currency="EUR", is_active=True),
            Investment(id="inv_usd", name="US ETF", kind="etf", current_value=200.0, currency="USD", is_active=True),
            Investment(id="inv_gbp", name="UK ETF", kind="etf", current_value=100.0, currency="GBP", is_active=True),
        ]
    )
    await db_session.commit()

    # USD quoted; GBP has NO quote. It used to answer with GBP folded in at 1:1 — while the widget
    # beside it already refused to do that on its own copy of the same sum, so the card disagreed
    # with itself. Now both withhold.
    total, trace = await compute_investments_total_in_base(db_session, base_currency.conversion)

    assert total is None
    assert trace.result is None
    assert trace.reconciles()
    assert [s.op for s in trace.steps] == ["fx_rate_missing"]
    assert "GBP" in (trace.steps[0].detail or {}).get("currencies", "")


@pytest.mark.asyncio
async def test_investments_total_still_splits_by_currency_when_every_rate_is_there(
    db_session, base_currency: BaseCurrency
):
    """The positive control: the breakdown is untouched where it can be computed."""
    db_session.add_all(
        [
            Investment(id="inv2_eur", name="EUR ETF", kind="etf", current_value=1000.0, currency="EUR", is_active=True),
            Investment(id="inv2_usd", name="US ETF", kind="etf", current_value=200.0, currency="USD", is_active=True),
        ]
    )
    await db_session.commit()

    total, trace = await compute_investments_total_in_base(db_session, base_currency.conversion)

    # Each currency's total converted once: 1000 euros + 200 dollars (at 1.25 dollars a euro).
    assert _amount(total) == {"EUR": Decimal("1160.00"), "USD": Decimal("1450.00")}[base_currency]
    assert trace.reconciles()
    assert [s.op for s in trace.steps] == ["sum_investments_eur", "sum_investments_usd"]
    assert {s.currency for s in trace.steps} == {base_currency.code}
    foreign = "sum_investments_usd" if base_currency == "EUR" else "sum_investments_eur"
    step = next(s for s in trace.steps if s.op == foreign)
    assert step.result == {"EUR": 160.0, "USD": 1250.0}[base_currency]
    assert step.detail == {
        "EUR": {"native_currency": "USD", "native_amount": 200.0},
        "USD": {"native_currency": "EUR", "native_amount": 1000.0},
    }[base_currency]


@pytest.mark.asyncio
async def test_investments_total_trace_empty(db_session, base_currency: BaseCurrency):
    total, trace = await compute_investments_total_in_base(db_session, base_currency.conversion)

    assert _amount(total) == Decimal(0)
    assert trace.reconciles()
    assert trace.steps == []
    assert trace.flags == []


@pytest.mark.asyncio
async def test_the_trace_carries_each_figure_as_the_number_of_its_exact_amount(db_session):
    """A yen and a dinar holding in a euro base (#1852 PR3b): every value the trace carries is the
    float of the exact figure it stands for, the native amount at its own currency's decimals."""
    from app.core.money import from_minor
    from app.services import fx
    from app.services.exact_figures import Conversion

    db_session.add_all(
        [
            Investment(id="inv_jpy", name="Nikkei", kind="etf", current_value=123457.0, currency="JPY", is_active=True),
            Investment(id="inv_kwd", name="Gulf", kind="etf", current_value=12.345, currency="kwd", is_active=True),
            Investment(id="inv_eur", name="World", kind="etf", current_value=10.01, currency="EUR", is_active=True),
        ]
    )
    await db_session.commit()
    conversion = Conversion("EUR", {"EUR": Decimal(1), "JPY": Decimal("161.5"), "KWD": Decimal("0.331")}, {})

    total, trace = await compute_investments_total_in_base(db_session, conversion)

    assert total is not None and trace.result == float(total.amount)
    assert trace.reconciles()
    steps = {s.op: s for s in trace.steps}
    for native in (from_minor(123457, "JPY"), from_minor(12345, "KWD")):
        step = steps[f"sum_investments_{native.currency.lower()}"]
        converted = fx.to_base(native, *conversion)
        assert converted is not None and step.result == float(converted.amount)
        assert step.detail == {"native_currency": native.currency, "native_amount": float(native.amount)}
    assert steps["sum_investments_eur"].result == 10.01 and steps["sum_investments_eur"].detail is None
