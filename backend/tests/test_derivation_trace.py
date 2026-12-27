"""Phase-3 auditable-numbers: non-additive figures carry a reconciling DerivationTrace.

A ratio (runway = buffer ÷ burn), a floored ratio (daily allowance), a weighted mean (forecast
confidence) and a trimmed-mean statistic (robust monthly burn) don't fit the additive
``FigureTrace`` invariant ("signed steps sum to result"). ``DerivationTrace`` records the named
operation over its inputs, and :meth:`DerivationTrace.recomputes` re-applies the operation to
confirm it reproduces the shipped number — the un-lying guarantee for non-additive figures. These
tests pin (a) the generic self-check per operation, (b) each builder across operand shapes, and
(c) the endpoints emitting derivations that recompute over the wire.
"""
from datetime import datetime

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.models.account import Account
from app.schemas.figure_trace import (
    OP_COMPOSITE,
    OP_RATIO,
    OP_TRIMMED_MEAN,
    OP_WEIGHTED_SUM,
    DerivationInput,
    DerivationTrace,
)
from app.services import exact_figures, forecast, safe_to_spend
from app.services.forecast import ForecastConfidenceFactor, _baseline_expenses_in_base

_NOW = datetime(2026, 6, 19, 9, 30, 0)


def _ratio(num: float, den: float, result: float | None, *, precision: int | None = 1, floor: float | None = None):
    return DerivationTrace(
        figure_id="test.ratio",
        result=result,
        unit="months",
        operation=OP_RATIO,
        formula="a ÷ b",
        computed_at=_NOW,
        spec_version="t.v1",
        result_precision=precision,
        min_result=floor,
        inputs=[
            DerivationInput(name="a", label="a", value=num, unit="EUR", role="numerator"),
            DerivationInput(name="b", label="b", value=den, unit="EUR", role="denominator"),
        ],
    )


# ── recomputes(): the generic self-check per operation ───────────────────────────

def test_ratio_recomputes_with_rounded_result():
    # 3200 / 2100 = 1.5238…; rounded to 0.1 month == 1.5, and the self-check is exact.
    assert _ratio(3200.0, 2100.0, 1.5).recomputes()
    # A wrong shipped result does not recompute.
    assert not _ratio(3200.0, 2100.0, 1.6).recomputes()


def test_ratio_undefined_when_denominator_zero():
    # burn == 0 → runway is None; the self-check agrees only when result is None.
    assert _ratio(3200.0, 0.0, None).recomputes()
    assert not _ratio(3200.0, 0.0, 0.0).recomputes()


def test_ratio_tiny_but_nonzero_denominator_is_defined():
    # A burn within the money tolerance (0.003) is still a real denominator, not "undefined":
    # the self-check must reproduce the (large) ratio, not treat it as None.
    result = round(10.0 / 0.003, 1)
    assert _ratio(10.0, 0.003, result).recomputes()
    assert not _ratio(10.0, 0.003, None).recomputes()


def test_floored_ratio_recomputes():
    # per_day floors a negative ratio at 0.
    assert _ratio(-100.0, 12.0, 0.0, precision=2, floor=0.0).recomputes()
    assert _ratio(2350.0, 12.0, round(2350.0 / 12.0, 2), precision=2, floor=0.0).recomputes()


def test_weighted_sum_recomputes():
    trace = DerivationTrace(
        figure_id="test.ws",
        result=0.35 * 0.8 + 0.2 * 0.5,
        unit="score",
        operation=OP_WEIGHTED_SUM,
        formula="Σ score×weight",
        computed_at=_NOW,
        spec_version="t.v1",
        min_result=0.0,
        max_result=1.0,
        inputs=[
            DerivationInput(name="a", label="a", value=0.8, unit="score", weight=0.35),
            DerivationInput(name="b", label="b", value=0.5, unit="score", weight=0.2),
        ],
    )
    assert trace.recomputes()
    bad = trace.model_copy(update={"result": 0.99})
    assert not bad.recomputes()


def test_trimmed_mean_drops_marked_inputs():
    trace = DerivationTrace(
        figure_id="test.tm",
        result=20.0,  # mean of the three middle values 10,20,30
        unit="EUR",
        operation=OP_TRIMMED_MEAN,
        formula="trimmed mean",
        computed_at=_NOW,
        spec_version="t.v1",
        result_precision=2,
        inputs=[
            DerivationInput(name="m1", label="m1", value=0.0, unit="EUR", detail={"dropped": True}),
            DerivationInput(name="m2", label="m2", value=10.0, unit="EUR"),
            DerivationInput(name="m3", label="m3", value=20.0, unit="EUR"),
            DerivationInput(name="m4", label="m4", value=30.0, unit="EUR"),
            DerivationInput(name="m5", label="m5", value=999.0, unit="EUR", detail={"dropped": True}),
        ],
    )
    assert trace.recomputes()


def test_composite_is_display_only_not_verified():
    trace = DerivationTrace(
        figure_id="test.composite",
        result=73.0,
        unit="score",
        operation=OP_COMPOSITE,
        formula="bespoke",
        computed_at=_NOW,
        spec_version="t.v1",
        inputs=[DerivationInput(name="x", label="x", value=1.0, unit="score")],
    )
    # Composite is displayed but not machine-verified — recomputes() is vacuously true.
    assert trace.recomputes()


# ── builders: recompute against an oracle across operand shapes ───────────────────

@pytest.mark.parametrize("base", ["EUR", "USD"])
@pytest.mark.parametrize(
    "buffer, burn, expected",
    [
        (3200.0, 2100.0, 1.5), (3000.0, 2000.0, 1.5), (1000.0, 0.0, None), (2100.0, 700.0, 3.0),
        # A tie: 3,250 at 1,000 a month is 3.25 months, 3.3 by the one rule (`round()` said 3.2).
        (3250.0, 1000.0, 3.3),
    ],
)
def test_runway_builder_recomputes(buffer, burn, expected, base):
    """The runway as the card rounds it is the runway its trace recomputes."""
    buffer_figure, burn_figure = exact_figures.read(buffer, base), exact_figures.read(burn, base)
    nothing = exact_figures.read(0.0, base)
    runway_months = safe_to_spend.build_safe_to_spend_in_base(
        base=base, buffer=buffer_figure, upcoming_bills=nothing, remaining_days=1,
        monthly_burn=burn_figure, card_balances_due=nothing,
    ).runway_months
    assert runway_months == expected
    trace = safe_to_spend.build_runway_traced(
        base=base,
        buffer=buffer_figure,
        monthly_burn=burn_figure,
        runway_months=runway_months,
        computed_at=_NOW,
    )
    assert trace.figure_id == "dashboard.runway"
    assert trace.result == expected
    assert trace.recomputes()


@pytest.mark.parametrize(
    "safe, days, expected",
    [(2350.0, 12, round(2350.0 / 12, 2)), (-100.0, 10, 0.0), (0.0, 5, 0.0), (99.0, 1, 99.0)],
)
def test_per_day_builder_recomputes(safe, days, expected):
    per_day = round(safe / days, 2) if days > 0 and safe > 0 else 0.0
    assert per_day == expected
    trace = safe_to_spend.build_per_day_traced(
        base="EUR",
        safe=exact_figures.read(safe, "EUR"),
        remaining_days=days,
        per_day=exact_figures.read(per_day, "EUR"),
        computed_at=_NOW,
    )
    assert trace.figure_id == "dashboard.per_day"
    assert trace.recomputes()


@pytest.mark.parametrize(
    "values",
    [
        {"2026-01": 2000.0, "2026-02": 2100.0, "2026-03": 1900.0},  # <5 months: plain mean
        {"2026-01": 100.0, "2026-02": 2000.0, "2026-03": 2100.0, "2026-04": 1900.0, "2026-05": 9000.0, "2026-06": 2050.0},  # trims 100 & 9000
        {},  # no spending anywhere
    ],
)
def test_monthly_burn_builder_recomputes_against_baseline(values):
    months = {month: exact_figures.read(total, "EUR") for month, total in values.items()}
    burn = _baseline_expenses_in_base(list(months.values()), "EUR")
    trace = safe_to_spend.build_monthly_burn_traced(
        base="EUR", monthly_values=months, monthly_burn=burn, computed_at=_NOW
    )
    assert trace.figure_id == "dashboard.monthly_burn"
    assert burn is not None and trace.result == float(burn.amount)
    assert trace.recomputes()
    # The dropped-outlier marking matches the trimmed-mean definition (2 dropped iff 5+ months).
    dropped = [i for i in trace.inputs if i.detail and i.detail.get("dropped")]
    assert len(dropped) == (2 if len(values) >= 5 else 0)


def test_confidence_builder_recomputes():
    factors = [
        ForecastConfidenceFactor(key="history_coverage", score=0.8, weight=0.35),
        ForecastConfidenceFactor(key="month_progress", score=0.6, weight=0.2),
        ForecastConfidenceFactor(key="income_visibility", score=1.0, weight=0.2),
        ForecastConfidenceFactor(key="expense_stability", score=0.4, weight=0.25),
    ]
    score = sum(f.score * f.weight for f in factors)  # weights sum to 1 → already in [0,1]
    trace = forecast.build_confidence_traced(factors, score, _NOW)
    assert trace.figure_id == "forecast.confidence_score"
    assert trace.operation == OP_WEIGHTED_SUM
    assert trace.result == pytest.approx(score, abs=MONEY_EPSILON)
    assert trace.recomputes()


# ── endpoints: derivations recompute over the wire ───────────────────────────────

@pytest.mark.asyncio
async def test_safe_to_spend_endpoint_emits_recomputing_derivations(
    client: AsyncClient, db_session: AsyncSession
):
    db_session.add(
        Account(
            id="acc_deriv_trace", iban="NL00DERIV000001", name="Main", balance=3600.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    await db_session.commit()

    body = (await client.get("/api/v1/dashboard/safe-to-spend")).json()

    for field, figure_id, emitted in (
        ("runway_trace", "dashboard.runway", body["runway_months"]),
        ("per_day_trace", "dashboard.per_day", body["per_day"]),
        ("monthly_burn_trace", "dashboard.monthly_burn", body["monthly_burn"]),
    ):
        raw = body[field]
        assert raw is not None, field
        trace = DerivationTrace.model_validate(raw)
        assert trace.figure_id == figure_id
        # Invariant (2): the emitted number is the number the trace ships with.
        if emitted is None:
            assert trace.result is None
        else:
            assert trace.result == pytest.approx(emitted, abs=MONEY_EPSILON)
        # Invariant (1): re-applying the operation reproduces the shipped result.
        assert trace.recomputes()


@pytest.mark.asyncio
async def test_forecast_endpoint_emits_recomputing_confidence(
    client: AsyncClient, db_session: AsyncSession
):
    db_session.add(
        Account(
            id="acc_conf_trace", iban="NL00CONF0000001", name="Main", balance=5000.0,
            currency="EUR", is_active=True, is_manual=False,
        )
    )
    await db_session.commit()

    body = (await client.get("/api/v1/dashboard/forecast")).json()
    trace = DerivationTrace.model_validate(body["confidence_trace"])
    assert trace.figure_id == "forecast.confidence_score"
    assert trace.result == pytest.approx(body["confidence_score"], abs=MONEY_EPSILON)
    # The named factor inputs mirror the response's own confidence_factors.
    assert {i.name for i in trace.inputs} == {f["key"] for f in body["confidence_factors"]}
    assert trace.recomputes()
