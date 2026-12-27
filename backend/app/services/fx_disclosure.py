"""Caller-side detection of a missing rate on spent-side aggregates, and the stale-rate flag (D3, D5).

``fx.to_eur`` yields NaN for a currency absent from the loaded rates, so a ``money_agg`` spend fold
that holds one is unanswerable. The fold does not say WHICH currency did it. This helper answers that
**without editing the guarded money path**: it runs an independent per-currency existence query in the
(unguarded) caller and returns whether any non-EUR currency in the same window is missing a rate. It
does no money summation or conversion of its own.

IT WAS WRITTEN FOR THE 1:1 FALLBACK (D5), when ``fx.to_eur`` valued such a currency at 1.0 and the
figure self-declared ``fx_fallback_used``. That fallback is gone (2026-08-14), and the flag with it
from any figure that is withheld (#1729): the envelope board reads the answer to withhold its spent
side, and the safe-to-spend burn no longer asks, because a withheld burn is not a 1:1 count.
"""
from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.transaction import Transaction
from app.schemas.figure_trace import FLAG_STALE_FX_RATE, DerivationTrace, FigureTrace


def mark_stale_fx(traces: Iterable[FigureTrace | DerivationTrace | None], stale: set[str]) -> None:
    """Append ``stale_fx_rate`` to each (non-None) trace's flags when any FX rate is stale (D3).

    ``stale`` is the set from ``fx.stale_currencies``. These are broad money aggregates (net worth,
    income/expenses, buffer, budget available) that fold across every held currency, so if any rate
    is stale the figure may have used it — a conservative, disclosure-safe over-approximation
    (an EUR-only install has an empty ``stale`` set and is never flagged). Idempotent.
    """
    if not stale:
        return
    for trace in traces:
        if trace is not None and FLAG_STALE_FX_RATE not in trace.flags:
            trace.flags.append(FLAG_STALE_FX_RATE)


async def spent_side_fx_fallback(
    session: AsyncSession,
    conditions: list,
    rates: dict[str, float],
) -> bool:
    """True when any transaction matching ``conditions`` is in a non-EUR currency absent from ``rates``.

    That is when ``fx.to_eur`` yields NaN for it, so an EUR aggregate over the same ``conditions`` is
    unanswerable and the caller withholds it (the name is from the 1:1 fallback it once detected; see
    the module docstring). Currency codes are normalised upper-case, matching ``money_agg`` /
    ``net_worth``.
    """
    rows = (
        await session.execute(
            select(Transaction.currency).where(*conditions).group_by(Transaction.currency)
        )
    ).all()
    return any(
        (currency or "EUR").upper() != "EUR" and (currency or "EUR").upper() not in rates
        for (currency,) in rows
    )
