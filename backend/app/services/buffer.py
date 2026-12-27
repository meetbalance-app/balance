"""Traced spendable-buffer computation for the Safe-to-spend card.

``compute_buffer_in_base`` returns the buffer (balance of active payment accounts, manual savings
excluded, each currency converted into the installation's base) *together with* a
:class:`FigureTrace` recording its per-currency composition — the same pattern as
:mod:`app.services.net_worth` and :mod:`app.services.cashflow`. The two enforcement invariants hold
(see :meth:`FigureTrace.reconciles`): the trace's signed steps sum to ``result``, and ``result`` is
the number the endpoint emits as ``SafeToSpend.buffer``.

Design (same as ``cashflow``, deliberately different from ``net_worth``'s "make the legacy path
delegate"): ``money_agg.sum_by_currency_in_base`` — the guarded money helper — stays the
**authoritative** producer of the emitted total. This module does not re-implement that sum as a
new source of truth; it takes the authoritative total and builds the per-currency ``steps`` from an
independent grouped query, then reconciliation-gates them against the authoritative total. So the
guarded money path is unchanged, and a breakdown that ever disagreed with it degrades to a single
summary step and logs — it can never ship a lying breakdown.

EXACT, IN THE INSTALLATION'S BASE (#1849, ADR-0045). The buffer reads the ``balance_minor`` twins
#1847's triggers write: each currency's total is summed as an integer and converted once
(`fx.to_base`), into the base `fx.get_base_currency` reads — the rule `money_agg` folds the
authoritative total by, so the gate between the two is exact, with no tolerance. A payment-account
currency without a quote, or a twin no trigger could write, gives no figure: the buffer is
WITHHELD, never valued 1:1 and never counted as zero. The card balances due
(:func:`compute_card_balances_due_in_base`) put each card through ``card_balance.measured_money``;
each card's line is converted once on its own, and the total is each currency's total converted
once (ADR-0045, decision 4), so a line and the total are each rounded once and need not add up to
the last cent between them.

Definitional note (pre-existing): "savings excluded" excludes only accounts TYPED as savings
(``manual_account_kind == "savings"``). An account the sync could not type has
``manual_account_kind IS NULL`` and is therefore included, because a NULL cannot be distinguished
from a checking account. The trace records what the buffer actually sums, matching the endpoint's
own definition.

BROKER CASH IS EXCLUDED for a third reason (#416): it is a waiting room. The money stands at
the broker to be invested, so counting it as spendable reports a plan as slack — and unlike
savings there is not even a goal to measure it against, by the designer's own ruling.

CARDS ARE EXCLUDED TOO, and for a different reason than savings (#126). Savings is money you have
and chose not to spend; a card balance is money you have already SPENT and not yet settled. What is
open on a card is set aside BESIDE the buffer instead (#1824): :func:`compute_card_balances_due_in_base`.

A DEBIT THE BANK HAS NOT BOOKED is off at once (#2005): the stored balance is the booked one.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from types import MappingProxyType

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, from_minor, to_float_for_unconverted, to_minor
from app.core.timezone import now_local
from app.models.account import Account
from app.schemas.figure_trace import (
    CalcStep,
    FigureTrace,
    withheld_for_absent_balance,
    withheld_for_fx,
    withheld_for_unreadable_amount,
)
from app.services import account_balances, card_balance, fx, money_agg, same_booking
from app.services.category_memory import normalize_iban, normalize_name

logger = logging.getLogger(__name__)

FIGURE_ID = "dashboard.buffer"
SPEC_VERSION = "buffer.v1"
#: Not a `buffer_` step (#2005): the panel reads that suffix as a currency code.
OP_UNBOOKED_DEBITS = "unbooked_debits"
#: The shipped category of a payment to a credit card (#1798): the engine files a card payment there
#: and the reader can, so a payment no settlement IBAN names is still known as a card's (#2000).
CARD_PAYMENT_CATEGORY = "cat_card_payment"


# The countable sources, minus NULL, for use in SQL. `card_balance` owns the vocabulary; this is
# the shape a `NOT IN` can be written against without the NULL swallowing the whole predicate.
_COUNTABLE_SOURCES_SQL = tuple(
    value for value in card_balance.COUNTABLE_BALANCE_SOURCES if value is not None
)


def _buffer_conditions() -> list:
    """Active payment accounts, manual savings excluded — the single definition of "buffer".

    Mirrors ``get_safe_to_spend``'s original inline filter so the traced buffer is the same set of
    accounts that already back the Safe-to-spend card.
    """
    return [
        # Active AND not hidden (#1621): the accounts every total counts, and the ones the card's
        # low point sums from `GET /accounts`, so the figure and its warning agree.
        Account.counts_in_totals(),
        or_(
            Account.manual_account_kind.is_(None),
            # A loan account is money owed (#1021): never spendable, whatever its sign.
            Account.manual_account_kind.not_in(("savings", "card", "broker", "debt")),
        ),
    ]


async def debits_paid_ahead(
    session: AsyncSession, *, today: date
) -> list[tuple[tuple[str, str], date, str | None, int | None]]:
    """(bill key, day, currency, minor units) of each debit dated after ``today`` that the buffer
    has already lost (#2826, APP-7): one the bank lists pending or on hold on a buffer account, as
    the buffer takes it off (`same_booking.unbooked_debit_rows`: not one whose booking is already
    here). A reader of bills against the buffer hands them to
    `recurring_expenses.without_paid_ahead`, so the bill each pays is not set aside again.

    A row typed ahead on a hand-kept account is NOT one of them: its entry lowers the balance, but a
    balance the reader restates afterwards no longer holds it, and nothing records which came first,
    so its bill stays set aside until it books (the safe side; review of #2826, APP-7)."""
    from app.services.recurring_expenses import recurring_key

    return [
        (key, row.booking_date, row.currency, row.amount_minor)
        for row in await same_booking.unbooked_debit_rows(session, *_buffer_conditions())
        if row.booking_date > today and (key := recurring_key(row.counterparty_iban, row.counterparty_name)) is not None
    ]


async def accounts_the_buffer_never_reaches(session: AsyncSession) -> frozenset[str]:
    """Savings, a broker and a loan: a bill that leaves one is set aside against nothing (#2006)."""
    kinds = ("savings", "broker", card_balance.DEBT_KIND)
    query = select(Account.id).where(Account.manual_account_kind.in_(kinds))
    return frozenset((await session.execute(query)).scalars())


@dataclass(frozen=True)
class UnbookedDebitsInBase:
    """The debits the bank has not booked (#2005), in the base: ``total`` negative, each currency's
    total converted once, None where an amount or a quote is missing, never counted as nothing."""

    total: Money | None
    count: int
    unconvertible: frozenset[str]
    unreadable: int


async def unbooked_debits_in_base(
    session: AsyncSession,
    accounts: list,
    base: str,
    quotes: Mapping[str, Decimal],
    coin_prices: Mapping[str, Decimal] | None = None,
    *,
    leaving_out: frozenset[str] = frozenset(),
) -> UnbookedDebitsInBase:
    """What has left the ``accounts`` and their stored balances still hold (#2005), but for a debit
    to an IBAN in ``leaving_out``: an own transfer between accounts the caller counts moves nothing."""
    rows = [
        (currency, minor)
        for currency, minor, iban in await same_booking.unbooked_debits(session, *accounts)
        if normalize_iban(iban) not in leaving_out
    ]
    totals: dict[str, int] = {}
    for currency, minor in rows:
        if minor is not None:
            code = (currency or base).upper()
            totals[code] = totals.get(code, 0) + minor
    unconvertible = frozenset(
        code for code in totals if not account_balances.converts_to_base(code, base, quotes, coin_prices)
    )
    unreadable = sum(1 for _currency, minor in rows if minor is None)
    total = (
        None
        if unconvertible or unreadable
        else fx.sum_to_base(
            [from_minor(minor, code) for code, minor in totals.items()], base, quotes, coin_prices
        )
    )
    return UnbookedDebitsInBase(total, len(rows), unconvertible, unreadable)


async def compute_buffer_in_base(
    session: AsyncSession,
    base: str,
    quotes: Mapping[str, Decimal],
    coin_prices: Mapping[str, Decimal] | None = None,
) -> tuple[Money | None, FigureTrace]:
    """Return the spendable buffer, exactly, in ``base``, together with its per-currency trace.

    ``None`` when a payment account is held in a currency with no quote (or has a twin no trigger
    could write): `money_agg` withholds the total, so the buffer is unanswerable. Withholding it
    rather than estimating is the whole point here — the buffer is what Veilig-om-uit-te-geven is
    built on, and a total that comes out too low tells the reader they have less room than they do.

    The emitted number is ``money_agg.sum_by_currency_in_base`` less the debits the bank has not
    booked (#2005), a step of their own. The per-currency steps come from an independent breakdown
    query and are reconciliation-gated against that total, exactly; if they ever fail to reconcile
    they degrade to one summary step and log, so the trace never describes another number.
    """
    conditions = _buffer_conditions()

    # A BALANCE NOBODY MEASURED IS NOT A ZERO (#412). This sum aggregates in SQL, so it cannot fold
    # the refusal in per row the way `account_balances` does — the refusal has to be a GATE in
    # front of it. Counted, never filtered: dropping the row from the sum is arithmetically
    # identical to summing zero, and a buffer that comes out too low tells the reader they have
    # less room than they do, which is the quietest direction this could fail in.
    #
    # Spelled as "set AND not countable" rather than `not_in(COUNTABLE)`: the countable set holds
    # NULL (a row that predates the column, which still counts), and SQL `NOT IN` against a set
    # containing NULL yields NULL for every row — a gate that silently never fires.
    unmeasured = int(
        (
            await session.execute(
                select(func.count())
                .select_from(Account)
                .where(
                    *conditions,
                    Account.balance_source.is_not(None),
                    Account.balance_source.not_in(_COUNTABLE_SOURCES_SQL),
                )
            )
        ).scalar_one()
    )
    if unmeasured:
        return None, withheld_for_absent_balance(FIGURE_ID, SPEC_VERSION, base=base, count=unmeasured)

    authoritative = await money_agg.sum_by_currency_in_base(
        session, Account.balance, Account.currency, conditions, base, quotes, coin_prices
    )

    rows = (
        await session.execute(
            select(
                Account.currency,
                func.sum(Account.balance_minor),
                func.count(),
                func.count(Account.balance_minor),
            )
            .where(*conditions)
            .group_by(Account.currency)
        )
    ).all()

    per_code_minor: dict[str, int | None] = {}
    per_code_count: dict[str, int] = {}
    unreadable = 0
    for cur, s, n, twins in rows:
        code = (cur or base).upper()
        held = per_code_minor.get(code, 0)
        per_code_minor[code] = None if held is None or twins != n else held + int(s or 0)
        per_code_count[code] = per_code_count.get(code, 0) + int(n or 0)
        unreadable += int(n or 0) - int(twins or 0)

    steps: list[CalcStep] = []
    unconvertible: set[str] = set()
    breakdown_total: Money | None = from_minor(0, base)
    for code in sorted(per_code_minor):
        n = per_code_count[code]
        native_minor = per_code_minor[code]
        if not account_balances.converts_to_base(code, base, quotes, coin_prices):
            unconvertible.add(code)
            breakdown_total = None
            continue
        if native_minor is None:
            breakdown_total = None
            continue
        native = from_minor(native_minor, code)
        converted = fx.to_base(native, base, quotes, coin_prices)
        assert converted is not None  # `converts_to_base` answered for this code just above
        if code == base:
            label = f"Sum of {n} {base} payment-account balance(s)"
            detail = None
        else:
            label = f"Sum of {n} {code} payment-account balance(s), converted to {base}"
            detail = {
                "native_currency": code,
                "native_amount": to_float_for_unconverted(native.amount),
            }
        steps.append(
            CalcStep(
                op=f"buffer_{code.lower()}",
                label=label,
                result=to_float_for_unconverted(converted.amount),
                count=n,
                currency=base,
                detail=detail,
            )
        )
        if breakdown_total is not None:
            breakdown_total += converted

    unbooked = await unbooked_debits_in_base(session, conditions, base, quotes, coin_prices)
    unconvertible |= unbooked.unconvertible
    unreadable += unbooked.unreadable

    # THE REFUSAL COMES FIRST: with a missing rate the reconciliation gate below has nothing to
    # compare, and a mismatch beside it would ship unlogged (``cashflow.py`` returns first too).
    # ``authoritative is None`` is the belt: ``money_agg`` withholds whatever this query saw.
    if not unconvertible and unreadable:
        return None, withheld_for_unreadable_amount(FIGURE_ID, SPEC_VERSION, base=base, count=unreadable)
    if unconvertible or authoritative is None or unbooked.total is None:
        return None, withheld_for_fx(
            FIGURE_ID, SPEC_VERSION, unconvertible, base=base, count=sum(per_code_count.values())
        )
    if breakdown_total != authoritative:
        # No figures in the line (#1722): the two sums are the reader's money.
        logger.warning(
            "buffer trace breakdown did not reconcile with the authoritative total; "
            "shipping a single summary step"
        )
        steps = [
            CalcStep(
                op="buffer_total",
                label="Payment-account balance (per-currency breakdown unavailable)",
                result=to_float_for_unconverted(authoritative.amount),
                count=sum(per_code_count.values()),
                currency=base,
            )
        ]
    if unbooked.count:
        steps.append(
            CalcStep(
                op=OP_UNBOOKED_DEBITS,
                label=f"Less {unbooked.count} debit(s) the bank has not booked yet",
                result=to_float_for_unconverted(unbooked.total.amount),
                count=unbooked.count,
                currency=base,
            )
        )
    buffer = authoritative + unbooked.total

    trace = FigureTrace(
        figure_id=FIGURE_ID,
        result=to_float_for_unconverted(buffer.amount),
        currency=base,
        computed_at=now_local(),
        spec_version=SPEC_VERSION,
        side="server",
        steps=steps,
        flags=[],
    )
    return buffer, trace


@dataclass(frozen=True)
class CardDueInBase:
    """What is open on one card, exactly: positive, in the card's own currency and in the base.

    ``None`` where it is withheld — a balance that is not a figure (`card_balance.measured_money`)
    in both, a currency with no quote in ``amount`` — and the total it joins is withheld with it.
    """

    account_id: str
    name: str
    currency: str
    native_amount: Money | None
    amount: Money | None


@dataclass(frozen=True)
class CardBalancesDueInBase:
    """Safe to spend's third term (#1824), exactly, in ``base``: what is open on the cards the
    totals count.

    ``total`` is each currency's total converted once (`fx.sum_to_base`), ``None`` when any card is
    withheld; it is not the lines added, so a line and the total are each rounded once. The three
    counts name why a card is withheld where no rate is missing, so the trace can say which refusal
    it is (#410, #412). ``settlement_ibans`` are the issuers these cards are paid at, normalised as
    a recurring group's key is, so the payment that settles a card can be kept out of the bills.
    ``settlement_payees`` are the payees the reader named for these cards' payments (#2507), as a
    recurring group's name key, each with the number of cards that name it; ``cards_per_issuer``
    holds the same issuers as ``settlement_ibans``, each with the number of cards it pays, since a
    group with more parts than cards is bills as well (#2006). ``without_issuer`` counts the cards
    kept by hand that name neither, whose payment only its category can name (#2000), and
    ``payees_by_hand`` holds the payee key of
    each card kept by hand that names a payee and no issuer: one that matches no recurring payment
    is counted back with ``without_issuer``, so a mistyped payee leaves #2000's fallback as it was; a linked card's is paired by the matcher. ``pending_repaid``: what unbooked repayments took off the cards (#2005), None without a quote.
    """

    base: str
    total: Money | None
    cards: tuple[CardDueInBase, ...]
    unconvertible: frozenset[str]
    sign_unestablished: int
    never_measured: int
    unreadable: int
    settlement_ibans: frozenset[str]
    cards_per_issuer: Mapping[str, int]
    settlement_payees: Mapping[str, int]
    without_issuer: int
    payees_by_hand: tuple[str, ...]
    pending_repaid: Money | None


async def compute_card_balances_due_in_base(
    session: AsyncSession,
    base: str,
    quotes: Mapping[str, Decimal],
    coin_prices: Mapping[str, Decimal] | None = None,
) -> CardBalancesDueInBase:
    """What is open on the reader's credit cards, per card and in ``base``, exactly (#1824, #1849).

    WHICH CARDS: every account typed ``card`` that the totals count (`Account.counts_in_totals`,
    #1621), linked or kept by hand. A hidden card is in no total, so it is not here either, and a
    payment to it stays a bill.

    THE SIGN IS `card_balance`'s. A card's stored balance is NEGATIVE while something is owed: rule
    2 of #410 for a linked card, and a hand-kept card is typed negative (`docs/help/credit-cards.md`).
    What is open is its negation. A positive balance on a linked card is a sign nobody established,
    and `card_balance.measured_money` withholds it; on a hand-kept card it is a card in credit, which
    owes nothing and is floored at zero rather than counted as room — money standing on a card is
    not in a payment account, and the buffer does not count it either.

    WITHHELD, NEVER ZERO: a card whose balance is no figure has no line in either currency, a card
    in a currency without a quote keeps its own figure and has none in the base, and the total is
    withheld with either.
    """
    rows = (
        await session.execute(
            select(
                Account.id,
                Account.name,
                Account.balance_minor,
                Account.currency,
                Account.is_manual,
                Account.balance_source,
                Account.settlement_iban,
                Account.settlement_payee,
            )
            .where(Account.counts_in_totals(), Account.manual_account_kind == card_balance.CARD_KIND)
            .order_by(Account.name, Account.id)
        )
    ).all()

    # A REPAYMENT THE BANK HAS NOT BOOKED is off the account it leaves at once (#2005), so it comes
    # off the linked card it pays too, never below nothing; a hand-kept card's pot move took it.
    repaying: dict[tuple[str | None, str], int] = {}
    if any(normalize_iban(row.settlement_iban) for row in rows):
        for currency, minor, iban in await same_booking.unbooked_debits(
            session, Account.counts_in_totals()
        ):
            if minor is not None:
                key = (normalize_iban(iban), (currency or base).upper())
                repaying[key] = repaying.get(key, 0) - minor
    repaid: dict[str, int] = {}
    cards: list[CardDueInBase] = []
    unconvertible: set[str] = set()
    cards_per_issuer: dict[str, int] = {}
    settlement_payees: dict[str, int] = {}
    without_issuer = 0
    payees_by_hand: list[str] = []
    sign_unestablished = 0
    never_measured = 0
    unreadable = 0
    for account_id, name, balance_minor, currency, is_manual, source, settlement_iban, payee in rows:
        code = (currency or base).upper()
        issuer = normalize_iban(settlement_iban)
        payee_key = normalize_name(payee)
        if source not in card_balance.COUNTABLE_BALANCE_SOURCES:
            never_measured += 1
        elif balance_minor is None:
            unreadable += 1
        elif card_balance.is_unverified_minor(
            balance_minor, card_balance.CARD_KIND, is_manual=is_manual, source=source
        ):
            sign_unestablished += 1
        if not account_balances.converts_to_base(code, base, quotes, coin_prices):
            unconvertible.add(code)
        try:
            measured = card_balance.measured_money(
                balance_minor, code, card_balance.CARD_KIND, is_manual=is_manual, source=source
            )
        except ValueError:
            # A code that is no ISO 4217 code has no amount at all; it is named as unconvertible.
            measured = None
        owed_minor = None if measured is None else max(0, -to_minor(measured))
        if owed_minor and issuer and not is_manual:
            paid = min(owed_minor, repaying.get((issuer, code), 0))
            if paid:
                repaying[(issuer, code)] -= paid
                repaid[code] = repaid.get(code, 0) + paid
                owed_minor -= paid
        owed = None if owed_minor is None else from_minor(owed_minor, code)
        cards.append(
            CardDueInBase(
                account_id=account_id,
                name=name,
                currency=code,
                native_amount=owed,
                amount=None if owed is None else fx.to_base(owed, base, quotes, coin_prices),
            )
        )
        if issuer:
            cards_per_issuer[issuer] = cards_per_issuer.get(issuer, 0) + 1
        if payee_key:
            settlement_payees[payee_key] = settlement_payees.get(payee_key, 0) + 1
        if is_manual and not issuer:
            if payee_key:
                payees_by_hand.append(payee_key)
            else:
                without_issuer += 1

    # Each currency's total converted once, not the lines added: where every card has a line,
    # every card has its own figure too.
    total = (
        fx.sum_to_base(
            [card.native_amount for card in cards if card.native_amount is not None],
            base,
            quotes,
            coin_prices,
        )
        if all(card.amount is not None for card in cards)
        else None
    )
    return CardBalancesDueInBase(
        base=base,
        total=total,
        cards=tuple(cards),
        unconvertible=frozenset(unconvertible),
        sign_unestablished=sign_unestablished,
        never_measured=never_measured,
        unreadable=unreadable,
        settlement_ibans=frozenset(cards_per_issuer),
        cards_per_issuer=MappingProxyType(cards_per_issuer),
        settlement_payees=MappingProxyType(settlement_payees),
        without_issuer=without_issuer,
        payees_by_hand=tuple(payees_by_hand),
        pending_repaid=fx.sum_to_base(
            [from_minor(minor, code) for code, minor in repaid.items()], base, quotes, coin_prices
        ),
    )
