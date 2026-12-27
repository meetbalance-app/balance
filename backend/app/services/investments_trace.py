"""Server-side traced investments total (auditable-numbers).

Sums active investments' ``current_value`` into the installation's base — the figure the dashboard
Investments widget renders — and attaches a :class:`FigureTrace`: one signed step per currency
whose steps reconcile to the total (``trace.reconciles()`` holds). Mirrors the per-currency
valuation in :mod:`app.services.cashflow`, but over the ``Investment`` table instead of
``Transaction``.

EXACT, IN THE BASE (#1849, ADR-0045): each holding is its minor-unit twin, each currency's total is
converted once (`fx.to_base`), and the total is those figures added, so the steps add up to it.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, from_minor
from app.core.timezone import now_local
from app.models.investment import Investment
from app.schemas.figure_trace import CalcStep, FigureTrace, withheld_for_fx
from app.services import exact_figures, fx
from app.services.account_balances import converts_to_base

INVESTMENTS_TOTAL_FIGURE_ID = "dashboard.investments_total"
SPEC_VERSION = "investments_total.v1"


async def compute_investments_total_in_base(
    session: AsyncSession, conversion: exact_figures.Conversion
) -> tuple[Money | None, FigureTrace]:
    """Return ``(total, trace)`` for the current value of active investments, in the base.

    ``None`` when one of those currencies has no quote, or a holding has no figure: the total is
    unanswerable, and the trace names the currency instead — never a 1:1 estimate, which the
    widget beside it refuses on its own copy of the same sum.
    """
    base = conversion.base
    rows = (
        await session.execute(
            select(Investment.currency, Investment.current_value_minor, Investment.current_value).where(
                Investment.is_active.is_(True)
            )
        )
    ).all()

    native: dict[str, Money | None] = {}
    counts: dict[str, int] = {}
    unconvertible: set[str] = set()
    for currency, minor, value in rows:
        code = (currency or base).upper()
        counts[code] = counts.get(code, 0) + 1
        if not converts_to_base(code, *conversion):
            unconvertible.add(code)
            continue
        held = native.get(code, from_minor(0, code))
        figure = exact_figures.stored(minor, value, code)
        native[code] = None if held is None or figure is None else held + figure

    in_base: dict[str, Money] = {}
    for code, total in native.items():
        converted = None if total is None else fx.to_base(total, *conversion)
        if converted is not None:
            in_base[code] = converted
    if unconvertible or len(in_base) < len(native):
        return None, withheld_for_fx(
            INVESTMENTS_TOTAL_FIGURE_ID, SPEC_VERSION, unconvertible, base=base, count=sum(counts.values())
        )

    steps: list[CalcStep] = []
    for code in sorted(in_base):
        n = counts[code]
        held = native[code]
        steps.append(
            CalcStep(
                op=f"sum_investments_{code.lower()}",
                label=(
                    f"Sum of {n} {code} investment value(s)"
                    if code == base
                    else f"Sum of {n} {code} investment value(s), converted to {base}"
                ),
                result=exact_figures.trace_value(in_base[code]),
                count=n,
                currency=base,
                detail=(
                    None
                    if code == base or held is None
                    else {"native_currency": code, "native_amount": exact_figures.trace_value(held)}
                ),
            )
        )

    total = sum(in_base.values(), from_minor(0, base))
    trace = FigureTrace(
        figure_id=INVESTMENTS_TOTAL_FIGURE_ID,
        result=exact_figures.trace_value(total),
        currency=base,
        computed_at=now_local(),
        spec_version=SPEC_VERSION,
        side="server",
        steps=steps,
        flags=[],
    )
    return total, trace
