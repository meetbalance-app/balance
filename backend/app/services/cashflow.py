"""Traced income / expenses / net-cashflow computation for the dashboard KPIs.

Each figure is returned *together with* a :class:`FigureTrace` recording how it was
derived — the same pattern as :mod:`app.services.net_worth`. The two enforcement
invariants hold (see :meth:`FigureTrace.reconciles`): the trace's signed steps sum to
``result``, and ``result`` is the number the endpoint emits.

Design (deliberately different from net_worth's "make the legacy path delegate"):
``money_agg.sum_amount_in_base`` — a guarded money helper — stays the **authoritative** producer
of the emitted income/expense total. This module does not re-implement that sum as a new source of
truth; it takes the authoritative total and builds the per-currency ``steps`` from a *separate*
read-only grouped query, then reconciliation-gates them against the authoritative total. So the
guarded money path is unchanged, and a breakdown that ever disagreed with it would be caught (the
trace degrades to a single summary step and logs, never ships a lying breakdown).

EXACT, IN THE INSTALLATION'S BASE (#1849, ADR-0045). :func:`compute_cashflow_in_base` reads the
``amount_minor`` twins #1847's triggers write: each currency's total is summed as an integer and
converted once (`fx.to_base`), into the base `fx.get_base_currency` reads — the rule
`money_agg.sum_amount_in_base` folds its total by, so the steps are the total's own terms and the
gate between them is exact, with no tolerance. A currency without a quote, or a row whose twin is
missing, gives no figure: the figure is withheld (``withheld_for_fx`` names the currency), never
valued 1:1 and never counted as zero. Net cashflow is ``income − expenses``, which never rounds;
its trace is the two signed operands.
"""
from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, from_minor, to_float_for_unconverted
from app.core.timezone import now_local
from app.models.transaction import Transaction
from app.schemas.figure_trace import (
    CalcStep,
    FigureTrace,
    codes_withheld_by,
    withheld_for_fx,
)
from app.services import account_balances, fx, money_agg

logger = logging.getLogger(__name__)

INCOME_FIGURE_ID = "dashboard.income"
EXPENSES_FIGURE_ID = "dashboard.expenses"
CASHFLOW_FIGURE_ID = "dashboard.cashflow"
#: ONE SPEC VERSION PER QUANTITY, not per module (#892). `figureDefinition` keys the explanation
#: panel on the spec version, so three figures sharing one version can only be given one glossary
#: entry between them — and that entry is titled "Cashflow", which is the wrong sentence over an
#: income tile ("Income minus expenses over the period you chose"). A panel that names the wrong
#: quantity is worse than no panel, so income and expenses were left plain in #877 and #880. They
#: are one computation family and three different STATEMENTS, and a spec version records the
#: statement.
SPEC_VERSIONS = {
    INCOME_FIGURE_ID: "income.v1",
    EXPENSES_FIGURE_ID: "expenses.v1",
    CASHFLOW_FIGURE_ID: "cashflow.v1",
}


@dataclass
class CashflowInBase:
    """The three dashboard cashflow KPIs, exactly, in the installation's base, with their traces.

    ``None`` where a figure is withheld — see :func:`_traced_total`."""

    income: Money | None
    expenses: Money | None
    cashflow: Money | None
    income_trace: FigureTrace
    expense_trace: FigureTrace
    cashflow_trace: FigureTrace


async def _per_currency_steps(
    session: AsyncSession,
    conditions: list,
    base: str,
    quotes: Mapping[str, Decimal],
    coin_prices: Mapping[str, Decimal] | None,
    *,
    absolute: bool,
    op_prefix: str,
    noun: str,
) -> tuple[list[CalcStep], Money | None, set[str], int]:
    """Build per-currency ``CalcStep``s for a transaction-amount total.

    Returns ``(steps, breakdown_total, unconvertible, rows)``. Rows are grouped by
    ``Transaction.currency`` (matching ``money_agg``), then merged by the *normalised* upper-case
    currency code so a stray lower-case ``"usd"`` and ``"USD"`` fold into one step (and one stable
    ``op`` / React key). Each code's twins are added as integers and the total converted once.
    A code without a quote goes into ``unconvertible`` and the breakdown total is ``None``; so is
    it for a code with a row whose twin is missing, which SQL's ``SUM`` would pass over.
    """
    minor = Transaction.amount_minor
    value = func.abs(minor) if absolute else minor
    rows = (
        await session.execute(
            select(Transaction.currency, func.sum(value), func.count(), func.count(minor))
            .where(*conditions)
            .group_by(Transaction.currency)
        )
    ).all()

    per_code_minor: dict[str, int | None] = {}
    per_code_count: dict[str, int] = {}
    for cur, s, n, twins in rows:
        code = (cur or base).upper()
        held = per_code_minor.get(code, 0)
        per_code_minor[code] = None if held is None or twins != n else held + int(s or 0)
        per_code_count[code] = per_code_count.get(code, 0) + int(n or 0)

    steps: list[CalcStep] = []
    unconvertible: set[str] = set()
    total: Money | None = from_minor(0, base)
    for code in sorted(per_code_minor):
        n = per_code_count[code]
        native_minor = per_code_minor[code]
        if not account_balances.converts_to_base(code, base, quotes, coin_prices):
            unconvertible.add(code)
            total = None
            continue
        if native_minor is None:
            total = None
            continue
        native = from_minor(native_minor, code)
        converted = fx.to_base(native, base, quotes, coin_prices)
        assert converted is not None  # `converts_to_base` answered for this code just above
        if code == base:
            label = f"Sum of {n} {base} {noun} transaction(s)"
            detail = None
        else:
            label = f"Sum of {n} {code} {noun} transaction(s), converted to {base}"
            detail = {
                "native_currency": code,
                "native_amount": to_float_for_unconverted(native.amount),
            }
        steps.append(
            CalcStep(
                op=f"{op_prefix}_{code.lower()}",
                label=label,
                result=to_float_for_unconverted(converted.amount),
                count=n,
                currency=base,
                detail=detail,
            )
        )
        if total is not None:
            total += converted
    return steps, total, unconvertible, sum(per_code_count.values())


async def _traced_total(
    session: AsyncSession,
    conditions: list,
    base: str,
    quotes: Mapping[str, Decimal],
    coin_prices: Mapping[str, Decimal] | None,
    *,
    absolute: bool,
    figure_id: str,
    op_prefix: str,
    noun: str,
) -> tuple[Money | None, FigureTrace]:
    """Authoritative total in the base (via the guarded ``money_agg`` helper) + its per-currency
    trace.

    ``None`` when a currency in this period has no quote, or a row no twin: `money_agg` withholds
    the authoritative total, and saying so is the only honest answer. A period that contains no
    such currency is untouched — the refusal lands on the sum that actually holds it.

    The emitted number is ``money_agg.sum_amount_in_base`` unchanged. The per-currency steps come
    from an independent breakdown query and are reconciliation-gated against that total, exactly:
    both are each currency's total converted once and added, so they are equal to the last minor
    unit. If they ever are not, the trace degrades to one summary step and logs, so it can never
    ship a breakdown that describes a different number.
    """
    authoritative = await money_agg.sum_amount_in_base(
        session, conditions, base, quotes, coin_prices, absolute=absolute
    )
    steps, breakdown_total, unconvertible, rows = await _per_currency_steps(
        session,
        conditions,
        base,
        quotes,
        coin_prices,
        absolute=absolute,
        op_prefix=op_prefix,
        noun=noun,
    )
    if unconvertible or authoritative is None:
        # The breakdown names the codes; `authoritative is None` is the belt, because `money_agg`
        # withholds the total whether or not the breakdown query saw the same rows.
        return None, withheld_for_fx(
            figure_id, SPEC_VERSIONS[figure_id], unconvertible, base=base, count=rows
        )
    if breakdown_total != authoritative:
        # No figures in the line (#1722): the two sums are the reader's money.
        logger.warning(
            "cashflow trace breakdown did not reconcile with the authoritative total for %s; "
            "shipping a single summary step",
            figure_id,
        )
        steps = [
            CalcStep(
                op=f"{op_prefix}_total",
                label=f"Total {noun} (per-currency breakdown unavailable)",
                result=to_float_for_unconverted(authoritative.amount),
                count=rows,
                currency=base,
            )
        ]
    trace = FigureTrace(
        figure_id=figure_id,
        result=to_float_for_unconverted(authoritative.amount),
        currency=base,
        computed_at=now_local(),
        spec_version=SPEC_VERSIONS[figure_id],
        side="server",
        steps=steps,
        flags=[],
    )
    return authoritative, trace


async def compute_cashflow_in_base(
    session: AsyncSession,
    *,
    base_conditions: list,
    base: str,
    quotes: Mapping[str, Decimal],
    coin_prices: Mapping[str, Decimal] | None = None,
) -> CashflowInBase:
    """Income, expenses and net cashflow over ``base_conditions``, exactly, in ``base``, each with a
    reconciling trace.

    ``base_conditions`` is the shared period + external-cashflow filter (direction is added here:
    ``amount > 0`` for income, ``amount < 0`` for expenses). ``quotes`` and ``coin_prices`` are
    `fx.load_quotes` and `fx.load_coin_prices`, as `fx.to_base` takes them. Net cashflow = income −
    expenses; its trace is the two signed operands (``+income``, ``−expenses``) and it carries the
    union of the two figures' degraded-condition flags.
    """
    income, income_trace = await _traced_total(
        session,
        [*base_conditions, Transaction.amount > 0],
        base,
        quotes,
        coin_prices,
        absolute=False,
        figure_id=INCOME_FIGURE_ID,
        op_prefix="income",
        noun="income",
    )
    expenses, expense_trace = await _traced_total(
        session,
        [*base_conditions, Transaction.amount < 0],
        base,
        quotes,
        coin_prices,
        absolute=True,
        figure_id=EXPENSES_FIGURE_ID,
        op_prefix="expense",
        noun="expense",
    )
    income_count = sum(st.count for st in income_trace.steps)
    expense_count = sum(st.count for st in expense_trace.steps)
    if income is None or expenses is None:
        # A difference of two figures is only as answerable as its operands. The codes come from
        # whichever side could not be converted, so the sentence beside the dash names the real one.
        codes = codes_withheld_by(income_trace) | codes_withheld_by(expense_trace)
        withheld = withheld_for_fx(
            CASHFLOW_FIGURE_ID,
            SPEC_VERSIONS[CASHFLOW_FIGURE_ID],
            codes,
            base=base,
            count=income_count + expense_count,
        )
        return CashflowInBase(
            income=income,
            expenses=expenses,
            cashflow=None,
            income_trace=income_trace,
            expense_trace=expense_trace,
            cashflow_trace=withheld,
        )

    cashflow = income - expenses
    cashflow_trace = FigureTrace(
        figure_id=CASHFLOW_FIGURE_ID,
        result=to_float_for_unconverted(cashflow.amount),
        currency=base,
        computed_at=now_local(),
        spec_version=SPEC_VERSIONS[CASHFLOW_FIGURE_ID],
        side="server",
        steps=[
            CalcStep(
                op="income",
                label="Total income for the period",
                result=to_float_for_unconverted(income.amount),
                count=income_count,
                currency=base,
            ),
            CalcStep(
                op="expenses",
                label="Total expenses for the period",
                result=-to_float_for_unconverted(expenses.amount),
                count=expense_count,
                currency=base,
            ),
        ],
        flags=sorted(set(income_trace.flags) | set(expense_trace.flags)),
    )
    return CashflowInBase(
        income=income,
        expenses=expenses,
        cashflow=cashflow,
        income_trace=income_trace,
        expense_trace=expense_trace,
        cashflow_trace=cashflow_trace,
    )
