"""Traced net-worth computation — the single source of truth for "net worth right now".

``compute_net_worth_traced`` computes exactly what ``sync_service.compute_net_worth_eur``
computes (active account balances + investments + crypto + manual assets − manual liabilities,
each converted into the installation's base), but returns the value *together with* a
:class:`FigureTrace` that records how it got there. Keeping one implementation and having
``compute_net_worth_eur`` delegate to it (see the Phase-0 patch to ``sync_service.py``) is what
prevents the headline and the snapshot series from drifting apart — the R1 "same number computed
two ways" class.

EXACT, IN THE INSTALLATION'S BASE (#1849, ADR-0045). ``compute_net_worth_in_base`` reads the money
twins #1847's triggers write (``balance_minor``, ``current_value_minor``, ``balance_eur_minor``) and
folds each step through ``fx.sum_to_base``: every currency's total converted and rounded once,
never a row, into the base ``fx.get_base_currency`` reads. The total is the steps added, and adding
never rounds, so the trace's steps reconcile to it exactly. A currency without a quote gives no
figure: the total is WITHHELD — it is not valued 1:1, not counted as zero — and the trace names the
code.

THE FLOAT VIEW. ``compute_net_worth_traced`` keeps its signature for the callers ADR-0003 still
governs (the dashboard, the daily snapshot, the demo check): its value is the exact total through
the money core's one conversion (``to_float_for_unconverted``), ``None`` where the total is
withheld, and its trace is the exact one's.
"""
from __future__ import annotations

from collections.abc import Iterable
from typing import Any, NamedTuple

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, from_minor, to_float_for_unconverted
from app.core.timezone import now_local
from app.schemas.figure_trace import (
    FLAG_CRYPTO_NEVER_VALUED,
    FLAG_CRYPTO_VALUE_FROZEN,
    CalcStep,
    FigureTrace,
    withheld_for_fx,
    withheld_for_unverified_card,
)

FIGURE_ID = "dashboard.net_worth"
SPEC_VERSION = "net_worth.v1"


class _Step(NamedTuple):
    """One signed component of net worth, before it becomes a :class:`CalcStep`."""

    op: str
    label: str
    figure: Money | None
    rows: int
    detail: dict[str, Any] | None = None


async def compute_net_worth_in_base(session: AsyncSession) -> tuple[Money | None, FigureTrace]:
    """Return current net worth, exactly, in the installation's base, with its computation trace.

    The trace's signed steps sum to the returned value (``trace.reconciles()`` holds, and exactly:
    each step is an exact figure and the total is their sum), and the trace's ``currency`` and every
    step's is the base.

    ``None`` WHEN A HELD CURRENCY HAS NO QUOTE. Net worth folds accounts, investments, crypto and
    manual assets, so one unconvertible amount makes the total unanswerable — and an answer that
    valued it 1:1 would be too low while looking exactly as confident as a correct one. The trace
    is still returned and names the currency that stopped it: that is the case where somebody most
    needs it, because the figure itself is no longer there to reason about.

    THE PERSISTED CALLER REFUSES ON THIS NONE AND NOTHING WIDER (#1626).
    `record_net_worth_snapshot` skips the day when this returns None. It used to ask
    `currencies_valued_without_a_rate` first, which reads every row of every account, so a closed
    account or an old booking in a currency the ECB never publishes stopped the history for good
    although this figure folds neither.
    """
    from app.models.crypto_wallet import CryptoWallet
    from app.models.investment import Investment
    from app.models.manual_asset import LIABILITY_KINDS, ManualAsset
    from app.services import account_balances, fx

    base = await fx.get_base_currency(session)
    quotes = await fx.load_quotes(session)
    coin_prices = await fx.load_coin_prices(session)
    flags: set[str] = set()

    unconvertible: set[str] = set()

    def in_base(rows: Iterable[tuple[int | None, str | None]]) -> Money | None:
        """The rows' sum in the base, each currency's total converted once (`fx.sum_to_base`).

        ``None`` when a row has no figure: a currency without a quote, whose CODE is kept so the
        trace can name it, or a twin no trigger could write (a value that is no whole minor
        amount, an infinity). That withholds the step and the total with it, as the NaN of the
        float fold did, rather than counting the row as zero.
        """
        amounts: list[Money] = []
        whole = True
        for minor, currency in rows:
            code = (currency or base).upper()
            if not account_balances.converts_to_base(code, base, quotes, coin_prices):
                unconvertible.add(code)
                whole = False
            elif minor is None:
                whole = False
            else:
                amounts.append(from_minor(minor, code))
        return fx.sum_to_base(amounts, base, quotes, coin_prices) if whole else None

    steps: list[_Step] = []

    # Active account balances.
    #
    # THIS IS THE SUM THAT DECIDES ASSET-OR-DEBT, and until #410 it did not know the kind existed.
    # A card whose sign the wire never established is refused here rather than folded in: € 250
    # owed, counted as € 250 held, moves this figure by € 500 in the wrong direction and looks
    # exactly as confident as a correct one. `card_balance.measured_money` gives no figure for it,
    # which withholds the step the same way a missing quote does.
    balances = await account_balances.account_balances_in_base(session, base, quotes, coin_prices)
    unconvertible |= set(balances.unconvertible)
    unverified_cards = balances.unverified_cards
    steps.append(
        _Step(
            "sum_accounts",
            f"Sum of {balances.count} active account balance(s)",
            balances.total,
            balances.count,
            # What the accounts that hold money hold, before a card or a loan account owed is
            # taken off: the card's share of what is owned reads it (INV-5, #2825). The exact
            # amount as its decimal string, in the base, as the step is: no second float.
            None if balances.held is None else {"held": str(balances.held.amount)},
        )
    )

    # Active investment current values.
    inv_rows = (
        await session.execute(
            select(Investment.current_value_minor, Investment.currency).where(
                Investment.is_active.is_(True)
            )
        )
    ).tuples().all()
    steps.append(
        _Step(
            "sum_investments",
            f"Sum of {len(inv_rows)} active investment value(s)",
            in_base(inv_rows),
            len(inv_rows),
        )
    )

    # Crypto wallets: the stored value, valued as of the wallet's last sync (not live). Its twin is
    # in the base (#1847; ADR-0045, decision 6: stored history is in the base, which is fixed once
    # there is data), so it is added as it is and never converted.
    crypto_rows = (
        await session.execute(
            select(CryptoWallet.balance_eur_minor, CryptoWallet.last_synced_at).where(
                CryptoWallet.is_active.is_(True)
            )
        )
    ).tuples().all()
    if crypto_rows:
        flags.add(FLAG_CRYPTO_VALUE_FROZEN)
    # A WALLET THAT NEVER SYNCED COUNTS AS 0, AND SAYS SO (#1346). The owner's decision of 23
    # September 2026: it stays in the figure at 0 — withholding the whole net worth over one wallet
    # without a price would hide everything else — but the figure carries its own reservation, in
    # the warning tone, because it can be wrong by an amount. It used to carry only the quiet "valued
    # at the last sync", which is not true of a wallet that has no last sync.
    never_valued = sum(1 for _minor, synced in crypto_rows if synced is None)
    if never_valued:
        flags.add(FLAG_CRYPTO_NEVER_VALUED)
    steps.append(
        _Step(
            "sum_crypto",
            f"Sum of {len(crypto_rows)} crypto wallet value(s)",
            in_base((minor, base) for minor, _synced in crypto_rows),
            len(crypto_rows),
            {"valuation": "as_of_last_wallet_sync", "never_valued": never_valued},
        )
    )

    # Manual assets (add) and manual liabilities (subtract).
    asset_rows = (
        await session.execute(
            select(ManualAsset.kind, ManualAsset.current_value_minor, ManualAsset.currency).where(
                ManualAsset.is_active.is_(True)
            )
        )
    ).tuples().all()
    assets = [(minor, currency) for kind, minor, currency in asset_rows if kind not in LIABILITY_KINDS]
    debts = [(minor, currency) for kind, minor, currency in asset_rows if kind in LIABILITY_KINDS]
    liabilities = in_base(debts)
    steps.append(
        _Step("sum_manual_assets", f"Sum of {len(assets)} manual asset(s)", in_base(assets), len(assets))
    )
    steps.append(
        _Step(
            "subtract_manual_liabilities",
            f"Subtract {len(debts)} manual liability/liabilities",
            None if liabilities is None else from_minor(0, base) - liabilities,
            len(debts),
        )
    )

    if unverified_cards:
        # BEFORE the FX gate below, and that order is the whole of this branch. A step without a
        # figure reaches the gate below too — but it would report the card as a missing rate with no
        # currency to name, which is a true refusal wearing the wrong reason.
        return None, withheld_for_unverified_card(
            FIGURE_ID, SPEC_VERSION, base=base, count=unverified_cards
        )

    figures = [step.figure for step in steps if step.figure is not None]
    if unconvertible or len(figures) < len(steps):
        # One constructor for the withheld shape, so no producer spells it its own way.
        #
        # A step without a figure is the belt: the codes are recorded only for a currency `in_base`
        # or the walk SAW, so a step withheld by any other route — a twin no trigger could write —
        # is caught here rather than shipped. The codes may then be empty, which is correct: the
        # figure is withheld and the trace simply has no currency to name.
        return None, withheld_for_fx(
            FIGURE_ID, SPEC_VERSION, unconvertible, base=base, count=len(steps)
        )

    total = sum(figures, from_minor(0, base))
    trace = FigureTrace(
        figure_id=FIGURE_ID,
        result=to_float_for_unconverted(total.amount),
        currency=base,
        computed_at=now_local(),
        spec_version=SPEC_VERSION,
        side="server",
        steps=[
            CalcStep(
                op=step.op,
                label=step.label,
                result=to_float_for_unconverted(figure.amount),
                count=step.rows,
                currency=base,
                detail=step.detail,
            )
            for step, figure in zip(steps, figures, strict=True)
        ],
        flags=sorted(flags),
    )
    return total, trace


async def compute_net_worth_traced(session: AsyncSession) -> tuple[float | None, FigureTrace]:
    """Return current net worth together with its computation trace: the float view of
    :func:`compute_net_worth_in_base` (#1849), for the callers ADR-0003 still governs.

    The value is the exact total through the money core's one conversion, in the installation's
    base (EUR on every installation until #1851), and it is what callers emit as
    ``dashboard.net_worth``; ``None`` where the total is withheld. The trace is the exact one's.
    """
    total, trace = await compute_net_worth_in_base(session)
    return (None if total is None else to_float_for_unconverted(total.amount)), trace
