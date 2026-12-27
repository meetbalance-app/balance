"""Registry + enforcement scope for the auditable-numbers trace rollout (design Part 3).

What this gate CAN enforce, mechanically:
  1. **Attachment / registration** — every ``*_trace`` field that ships on a response model is a
     registered figure here (``discover_trace_fields`` ⊆ :data:`TRACED_FIGURES`). A new traced field
     cannot ship without being registered.
  2. **Reconciliation** — every trace a traced endpoint emits reproduces the number it ships with
     (``FigureTrace.reconciles`` / ``DerivationTrace.recomputes``). A trace cannot describe arithmetic
     different from its figure.
  3. **A ratchet** — :data:`TRACED_FIGURE_FLOOR` only ever rises (ADR-0008 style), so trace coverage
     cannot silently regress.

What it deliberately CANNOT enforce:
  - **Formula-correctness.** That a figure computes the *right* number is a human review call
    (verify-before-trace), never machine-checkable here. Reconciliation only proves the trace matches
    the figure, not that either is correct.
  - **"Every user-facing money figure must be traced."** The figure inventory is large (a few hundred
    user-facing figures); only a small, deliberately-chosen set is traced so far. A hard gate on the
    whole inventory would thrash massively, so this is a **ratchet in grow mode**, not a hard "no
    untraced money figure ships" gate. Turning that on needs the rollout to cover a large majority of
    money figures first.

The registry lists the Phase-3 target set. It is a superset of what any single branch ships, so the
attachment invariant is ``present ⊆ registered`` (never a phantom-free equality): a figure landing on
a sibling branch is registered here up-front, so no registry edit is needed as branches merge.
"""
from __future__ import annotations

import typing
from dataclasses import dataclass

from pydantic import BaseModel


@dataclass(frozen=True)
class TracedFigure:
    """One registered, machine-checkable figure trace."""

    figure_id: str  # stable id, e.g. "dashboard.net_worth"
    spec_version: str  # formula version the trace records, e.g. "net_worth.v1"
    response_model: str  # Pydantic response class that carries the trace field
    field_name: str  # the "*_trace" field on that model
    kind: str  # "additive" (FigureTrace, steps sum to result) | "derivation" (DerivationTrace)
    # WHERE the sweep should expect to see this figure. Without it the sweep can only count,
    # and a count is blind in the direction that matters: a figure that emits live but breaks on
    # a historical read keeps the total intact, because the round that would notice never ran.
    #   "any"       — emitted for whatever period is asked for (the default)
    #   "live"      — emitted only for a period that reaches today; null by design otherwise
    #   "post_only" — not reachable by a GET at all, so no sweep round can see it
    period_scope: str = "any"
    # WHETHER A SCREEN SHOWS THIS FIGURE (#893, her rule of 20 September 2026: the unit is the
    # grip, and every figure a card shows opens its panel). `False` marks a figure that is
    # deliberately backend-only — computed, traced and reconciled, and shown by nothing — so a
    # sweep of "every shown figure has a grip" can leave it out on record rather than by omission.
    # `monthly_burn` is the one such: it answers the same question as `per_day` in another
    # rhythm, and two figures for one question on one board is what was taken away elsewhere.
    shown: bool = True


# Every registered, machine-checkable figure trace. A new traced figure adds a row here in the SAME
# change that adds its schema field — the enforcement test fails otherwise (the ratchet working).
TRACED_FIGURES: dict[str, TracedFigure] = {
    figure.figure_id: figure
    for figure in (
        # Phase 0/1/2 + D6 — additive FigureTraces, live on main.
        TracedFigure("dashboard.net_worth", "net_worth.v1", "DashboardSummary", "net_worth_trace", "additive", "live"),
        TracedFigure("dashboard.income", "income.v1", "DashboardSummary", "income_trace", "additive"),
        TracedFigure("dashboard.expenses", "expenses.v1", "DashboardSummary", "expense_trace", "additive"),
        TracedFigure("dashboard.cashflow", "cashflow.v1", "DashboardSummary", "cashflow_trace", "additive"),
        TracedFigure("dashboard.total_spend", "category_spend.v1", "CategoryBreakdownResponse", "total_spend_trace", "additive"),
        TracedFigure("dashboard.buffer", "buffer.v1", "SafeToSpend", "buffer_trace", "additive"),
        TracedFigure("dashboard.safe_to_spend", "safe_to_spend.v2", "SafeToSpend", "safe_to_spend_trace", "additive"),
        TracedFigure("budget.total_available", "budget_board.v1", "BudgetEnvelopeBoard", "total_available_trace", "additive"),
        TracedFigure("budget.total_spent", "budget_spent.v1", "BudgetEnvelopeBoard", "total_spent_trace", "additive"),
        # B2 — additive; the money on the accounts that is not yet in an envelope, on a peildatum.
        # Bumped from `.v1` because the QUANTITY changed, not the arithmetic: it was #407's monthly
        # flow (income minus assigned, plus what the close handed back) and it is a stock now.
        TracedFigure("budget.ready_to_assign", "ready_to_assign.v3", "BudgetEnvelopeBoard", "ready_to_assign_trace", "additive"),
        # Phase 3 item 1 — non-additive DerivationTraces (feat/trace-ratios).
        TracedFigure("dashboard.runway", "runway.v1", "SafeToSpend", "runway_trace", "derivation"),
        TracedFigure("dashboard.per_day", "per_day.v1", "SafeToSpend", "per_day_trace", "derivation"),
        TracedFigure("dashboard.monthly_burn", "monthly_burn.v1", "SafeToSpend", "monthly_burn_trace", "derivation", shown=False),
        TracedFigure("forecast.confidence_score", "confidence.v2", "MonthForecast", "confidence_trace", "derivation"),
        # Phase 3 Part-2 item 6 — additive; the month-close rollups (backend-only reconciliation).
        TracedFigure("budget.total_pre_close_balance", "budget_close.v1", "EnvelopeClosePreview", "total_pre_close_balance_trace", "additive"),
        TracedFigure("budget.total_rollover_out", "budget_rollover.v1", "EnvelopeClosePreview", "total_rollover_out_trace", "additive"),
        TracedFigure("budget.rolled_over_total", "budget_close.v1", "EnvelopeCloseMonthResult", "rolled_over_total_trace", "additive", "post_only"),
        # Phase 3 Part-2 item 3 — composite derivation; the financial-health score (owner-blessed def).
        TracedFigure("insights.financial_health_score", "financial_health.v2", "FinancialHealthResponse", "financial_health_trace", "derivation"),
        # Investments total — additive; the dashboard Investments widget headline, moved server-side.
        TracedFigure("dashboard.investments_total", "investments_total.v1", "DashboardSummary", "investments_total_trace", "additive"),
    )
}

# Ratchet floor (mirrors the coverage-floor pattern): the number of *present* traced figures never
# decreases. Raise it as the rollout adds figures; never lower it to make a run pass. The month-close
# rollup is POST-only, so the GET-endpoint reconciliation sweep builds its expectation from
# `period_scope` rather than from this number.
TRACED_FIGURE_FLOOR = 19

# Valid period_scope values, so a typo in a new row fails the registry test rather than quietly
# removing that figure from every expected set.
PERIOD_SCOPES = frozenset({"any", "live", "post_only"})


def expected_figures(period: str) -> set[str]:
    """The figures a GET sweep must see for ``period`` — "current" or "historical".

    This is the whole point of period_scope: the expected set is DERIVED, so a figure that stops
    emitting is a missing member of an exact set rather than a number that happens to still clear
    a floor. A live-only figure is expected in the current round and must be ABSENT from the
    historical one — if it turns up there, either the scope is wrong or the figure started
    emitting a trace for a snapshot read, and both deserve a failing test.
    """
    if period not in {"current", "historical"}:
        raise ValueError(f"unknown period {period!r}")
    allowed = {"any", "live"} if period == "current" else {"any"}
    return {tf.figure_id for tf in TRACED_FIGURES.values() if tf.period_scope in allowed}


def response_models() -> list[type[BaseModel]]:
    """The response models that may carry a trace field — the scan surface for the attachment gate."""
    from app.schemas.budget_envelope import (
        BudgetEnvelopeBoard,
        EnvelopeCloseMonthResult,
        EnvelopeClosePreview,
    )
    from app.schemas.dashboard import (
        CategoryBreakdownResponse,
        DashboardSummary,
        FinancialHealthResponse,
        MonthForecast,
        SafeToSpend,
    )

    return [
        DashboardSummary,
        CategoryBreakdownResponse,
        SafeToSpend,
        MonthForecast,
        BudgetEnvelopeBoard,
        EnvelopeClosePreview,
        EnvelopeCloseMonthResult,
        FinancialHealthResponse,
    ]


def _trace_kind(annotation: object) -> str | None:
    """"additive" | "derivation" | None for a model field's annotation.

    Walks the annotation RECURSIVELY, so a trace nested inside a container is found too:
    ``FigureTrace``, ``FigureTrace | None``, ``list[FigureTrace]``, ``list[FigureTrace] | None``
    and ``dict[str, list[DerivationTrace]]`` all resolve. A single ``get_args`` level used to stop
    at the container, leaving both this and the attachment gate blind to a list-typed trace field.
    """
    from app.schemas.figure_trace import DerivationTrace, FigureTrace

    seen: set[int] = set()

    def walk(node: object) -> str | None:
        if id(node) in seen:
            return None
        seen.add(id(node))
        if node is FigureTrace:
            return "additive"
        if node is DerivationTrace:
            return "derivation"
        for arg in typing.get_args(node):
            kind = walk(arg)
            if kind is not None:
                return kind
        return None

    return walk(annotation)


def discover_trace_fields() -> dict[tuple[str, str], str]:
    """Ground truth: ``{(model_name, field_name): kind}`` for every trace field present on the models.

    The enforcement test asserts this is a subset of :data:`TRACED_FIGURES` (keyed by response_model +
    field_name) — that is the attachment/registration invariant.
    """
    found: dict[tuple[str, str], str] = {}
    for model in response_models():
        for name, field in model.model_fields.items():
            kind = _trace_kind(field.annotation)
            if kind is not None:
                found[(model.__name__, name)] = kind
    return found
