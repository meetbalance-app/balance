"""Safe-to-spend + cashflow runway (F4).

Pure computation kept separate from the endpoint so it is trivially testable.
The definition is intentionally explicit:

- ``buffer``            — current balance of payment accounts (savings, cards and broker cash excluded).
- ``upcoming_bills``    — known recurring bills still due before month end.
- ``card_balances_due`` — what is open on the credit cards (#1824), money already spent.
- ``safe_to_spend``     — ``buffer - upcoming_bills - card_balances_due``: what can be spent now
  without falling short on the bills we already know are coming this month, or on the cards.
- ``per_day``           — ``safe_to_spend`` spread over the remaining days (≥0).
- ``runway_months``     — how long the buffer lasts at the robust monthly burn rate.

EXACT, IN THE INSTALLATION'S BASE (#1849, ADR-0045). :func:`build_safe_to_spend_in_base` and
:func:`build_safe_to_spend_traced_in_base` take the money operands as `Money` in the base and
compute with them exactly: safe to spend is the subtraction, which never rounds, so the trace's
steps add up to it to the last minor unit and no rounding has to be absorbed; the daily allowance is
the one division, rounded once (`money.divide`), a half away from zero. The runway is a ratio, not
an amount (ADR-0045, decision 7), and stays a float, to one decimal. The traces' values are numbers
in their unit, the base for an amount (D3).
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction

from app.core.money import (
    Money,
    divide,
    from_minor,
    minor_exponent,
    to_float_for_unconverted,
    to_minor,
)
from app.schemas.figure_trace import (
    OP_AMOUNT_UNREADABLE,
    OP_BALANCE_NEVER_MEASURED,
    OP_RATIO,
    OP_TRIMMED_MEAN,
    CalcStep,
    DerivationInput,
    DerivationTrace,
    FigureTrace,
    round_half_away_from_zero,
    withheld_count,
    withheld_for_absent_balance,
    withheld_for_fx,
    withheld_for_unreadable_amount,
    withheld_for_unverified_card,
)
from app.schemas.money import TraceValue

FIGURE_ID = "dashboard.safe_to_spend"
# v2 (#1824): the open credit-card balance is subtracted, as a step of its own.
SPEC_VERSION = "safe_to_spend.v2"

RUNWAY_FIGURE_ID = "dashboard.runway"
RUNWAY_SPEC_VERSION = "runway.v1"
PER_DAY_FIGURE_ID = "dashboard.per_day"
PER_DAY_SPEC_VERSION = "per_day.v1"
MONTHLY_BURN_FIGURE_ID = "dashboard.monthly_burn"
MONTHLY_BURN_SPEC_VERSION = "monthly_burn.v1"


@dataclass(frozen=True)
class SafeToSpendInBase:
    """Every money member is nullable, and all of them fall together.

    The card is one arithmetic chain — buffer − bills − card balances, divided by the days left — so
    a buffer, a bill OR a card that could not be measured makes each figure below it unanswerable
    too. Withholding them is the point: this is the card that says how much room there is, and a
    total that came out too low would tell the reader they have less than they do.
    `remaining_days` is a calendar fact and survives. The amounts are `Money` in ``base`` (#1849);
    the runway is a ratio, in months.
    """

    base: str
    buffer: Money | None
    upcoming_bills: Money | None
    card_balances_due: Money | None
    safe_to_spend: Money | None
    remaining_days: int
    per_day: Money | None
    monthly_burn: Money | None
    runway_months: float | None


def _runway_months(buffer: Money | None, burn: Money | None) -> float | None:
    """How many months the buffer lasts at the burn: a ratio, to one decimal as its trace rounds.

    It divides the buffer by the burn and needs neither bills nor cards, so it survives a missing
    bill or card — but not a missing buffer or an unmeasurable burn, and not a burn of zero."""
    if buffer is None or burn is None or burn.amount <= 0:
        return None
    months = round_half_away_from_zero(Fraction(buffer.amount) / Fraction(burn.amount), 1)
    return float(months)


def build_safe_to_spend_in_base(
    *,
    base: str,
    buffer: Money | None,
    upcoming_bills: Money | None,
    remaining_days: int,
    monthly_burn: Money | None,
    card_balances_due: Money | None,
) -> SafeToSpendInBase:
    """The card's figures, exactly, in ``base``: every amount operand `Money` of ``base``, ``None``
    where it is withheld (#1849)."""
    if buffer is None or upcoming_bills is None or card_balances_due is None:
        # NOT ZERO. Zero is a valid balance, so a zero here is the one wrong answer nobody would
        # question — which is exactly why the absence has to stay an absence.
        return SafeToSpendInBase(
            base=base,
            buffer=buffer,
            upcoming_bills=upcoming_bills,
            card_balances_due=card_balances_due,
            safe_to_spend=None,
            remaining_days=remaining_days,
            per_day=None,
            monthly_burn=monthly_burn,
            runway_months=_runway_months(buffer, monthly_burn),
        )
    safe = buffer - upcoming_bills - card_balances_due
    return SafeToSpendInBase(
        base=base,
        buffer=buffer,
        upcoming_bills=upcoming_bills,
        card_balances_due=card_balances_due,
        safe_to_spend=safe,
        remaining_days=remaining_days,
        per_day=(
            divide(safe, remaining_days)
            if remaining_days > 0 and safe.amount > 0
            else from_minor(0, base)
        ),
        monthly_burn=monthly_burn,
        runway_months=_runway_months(buffer, monthly_burn),
    )


def _trace_value(figure: Money | None) -> TraceValue | None:
    """An amount as a trace carries it: a number in its unit, None where it is withheld (D3)."""
    return None if figure is None else to_float_for_unconverted(figure.amount)


def build_safe_to_spend_traced_in_base(
    *,
    base: str,
    buffer: Money | None,
    upcoming_bills: Money | None,
    remaining_days: int,
    monthly_burn: Money | None,
    card_balances_due: Money | None,
    computed_at: datetime,
    buffer_account_count: int = 0,
    bills_count: int = 0,
    unconvertible: Iterable[str] = (),
    card_count: int = 0,
    cards_sign_unestablished: int = 0,
    cards_never_measured: int = 0,
    cards_unreadable: int = 0,
    buffer_trace: FigureTrace | None = None,
) -> tuple[SafeToSpendInBase, FigureTrace]:
    """Safe-to-spend result, exactly, in ``base``, together with a reconciling :class:`FigureTrace`
    (#1849).

    The headline ``safe_to_spend`` is ``buffer - upcoming_bills - card_balances_due``, exactly. The
    trace's signed steps are those operands, the card's own fields, and they add up to the headline
    to the last minor unit: subtracting never rounds, so there is no rounding to absorb, and the
    ``rounding_adjustment`` step the float arithmetic needed is never written. The card step is there
    only when there is a card (#1824): without one the steps are the buffer and the bills, as in v1.

    A currency the buffer, a bill or a card cannot convert is withheld (``unconvertible``), never
    valued 1:1, so the trace carries no fallback flag (#1729, #1783). A buffer (``buffer_trace``) or a
    card withheld for its own balance is named by the refusal that stopped it: never measured (#412),
    a sign nobody established (#410) or a stored amount with no exact figure (#1847).
    """
    res = build_safe_to_spend_in_base(
        base=base,
        buffer=buffer,
        upcoming_bills=upcoming_bills,
        remaining_days=remaining_days,
        monthly_burn=monthly_burn,
        card_balances_due=card_balances_due,
    )
    if res.safe_to_spend is None:
        codes = list(unconvertible)
        never_measured = cards_never_measured + withheld_count(buffer_trace, OP_BALANCE_NEVER_MEASURED)
        unreadable = cards_unreadable + withheld_count(buffer_trace, OP_AMOUNT_UNREADABLE)
        if not codes and never_measured:
            return res, withheld_for_absent_balance(
                FIGURE_ID, SPEC_VERSION, base=base, count=never_measured
            )
        if not codes and cards_sign_unestablished:
            return res, withheld_for_unverified_card(
                FIGURE_ID, SPEC_VERSION, base=base, count=cards_sign_unestablished
            )
        if not codes and unreadable:
            return res, withheld_for_unreadable_amount(FIGURE_ID, SPEC_VERSION, base=base, count=unreadable)
        return res, withheld_for_fx(
            FIGURE_ID, SPEC_VERSION, codes, base=base, count=buffer_account_count + bills_count + card_count
        )

    # Every operand is proven present by the early return above; the asserts say so to the reader
    # and to the type checker in the same line.
    assert res.safe_to_spend is not None and res.buffer is not None
    assert res.upcoming_bills is not None and res.card_balances_due is not None
    steps: list[CalcStep] = [
        CalcStep(
            op="buffer",
            label=f"Payment-account balance across {buffer_account_count} account(s), savings and broker cash excluded",
            result=to_float_for_unconverted(res.buffer.amount),
            count=buffer_account_count,
            currency=base,
        ),
        CalcStep(
            op="upcoming_bills",
            label=f"Subtract {bills_count} known recurring bill(s) still due this month",
            result=-to_float_for_unconverted(res.upcoming_bills.amount),
            count=bills_count,
            currency=base,
            detail={"basis": "projected_recurring_bills"},
        ),
    ]
    if card_count:
        steps.append(
            CalcStep(
                op="card_balances_due",
                label=f"Subtract the open balance on {card_count} credit card(s)",
                result=-to_float_for_unconverted(res.card_balances_due.amount),
                count=card_count,
                currency=base,
                detail={"basis": "open_card_balances"},
            )
        )

    trace = FigureTrace(
        figure_id=FIGURE_ID,
        result=to_float_for_unconverted(res.safe_to_spend.amount),
        currency=base,
        computed_at=computed_at,
        spec_version=SPEC_VERSION,
        side="server",
        steps=steps,
        flags=[],
    )
    return res, trace


def build_runway_traced(
    *,
    base: str,
    buffer: Money | None,
    monthly_burn: Money | None,
    runway_months: float | None,
    computed_at: datetime,
) -> DerivationTrace:
    """Reconciling derivation for the cashflow runway (buffer ÷ monthly burn), in months.

    A ratio, not an additive sum: the two operands are recorded as named inputs (numerator =
    buffer, denominator = monthly burn) and :meth:`DerivationTrace.recomputes` confirms that their
    ratio to a tenth by the one rule (`_runway_months`) is ``runway_months``, None at no burn. The
    inputs carry the buffer and burn used for the division, so the self-check is exact despite the
    0.1-month rounding of the result. Both operands are in ``base``, so the ratio is currency-clean.

    A burn (denominator) holding a currency with no rate is withheld, not counted 1:1, so it raises
    no flag (#1729).
    """
    return DerivationTrace(
        figure_id=RUNWAY_FIGURE_ID,
        result=runway_months,
        unit="months",
        operation=OP_RATIO,
        formula="buffer ÷ monthly burn",
        computed_at=computed_at,
        spec_version=RUNWAY_SPEC_VERSION,
        side="server",
        result_precision=1,
        inputs=[
            DerivationInput(
                name="buffer",
                label="Payment-account balance (savings and broker cash excluded)",
                value=_trace_value(buffer),
                unit=base,
                role="numerator",
            ),
            DerivationInput(
                name="monthly_burn",
                label="Robust monthly spending (6-month trimmed mean)",
                value=_trace_value(monthly_burn),
                unit=base,
                role="denominator",
            ),
        ],
        flags=[],
    )


def build_per_day_traced(
    *,
    base: str,
    safe: Money | None,
    remaining_days: int,
    per_day: Money | None,
    computed_at: datetime,
) -> DerivationTrace:
    """Reconciling derivation for the daily allowance (safe-to-spend ÷ remaining days, floored at 0).

    A ratio floored at zero: :meth:`DerivationTrace.recomputes` confirms
    ``per_day == max(0, round(safe / remaining_days))`` to the base's decimals. The numerator is
    safe to spend (buffer − upcoming bills − card balances due); the denominator is the day count,
    which is never zero from the caller (it includes today).
    """
    return DerivationTrace(
        figure_id=PER_DAY_FIGURE_ID,
        result=_trace_value(per_day),
        unit=base,
        operation=OP_RATIO,
        formula="safe-to-spend ÷ remaining days (floored at 0)",
        computed_at=computed_at,
        spec_version=PER_DAY_SPEC_VERSION,
        side="server",
        result_precision=minor_exponent(base),
        min_result=0.0,
        inputs=[
            DerivationInput(
                name="safe_to_spend",
                label="Safe to spend (buffer minus upcoming bills and card balances due)",
                value=_trace_value(safe),
                unit=base,
                role="numerator",
            ),
            DerivationInput(
                name="remaining_days",
                label="Days remaining in the month (including today)",
                value=float(remaining_days),
                unit="days",
                role="denominator",
            ),
        ],
        flags=[],
    )


def build_monthly_burn_traced(
    *,
    base: str,
    monthly_values: Mapping[str, Money | None],
    monthly_burn: Money | None,
    computed_at: datetime,
) -> DerivationTrace:
    """Reconciling derivation for robust monthly burn (6-month trimmed mean of expenses).

    Not an additive sum: the per-month expense totals are the inputs and the robust burn is their
    **trimmed** mean — when 5+ months have spending the lowest and highest month are dropped
    (marked ``detail.dropped``), then the rest are averaged (mirrors
    ``forecast._baseline_expenses_in_base``). :meth:`DerivationTrace.recomputes` averages the
    non-dropped inputs and confirms the mean, to the base's decimals, is ``monthly_burn``.

    The month count reflects only months **with** spending — a zero-expense month produces no
    group and is absent — so the trim threshold and divisor use N ≤ 6, not a hard-coded 6.
    A month holding a currency with no rate is withheld (None), and so is the burn: nothing is
    counted 1:1 (#1729).
    """
    # Mirror the baseline's trim: when 5+ months are present drop exactly one lowest and one highest
    # month (by position, so ties drop only one element). A withheld month means there was no trim:
    # the baseline refuses such a series whole, and the drawer must not name two months outliers.
    measured = {month: total for month, total in monthly_values.items() if total is not None}
    if len(measured) < len(monthly_values):
        dropped_keys: set[str] = set()
    else:
        ordered = sorted(measured.items(), key=lambda kv: to_minor(kv[1]))
        dropped_keys = {ordered[0][0], ordered[-1][0]} if len(ordered) >= 5 else set()
    inputs = [
        DerivationInput(
            name=month,
            label=f"Expenses in {month}" + (" (dropped as an outlier)" if month in dropped_keys else ""),
            value=_trace_value(total),
            unit=base,
            detail={"dropped": True} if month in dropped_keys else None,
        )
        for month, total in sorted(monthly_values.items())  # chronological order for display
    ]
    return DerivationTrace(
        figure_id=MONTHLY_BURN_FIGURE_ID,
        result=_trace_value(monthly_burn),
        unit=base,
        operation=OP_TRIMMED_MEAN,
        formula="mean of monthly expenses (lowest & highest month dropped when 5+ months)",
        computed_at=computed_at,
        spec_version=MONTHLY_BURN_SPEC_VERSION,
        side="server",
        result_precision=minor_exponent(base),
        inputs=inputs,
        flags=[],
    )
