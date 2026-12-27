"""Financial-health score — server-side mirror of the client hook (auditable-numbers Phase 3, item 3).

Ports ``frontend/src/hooks/use-financial-health.ts`` **verbatim** (no behaviour change) so the score
can carry a machine-checkable trace and both surfaces read one figure. Score = 0–100 from 4 components
worth up to 25 points each (equal weight); the total counts only the components that have data and is
rescaled to 100 (grade bands A–F). The net-worth component has three branch definitions selected by
data availability — the trace records which branch was taken and the available-component set (owner
decisions C1/C2/C3: keep current, make auditable).

The score is a dimensionless integer, not money. Its money inputs (the month's fixed costs, the
income of the last whole month, net worth, the net-worth line) are ``Money`` in the installation's
base since #1849 (ADR-0045), and the two ratios it scores (fixed costs over income, the trend over
the start) are divided exactly and compared with the bands exactly, so a ratio ON an edge is inside
the band its ``<=`` or ``>=`` names (on floats 750.21 of 2,500.70 came out 0.30000000000000004 and
scored a band lower). What it publishes stays a float, as ADR-0045 lets a ratio, a percentage and
a score: ``measured`` and the trace's detail. The endpoint reads each input from the surface the
score has always read it from (``from_unconverted``): where that surface is converted, its float is
the exact figure through ``to_float_for_unconverted`` and reads back as it; where it is not yet (the
net-worth history's past days, the recurring set), the float is rounded once, to the base's minor
unit. ``test_financial_health_parity.py`` holds the scores to the float ones. The trace is
``operation="composite"`` (the per-component band lookups are human-reviewed, not machine-checked); the
**total** is a deterministic rescaling of the component scores and is self-checked in the tests
(:func:`rescaled_total`).
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from fractions import Fraction

from app.core.money import (
    CurrencyMismatchError,
    Money,
    decimal_from_json,
    round_money,
)
from app.schemas.figure_trace import OP_COMPOSITE, DerivationInput, DerivationTrace
from app.schemas.money import Mixed, Ratio
from app.services.money_nan import clamp_money

FIGURE_ID = "insights.financial_health_score"
SPEC_VERSION = "financial_health.v2"

_COMPONENT_MAX = 25.0

#: How many of the four parts have to carry a real measurement before a score may be published.
#: Every unavailable part hands its 25 points to the survivors, so with two missing a fresh
#: install whose parts are full for want of anything to fall short of reads as an A
#: (`tests/test_financial_health_early_days.py`). Three, measured: on day three budget and the
#: net-worth sign are still available and would rescale to a B; three is the first floor at which
#: day one has no grade. The cost: a reader without savings goals or budgets sees the em-dash.
MIN_AVAILABLE_COMPONENTS = 3


@dataclass(frozen=True)
class HealthComponent:
    """One 0–25 part of the score, and the measurement it was scored from, so a reader sees the
    lever ("fixed costs are 71% of your income; under 30% scores full") and not only the points.
    `full_at` is read off this file's band table; `better_is` says which side of it to be on.
    """

    key: str  # "goals" | "budget" | "networth" | "fixed_costs"
    score: float  # 0–25
    available: bool
    detail: dict  # branch / band inputs, for the trace and human review
    #: The quantity this component was scored from — 0.71 for a 71% fixed-cost ratio.
    measured: Mixed | None = None
    #: How to read `measured`: a 0–1 share, a count, or a percentage-point delta.
    measured_kind: str | None = None  # "ratio" | "count" | "delta_pct"
    #: The value of `measured` at which this component scores its full 25.
    full_at: Mixed | None = None
    #: Which direction is better — "lower" for fixed costs, "higher" for the rest.
    better_is: str | None = None  # "lower" | "higher"


@dataclass(frozen=True)
class FinancialHealthResult:
    #: ``None`` when fewer than :data:`MIN_AVAILABLE_COMPONENTS` parts could be measured — NOT
    #: zero. Zero is a score; nothing is an absence, and the tile already knows the difference
    #: (``kpi-hero.tsx`` draws the em-dash for a null total).
    total: int | None  # 0–100
    grade: str | None  # A–F
    components: list[HealthComponent] = field(default_factory=list)


def _clamp_ratio(value: Ratio) -> Ratio:
    """Both call sites pass a ratio of two integer counts, so this cannot see a withheld amount
    today. It uses the NaN-safe form anyway: the bare `min(1.0, nan)` absorbs to the MAXIMUM, and
    a clamp that silently returns full marks for an unmeasurable input is the wrong thing to have
    lying around in a scoring module."""
    return clamp_money(value, 0.0, 1.0)


def from_unconverted(value: object, currency: str) -> Money | None:
    """A money input as a module ADR-0003 still governs computed it, a float, read once into
    `currency` (#1849): the shortest decimal that reads back as the float, to the minor unit, a half
    away from zero. A float that is the exact figure of a converted path reads back as that figure.
    None for a figure withheld: None, or a NaN or an infinity not yet turned into None."""
    try:
        return round_money(decimal_from_json(value), currency)
    except (TypeError, ValueError):
        return None


def _ratio(part: Money, whole: Money) -> Fraction:
    """`part` over `whole`, two amounts of one currency, exactly: a fraction, which no decimal
    context rounds."""
    if part.currency != whole.currency:
        raise CurrencyMismatchError(f"{part.currency} over {whole.currency} is no ratio")
    return Fraction(part.amount) / Fraction(whole.amount)


def grade(score: float) -> str:
    if score >= 85:
        return "A"
    if score >= 70:
        return "B"
    if score >= 55:
        return "C"
    if score >= 40:
        return "D"
    return "F"


def rescaled_total(components: list[HealthComponent]) -> int | None:
    """The published total from the component scores — the weak self-check.

    ``None`` below :data:`MIN_AVAILABLE_COMPONENTS`: too little of the picture is visible for the
    rescaling to mean anything, and a number that cannot be trusted is worse than no number, because
    a grade is maximally assertive: a zero would print as a measured zero and grade an **F**.
    """
    available = [c for c in components if c.available]
    if len(available) < MIN_AVAILABLE_COMPONENTS:
        return None
    if len(available) == 4:
        return round(sum(c.score for c in components))
    return round(sum(c.score for c in available) / (len(available) * _COMPONENT_MAX) * 100)


def _networth_score(
    nw_balances: Sequence[Money | None],
    net_worth_delta_pct: float | None,
    net_worth: Money | None,
    *,
    delta_spans_time: bool,
    trend_spans_a_month: bool,
) -> HealthComponent:
    """The 3-branch net-worth component (trend → month delta% → sign), recording the branch taken.

    A NET WORTH THAT COULD NOT BE COMPUTED falls to the last branch, which is already the
    "not available" one. The score averages only the components that ARE available, so a missing
    exchange rate costs this component rather than distorting the total — the same ruling one
    level up: only what the currency touches goes blank.

    Each branch tests for a real number before it tests bands: every comparison against ``NaN``
    is False, so a withheld figure would fall through to the WORST band.

    ``delta_spans_time`` IS THE THIRD REFUSAL: on a fresh install the delta is today measured
    against today, a clean ``0.0`` that is not a change at all. The caller, the only place that
    knows both dates, decides, and this branch is skipped when the two stands are the same stand.
    """
    # A TREND NEEDS A MONTH UNDER IT (#763, financial_health.v2): `trend_spans_a_month` is the
    # first floor's rule applied to snapshots: the oldest lies at or before the first day of the
    # month before the newest one's, so one whole month is inside.
    if trend_spans_a_month and len(nw_balances) >= 2 and None not in nw_balances:
        # The guard above already proved every point was measured; this re-states it in a form
        # the type checker can follow. NOT a filter — dropping the holes is the very thing that
        # would score a trend across a gap nobody measured.
        measured = [value for value in nw_balances if value is not None]
        oldest, latest = measured[0], measured[-1]
        # Exact (#1849): the change over the size of the start, compared with the bands exactly.
        trend_ratio = (
            _ratio(latest - oldest, Money(abs(oldest.amount), oldest.currency))
            if oldest.amount != 0
            else Fraction(1 if latest.amount > 0 else -1)
        )
        if trend_ratio >= Fraction("0.05"):
            score = 25.0
        elif trend_ratio >= Fraction("0.02"):
            score = 20.0
        elif trend_ratio >= 0:
            score = 15.0
        elif trend_ratio >= Fraction("-0.02"):
            score = 8.0
        else:
            score = 2.0
        return HealthComponent(
            "networth", score, True, {"branch": "trend_4m", "trend": float(trend_ratio)},
            measured=float(trend_ratio), measured_kind="ratio", full_at=0.05, better_is="higher",
        )
    if delta_spans_time and net_worth_delta_pct is not None and math.isfinite(net_worth_delta_pct):
        pct = net_worth_delta_pct
        if pct >= 5:
            score = 25.0
        elif pct >= 2:
            score = 20.0
        elif pct >= 0:
            score = 15.0
        elif pct >= -2:
            score = 8.0
        else:
            score = 2.0
        return HealthComponent(
            "networth", score, True, {"branch": "delta_pct_month", "delta_pct": pct},
            measured=pct, measured_kind="delta_pct", full_at=5.0, better_is="higher",
        )
    # A withheld net worth is None (#1849), never a sign; an exact one is zero or not.
    if net_worth is not None and net_worth.amount != 0:
        # Here, not at the top: `exact_figures` reads this module's `from_unconverted` on import.
        from app.services import exact_figures

        return HealthComponent(
            "networth", 15.0 if net_worth.amount > 0 else 2.0, True,
            {"branch": "sign", "net_worth": exact_figures.trace_value(net_worth)},
        )
    return HealthComponent("networth", 0.0, False, {"branch": "none"})


def compute_financial_health(
    *,
    goals: list[tuple[bool | None, Ratio | None]],
    budget_usages: list[Ratio],
    monthly_recurring: Money | None,
    recurring_count: int,
    net_worth_delta_pct: float | None,
    net_worth: Money | None,
    observed_month_income: Money | None,
    nw_balances: Sequence[Money | None],
    net_worth_delta_spans_time: bool,
    trend_spans_a_month: bool,
) -> FinancialHealthResult:
    """``goals`` is (on_track, progress); ``budget_usages`` are the subtree budget-usage %s of
    categories with a budget; ``nw_balances`` are chronological net worths.

    The one implementation: the client hook (``use-financial-health.ts``) only reads this figure.
    The owner's mirror decision (C1/C2/C3) was superseded on 30 August 2026: the mirror reproduced
    a score that read absence as excellence.

    ``observed_month_income`` is the income of the last calendar month the ledger saw whole — not
    the period's income so far (#763, financial_health.v2), and ``None`` when no month was seen
    whole. ``trend_spans_a_month`` says whether the net-worth history has a whole month inside it.

    The four money inputs are ``Money`` in the base, None where withheld (#1849); the endpoint reads
    them with :func:`from_unconverted`.

    ``recurring_count`` and ``net_worth_delta_spans_time`` are REQUIRED keyword arguments: both
    facts must be stated, never defaulted (the idiom of ``card_balance.is_unverified``).
    """
    # 1. Savings goals.
    # A goal whose pace nobody measured is not a goal that is failing: one without a target date has
    # no pace to keep, however much is saved (#2012), one whose balance has no rate no balance. In the
    # denominator it would score as missed, so it leaves the component; `unmeasured` records how many.
    measured_goals = [ot for ot, _progress in goals if ot is not None]
    if measured_goals:
        on_track = sum(1 for ot in measured_goals if ot)
        goals_c = HealthComponent(
            "goals",
            _clamp_ratio(on_track / len(measured_goals)) * 25,
            True,
            {
                "on_track": on_track,
                "total": len(measured_goals),
                "unmeasured": len(goals) - len(measured_goals),
            },
            measured=on_track / len(measured_goals),
            measured_kind="ratio",
            full_at=1.0,  # every goal on track
            better_is="higher",
        )
    else:
        goals_c = HealthComponent("goals", 0.0, False, {})

    # 2. Budget adherence — uses the subtree rollup usage (item 2), so a parent whose children
    # overspend counts as over budget. A budget whose spend has no exchange rate is unmeasured,
    # not overspent (`nan <= 100` is False): it leaves the component the way an unmeasured goal
    # does above, and `unmeasured` records how many.
    measured_usages = [pct for pct in budget_usages if math.isfinite(pct)]
    if measured_usages:
        within = sum(1 for pct in measured_usages if pct <= 100)
        budget_c = HealthComponent(
            "budget",
            _clamp_ratio(within / len(measured_usages)) * 25,
            True,
            {
                "within": within,
                "total": len(measured_usages),
                "unmeasured": len(budget_usages) - len(measured_usages),
            },
            measured=within / len(measured_usages),
            measured_kind="ratio",
            full_at=1.0,  # every budget within its ceiling
            better_is="higher",
        )
    else:
        budget_c = HealthComponent("budget", 0.0, False, {})

    # 3. Net-worth growth (3-branch cascade).
    networth_c = _networth_score(
        nw_balances, net_worth_delta_pct, net_worth,
        delta_spans_time=net_worth_delta_spans_time,
        trend_spans_a_month=trend_spans_a_month,
    )

    # 4. Fixed-cost ratio.
    # Income withheld (no rate) is not income of zero: the component simply has no input. Nor is a
    # RECURRING total that could not be converted, which would fall through every band below to
    # the `else`, the band reserved for fixed costs above 65% of income.
    # AND NOT ONE FIXED COST FOUND IS NOT A FIXED-COST RATIO OF ZERO. `monthly_recurring` is a sum
    # over the detected recurring charges, and detection needs the same charge to come round three
    # times — so on a fresh install the sum is 0.0 for want of history, the ratio comes out 0.00,
    # and 0.00 <= 0.30 scores the full 25 with `available=True`. `recurring_count` is the fact that
    # separates the two cases, and it is the count that fed the sum rather than a count taken
    # elsewhere, so the two cannot drift.
    # A WHOLE MONTH OF CHARGES AGAINST A WHOLE MONTH OF INCOME (#763, financial_health.v2): the
    # income is the last month the ledger saw whole (the first floor's rule, `dashboard.py`), never
    # the income booked so far, and with no such month the part is dropped.
    # EXACT (#1849): a total withheld is None, never NaN, and the ratio is divided and compared with
    # the bands exactly, so a ratio of exactly 30 % scores the 25 its `<=` says.
    if (
        recurring_count > 0
        and observed_month_income is not None
        and observed_month_income.amount > 0
        and monthly_recurring is not None
    ):
        cost_ratio = _ratio(monthly_recurring, observed_month_income)
        if cost_ratio <= Fraction("0.3"):
            score = 25.0
        elif cost_ratio <= Fraction("0.4"):
            score = 20.0
        elif cost_ratio <= Fraction("0.5"):
            score = 14.0
        elif cost_ratio <= Fraction("0.65"):
            score = 8.0
        else:
            score = 2.0
        fixed_c = HealthComponent(
            "fixed_costs",
            score,
            True,
            {"ratio": float(cost_ratio)},
            measured=float(cost_ratio),
            measured_kind="ratio",
            full_at=0.3,  # the first band above: `ratio <= 0.3` scores 25.0
            better_is="lower",
        )
    else:
        fixed_c = HealthComponent("fixed_costs", 0.0, False, {})

    components = [goals_c, budget_c, networth_c, fixed_c]
    total = rescaled_total(components)
    return FinancialHealthResult(
        total=total,
        # No total, no grade. A letter is the most assertive form a figure can take, and there is
        # no letter for a score that was not computed.
        grade=None if total is None else grade(total),
        components=components,
    )


def build_health_traced(result: FinancialHealthResult, computed_at: datetime) -> DerivationTrace:
    """Composite derivation trace: the 4 component scores (0–25) + which are available + the net-worth
    branch taken. Display-only (band lookups are human-reviewed); the total is the rescaled sum of the
    available component scores (checked in the tests)."""
    available = [c.key for c in result.components if c.available]
    # A WITHHELD SCORE IS TRACED AS WITHHELD. `result=None` is what every other trace uses for a
    # figure that was not computed (see the runway trace), and the formula says which of the two
    # reasons applies, so the trace explains the em-dash instead of leaving it unaccounted for.
    withheld = result.total is None
    return DerivationTrace(
        figure_id=FIGURE_ID,
        result=result.total,
        unit="score",
        operation=OP_COMPOSITE,
        formula=(
            f"withheld: {len(available)} of 4 components measurable, "
            f"fewer than the {MIN_AVAILABLE_COMPONENTS} a score needs "
            f"(available: {', '.join(available) or 'none'})"
            if withheld
            else f"available components' scores rescaled to 100 "
            f"(available: {', '.join(available) or 'none'}; grade {result.grade})"
        ),
        computed_at=computed_at,
        spec_version=SPEC_VERSION,
        side="server",
        result_precision=0,
        inputs=[
            DerivationInput(
                name=c.key,
                label=c.key.replace("_", " ").capitalize(),
                value=c.score,
                unit="score",
                detail={"available": c.available, "max": _COMPONENT_MAX, **c.detail},
            )
            for c in result.components
        ],
        flags=[],
    )
