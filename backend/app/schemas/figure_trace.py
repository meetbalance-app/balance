"""Figure-trace schema — a machine-checkable record of how a user-facing number was computed.

A :class:`FigureTrace` is emitted *as a return value of the calculation that produces the
number*, not as a separate query. That is the whole point of the pattern: the justification
is the calculation's own output, so it cannot describe a computation other than the one that
ran. Two invariants make it un-lying (both mechanically checkable — see :meth:`FigureTrace.reconciles`):

1. the trace's ``steps`` sum to ``result``, exactly; and
2. ``result`` equals the figure the caller actually emits.

A value is a ``TraceValue`` in its trace's ``currency`` or ``unit`` (ADR-0045, D3): an amount reads
back as the exact figure it was made from (#1849). Where the plaintext lives is where the trace is
produced — today that is the server; if the future E2EE / Balance Cloud tier moves the plaintext to
the browser, the same calc-with-trace runs client-side (``side="client"``) with no server read-path
to the ledger.
"""
from __future__ import annotations

import math
from collections.abc import Iterable
from datetime import datetime
from fractions import Fraction
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.money import decimal_from_json, minor_exponent
from app.core.timezone import now_local
from app.schemas.money import TraceValue

# Self-declared degraded-condition flags. A figure carries these when it was computed under a
# condition that can silently distort it, so the number warns about itself rather than hiding it.
FLAG_CRYPTO_VALUE_FROZEN = "crypto_value_frozen"  # crypto valued from a stored EUR balance as of its last sync
FLAG_CRYPTO_NEVER_VALUED = "crypto_never_valued"  # a wallet that never synced counts as 0 in the figure (#1346)
FLAG_STALE_FX_RATE = "stale_fx_rate"  # reserved (Phase 1): an FX rate used is older than the freshness ceiling
# THE FIGURE WAS NOT COMPUTED, and this names the currencies that stopped it: a flag would say "this
# number was computed under a condition", and there is no number here. The step carrying this op is
# also the one source the card reads for the sentence beside its em-dash, so the screen and the
# trace cannot say different things about the same currency.
OP_FX_RATE_MISSING = "fx_rate_missing"

# THE FIGURE WAS NOT COMPUTED FOR THE OTHER REASON — a card balance whose sign the wire never
# established (#410). It gets its own op rather than borrowing the one above, because the sentence
# a reader needs is a different sentence: no exchange rate will ever arrive to fix this one, and
# the thing that resolves it is the reader telling us what the card actually owes.
OP_CARD_SIGN_UNESTABLISHED = "card_sign_unestablished"
OP_BALANCE_NEVER_MEASURED = "balance_never_measured"
OP_AMOUNT_UNREADABLE = "amount_unreadable"

FLAG_UNCATEGORIZED_RESIDUAL = "uncategorized_residual"  # the uncategorized remainder differs from the actual uncategorized bucket (e.g. legacy split rows), so it may include a reconciliation residual

#: How far an unrounded score may sit from its recomputation: a float sum's last digits, never money.
_FLOAT_SLACK = Fraction(1, 10**9)


def _exact(value: TraceValue) -> Fraction:
    """A trace's number as the decimal it reads back as, for an amount the exact figure it was made
    from; `ValueError` for one that is not finite."""
    return Fraction(decimal_from_json(value))


def _is_money(unit: str) -> bool:
    try:
        minor_exponent(unit)
    except ValueError:
        return False
    return True


def round_half_away_from_zero(value: Fraction, places: int) -> Fraction:
    """``value`` to ``places`` decimals by the one rule (ADR-0045): for a figure that is no amount,
    a runway in tenths of a month, and for the check that recomputes it."""
    scaled = value * 10**places
    whole = math.floor(abs(scaled) + Fraction(1, 2))
    return Fraction(whole if scaled >= 0 else -whole, 10**places)


class CalcStep(BaseModel):
    """A single recorded step in a figure's computation trace."""

    op: str = Field(
        ...,
        description="Stable operation code for this step (e.g. 'sum_accounts'), for client-side labelling.",
    )
    label: str = Field(
        ...,
        description="Human-readable English summary of the step; rendered as data until trace labels are localized.",
    )
    result: TraceValue | None = Field(
        ...,
        description=(
            "Signed contribution of this step to the figure, in `currency` (liabilities are "
            "negative). NULL when this step's own amounts could not be converted."
        ),
    )
    count: int = Field(
        ...,
        description="Number of source rows folded into this step.",
    )
    currency: str = Field(..., description="Currency the step result is expressed in: the installation's base.")
    detail: dict[str, Any] | None = Field(
        default=None,
        description="Optional step-specific diagnostic detail (e.g. per-currency subtotals, valuation basis).",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "op": "sum_accounts",
                "label": "Sum of 3 active account balances",
                "result": 12450.71,
                "count": 3,
                "currency": "USD",
                "detail": None,
            }
        }
    )


class FigureTrace(BaseModel):
    """Machine-checkable record of how one user-facing figure was computed."""

    figure_id: str = Field(
        ...,
        description="Stable identifier of the figure this trace explains (e.g. 'dashboard.net_worth').",
    )
    result: TraceValue | None = Field(
        ...,
        description=(
            "The figure the caller emits; the trace steps reconcile to this value. NULL when the "
            "figure could not be computed at all — see the class docstring."
        ),
    )
    currency: str = Field(..., description="Currency the figure is expressed in: the installation's base.")
    computed_at: datetime = Field(..., description="Timestamp when the figure was computed.")
    spec_version: str = Field(
        ...,
        description="Version of the formula that produced the figure (e.g. 'net_worth.v1').",
    )
    side: str = Field(
        default="server",
        description="Where the calculation ran: 'server' today, 'client' if the plaintext moves browser-side.",
    )
    steps: list[CalcStep] = Field(
        default_factory=list,
        description="Ordered steps whose signed results sum to 'result'.",
    )
    flags: list[str] = Field(
        default_factory=list,
        description="Self-declared degraded conditions under which the figure was computed (e.g. 'crypto_value_frozen').",
    )

    def reconciles(self) -> bool:
        """True when the recorded steps add up to ``result`` exactly: each read back as the decimal
        it is, for an amount the exact figure (#1849), so no tolerance stands between them.

        This is the invariant the enforcement gate (Part 3) checks for every traced figure:
        a trace cannot describe arithmetic different from the number it ships with.

        A WITHHELD FIGURE RECONCILES TRIVIALLY. ``result`` is None when the figure could not be
        computed, and there is then no arithmetic to check — the trace's job in that case is to
        say WHY, not how. `DerivationTrace.recomputes` next door has taken the same position on
        its own None since it was written.
        """
        if self.result is None:
            return True
        # A step without a result beside a figure is a withheld part counted as zero, a trace defect
        # refused here (#2013); so is a number that is not finite.
        if any(step.result is None for step in self.steps):
            return False
        try:
            added = sum((_exact(step.result) for step in self.steps if step.result is not None), Fraction(0))
            return added == _exact(self.result)
        except ValueError:
            return False

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "figure_id": "dashboard.net_worth",
                "result": 84120.50,
                "currency": "USD",
                "computed_at": "2026-07-20T09:30:00",
                "spec_version": "net_worth.v1",
                "side": "server",
                "steps": [
                    {
                        "op": "sum_accounts",
                        "label": "Sum of 3 active account balances",
                        "result": 12450.71,
                        "count": 3,
                        "currency": "USD",
                        "detail": None,
                    },
                    {
                        "op": "sum_investments",
                        "label": "Sum of 2 active investment values",
                        "result": 71669.79,
                        "count": 2,
                        "currency": "USD",
                        "detail": None,
                    },
                ],
                "flags": ["crypto_value_frozen"],
            }
        }
    )


# Some user-facing figures are not additive sums: a ratio (runway = buffer / monthly burn), a
# weighted mean (forecast confidence), a trimmed-mean statistic (robust monthly burn). The additive
# :class:`FigureTrace` invariant ("signed steps sum to result") does not fit them. A
# :class:`DerivationTrace` records the *named operation* over its *named inputs* instead, and — for
# the closed-form operations — is **recomputable**: :meth:`DerivationTrace.recomputes` re-applies the
# operation to the inputs and confirms it reproduces the shipped ``result`` (the same "un-lying"
# guarantee as ``FigureTrace.reconciles``). ``OP_COMPOSITE`` is the honest escape hatch for figures
# with no single closed form (e.g. the financial-health score): the derivation is displayed but not
# machine-verified — formula-correctness stays human review, by design.

def withheld_for_fx(
    figure_id: str, spec_version: str, codes: Iterable[str], *, base: str, count: int = 0
) -> FigureTrace:
    """The trace of a figure that could not be computed because a rate into ``base`` was missing.

    ONE CONSTRUCTOR, because the alternative is every producer spelling the same shape and one of
    them spelling it differently — which is the defect this whole programme keeps finding. The
    result is None, there is exactly one step, and that step names the codes with no rate into the
    base as they are stored ("USDT" too); where the caller saw none (a part withheld upstream), it
    says so rather than naming an empty one.
    """
    named = ", ".join(sorted({c.strip().upper() for c in codes if c.strip()}))
    label = (
        f"No rate from {named} into {base} — this figure cannot be converted"
        if named
        else f"An amount in this figure has no rate into {base} — it cannot be converted"
    )
    return FigureTrace(
        figure_id=figure_id,
        result=None,
        currency=base,
        computed_at=now_local(),
        spec_version=spec_version,
        steps=[
            CalcStep(
                op=OP_FX_RATE_MISSING,
                label=label,
                result=None,
                count=count,
                currency=base,
                detail={"currencies": named},
            )
        ],
    )


def withheld_for_unverified_card(
    figure_id: str, spec_version: str, *, base: str, count: int
) -> FigureTrace:
    """The trace of a figure that could not be computed because a card balance has no sign.

    The sibling of :func:`withheld_for_fx`, and separate for the same reason that one exists: one
    constructor per shape, so no producer spells it its own way. It carries a COUNT and no amount —
    naming the accounts would put a figure in a trace that exists precisely because there is no
    figure, and the amount is the thing we are refusing to state.
    """
    return FigureTrace(
        figure_id=figure_id,
        result=None,
        currency=base,
        computed_at=now_local(),
        spec_version=spec_version,
        steps=[
            CalcStep(
                op=OP_CARD_SIGN_UNESTABLISHED,
                label=(
                    f"{count} card balance(s) arrived without a credit/debit indicator — "
                    "this figure is withheld rather than counting a debt as money held"
                ),
                result=None,
                count=count,
                currency=base,
            )
        ],
    )


def withheld_for_absent_balance(
    figure_id: str, spec_version: str, *, base: str, count: int
) -> FigureTrace:
    """The trace of a figure withheld because an account's balance was never measured (#412).

    The third sibling of :func:`withheld_for_fx`, and separate for the same reason the second one
    is: one constructor per shape, so no producer spells it its own way. Like the card one it
    carries a COUNT and no amount — the stored figure is a NOT NULL placeholder, and putting it in
    a trace that exists because there is no figure would be stating the very thing being refused.
    """
    return FigureTrace(
        figure_id=figure_id,
        result=None,
        currency=base,
        computed_at=now_local(),
        spec_version=spec_version,
        steps=[
            CalcStep(
                op=OP_BALANCE_NEVER_MEASURED,
                label=(
                    f"{count} account balance(s) were never reported by the bank — this figure is "
                    "withheld rather than counting a placeholder as money held"
                ),
                result=None,
                count=count,
                currency=base,
            )
        ],
    )


def withheld_for_unreadable_amount(
    figure_id: str, spec_version: str, *, base: str, count: int
) -> FigureTrace:
    """The fourth sibling of :func:`withheld_for_fx`: a stored amount with no whole-minor-unit twin
    (#1847), a float no trigger could write as one (an infinity). A COUNT and no amount."""
    return FigureTrace(
        figure_id=figure_id,
        result=None,
        currency=base,
        computed_at=now_local(),
        spec_version=spec_version,
        steps=[
            CalcStep(
                op=OP_AMOUNT_UNREADABLE,
                label=(
                    f"{count} stored amount(s) could not be read as an exact figure — this figure "
                    "is withheld rather than counting them as zero"
                ),
                result=None,
                count=count,
                currency=base,
            )
        ],
    )


def withheld_count(trace: FigureTrace | None, op: str) -> int:
    """The count on a withheld trace's step when ``op`` is why it was withheld, else 0."""
    for step in (trace.steps if trace is not None and trace.result is None else []):
        if step.op == op:
            return step.count
    return 0


def codes_withheld_by(trace: FigureTrace | None) -> set[str]:
    """The currencies a withheld trace names, read back off its one step.

    The counterpart of :func:`withheld_for_fx`: one writer, one reader, so the sentence a card
    prints beside its em-dash and the trace behind it cannot say different things.
    """
    for step in (trace.steps if trace else []):
        if step.op == OP_FX_RATE_MISSING:
            named = str((step.detail or {}).get("currencies", ""))
            return {c.strip() for c in named.split(",") if c.strip()}
    return set()

OP_RATIO = "ratio"  # result = numerator / denominator; None when the denominator is ~0
OP_WEIGHTED_SUM = "weighted_sum"  # result = Σ (value × weight) over the inputs
OP_TRIMMED_MEAN = "trimmed_mean"  # result = mean of the inputs not marked detail.dropped
OP_COMPOSITE = "composite"  # bespoke; displayed only, not machine-verified

DERIVATION_OPS = frozenset({OP_RATIO, OP_WEIGHTED_SUM, OP_TRIMMED_MEAN, OP_COMPOSITE})


class DerivationInput(BaseModel):
    """A single named input to a non-additive figure derivation."""

    name: str = Field(..., description="Stable code for the input (e.g. 'buffer'), for client-side labelling.")
    label: str = Field(..., description="Human-readable English name of the input; rendered as data until localized.")
    value: TraceValue | None = Field(..., description=(
        "The input's value, expressed in its own unit. None when it could not be measured — a "
        "currency with no exchange rate. A derivation whose inputs include an absence has no "
        "result to check, and said so by raising: `float` here made the trace stricter than the "
        "figure it explains, so the whole endpoint 500'd on the one reader who needed the "
        "explanation."
    ))
    unit: str = Field(..., description="Unit of value: a currency (the base) | months | days | percent | score | ratio | count.")
    role: str | None = Field(
        default=None,
        description="Role in the formula for operations that need it: 'numerator' | 'denominator'.",
    )
    weight: float | None = Field(
        default=None,
        description="Weight of this input in a weighted_sum derivation (None for other operations).",
    )
    detail: dict[str, Any] | None = Field(
        default=None,
        description="Optional per-input detail, e.g. {'dropped': true} for a trimmed-mean outlier.",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "buffer",
                "label": "Payment-account balance",
                "value": 3200.0,
                "unit": "USD",
                "role": "numerator",
                "weight": None,
                "detail": None,
            }
        }
    )


class DerivationTrace(BaseModel):
    """Machine-checkable record of how a *non-additive* user-facing figure was computed.

    Sibling to :class:`FigureTrace`. Where a ``FigureTrace`` records additive steps that sum to
    ``result``, a ``DerivationTrace`` records an ``operation`` over ``inputs`` that yields ``result``.
    For the closed-form operations (ratio, weighted_sum, trimmed_mean) :meth:`recomputes` re-applies
    the operation and confirms it reproduces the shipped ``result`` — the same un-lying guarantee as
    ``FigureTrace.reconciles``. ``result`` may be ``None`` when the figure is undefined for its
    inputs (e.g. runway when the burn rate is 0). ``result_precision`` records the decimal places
    the shipped ``result`` was rounded to (runway to 0.1 month, burn to cents); ``min_result`` /
    ``max_result`` record any clamp applied after the operation (e.g. per-day floored at 0,
    confidence clamped to [0, 1]).
    """

    figure_id: str = Field(..., description="Stable identifier of the figure this derivation explains.")
    result: TraceValue | None = Field(..., description="The figure the caller emits; None when undefined for these inputs.")
    unit: str = Field(..., description="Unit of the result: months | percent | score | a currency (the base) | days | ratio.")
    operation: str = Field(..., description="The derivation operation: one of DERIVATION_OPS.")
    formula: str = Field(..., description="Human-readable formula, e.g. 'buffer ÷ monthly burn'.")
    computed_at: datetime = Field(..., description="Timestamp when the figure was computed.")
    spec_version: str = Field(..., description="Version of the formula that produced the figure.")
    side: str = Field(default="server", description="Where the calculation ran: 'server' today.")
    result_precision: int | None = Field(
        default=None,
        description="Decimal places the shipped result was rounded to (None if unrounded); used by the self-check.",
    )
    min_result: TraceValue | None = Field(default=None, description="Lower clamp applied after the operation, if any.")
    max_result: TraceValue | None = Field(default=None, description="Upper clamp applied after the operation, if any.")
    inputs: list[DerivationInput] = Field(default_factory=list, description="The named inputs to the derivation.")
    flags: list[str] = Field(
        default_factory=list,
        description="Self-declared degraded conditions under which the figure was computed.",
    )

    def _raw(self) -> Fraction | None:
        """Re-apply ``operation`` to ``inputs``, exactly, on the decimals they read back as
        (`_exact`); None when the operation is undefined for them.

        An input of ``None`` makes the operation undefined in exactly the same way a zero
        denominator does — there is nothing to recompute, so the check has nothing to disagree
        with and ``recomputes()`` confirms the result is absent too.

        SO DOES AN INPUT THAT IS NOT A NUMBER, the shape a withheld float amount arrives in: the
        clamps in :meth:`recomputes` would absorb its ``NaN`` (``max(0.0, nan)`` is ``0.0``).
        """
        if any(i.value is None or not math.isfinite(i.value) for i in self.inputs):
            return None
        if self.operation == OP_RATIO:
            num = next((i for i in self.inputs if i.role == "numerator"), None)
            den = next((i for i in self.inputs if i.role == "denominator"), None)
            if num is None or den is None or num.value is None or den.value is None:
                return None
            # Undefined only for a denominator of zero, which exact numbers tell without a tolerance.
            denominator = _exact(den.value)
            return None if denominator == 0 else _exact(num.value) / denominator
        if self.operation == OP_WEIGHTED_SUM:
            return sum(
                # nan-ok: the finiteness guard at the top of this method has already returned None.
                (_exact(i.value or 0.0) * _exact(i.weight or 0.0) for i in self.inputs), Fraction(0)
            )
        if self.operation == OP_TRIMMED_MEAN:
            kept = [
                _exact(i.value) for i in self.inputs
                if i.value is not None and not (i.detail and i.detail.get("dropped"))
            ]
            return sum(kept, Fraction(0)) / len(kept) if kept else Fraction(0)
        return None  # OP_COMPOSITE and unknown ops are not machine-recomputed

    def recomputes(self) -> bool:
        """True when re-applying ``operation`` to ``inputs`` reproduces the shipped ``result``.

        This is the derivation analogue of :meth:`FigureTrace.reconciles` — the invariant the
        enforcement gate (Part 3) checks. ``OP_COMPOSITE`` returns True unconditionally: it is a
        display-only derivation whose formula-correctness is human-reviewed, not machine-verified.

        BY THE ONE RULE (ADR-0045, #1849): the exact recomputation is rounded to ``result_precision``
        a half away from zero (`round_half_away_from_zero`), as the figures it checks are, and a
        rounded figure or an amount must then be the shipped one exactly. Only an unrounded score,
        a float sum of floats, may differ in a float's last digits (``_FLOAT_SLACK``).
        """
        if self.operation == OP_COMPOSITE:
            return True
        try:
            raw = self._raw()
            if raw is None:
                return self.result is None
            if self.result is None:
                return False
            expected = (
                raw
                if self.result_precision is None
                else round_half_away_from_zero(raw, self.result_precision)
            )
            if self.min_result is not None:
                expected = max(_exact(self.min_result), expected)
            if self.max_result is not None:
                expected = min(_exact(self.max_result), expected)
            shipped = _exact(self.result)
        except ValueError:
            # A clamp, weight or result that is not finite: no real number to compare.
            return False
        if self.result_precision is not None or _is_money(self.unit):
            return expected == shipped
        return abs(expected - shipped) <= _FLOAT_SLACK

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "figure_id": "dashboard.runway",
                "result": 1.5,
                "unit": "months",
                "operation": "ratio",
                "formula": "buffer ÷ monthly burn",
                "computed_at": "2026-07-20T09:30:00",
                "spec_version": "runway.v1",
                "side": "server",
                "result_precision": 1,
                "min_result": None,
                "max_result": None,
                "inputs": [
                    {"name": "buffer", "label": "Payment-account balance", "value": 3200.0, "unit": "USD", "role": "numerator"},
                    {"name": "monthly_burn", "label": "Robust monthly spending", "value": 2100.0, "unit": "USD", "role": "denominator"},
                ],
                "flags": [],
            }
        }
    )
