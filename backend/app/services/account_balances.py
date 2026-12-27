"""What is sitting on the reader's accounts, in the installation's base — one definition, and its split.

WHY THIS IS ITS OWN MODULE. The dashboard needs the account balance total broken into savings and
non-savings (#262), and the requirement on those halves is that they reconcile EXACTLY to the
net-worth trace's ``sum_accounts`` step — the same requirement the Uncategorised bar carries in
the expenses donut. That rules out summing the rows a second time in SQL, because ``sum_accounts``
does not sum them raw: every row goes through ``card_balance`` first, so a card whose sign the wire
never established is withheld instead of counted as a confident number in the wrong direction
(#410). A ``func.sum`` beside that is a second definition that agrees with the first only until an
install has a card.

That is the class this codebase spent a week removing: the settlement IBAN answered by three
readers of which two were wrong, the FX fold every datasource had except one. So the rows are
walked ONCE, here, and both callers read the result — ``net_worth`` for its step, ``dashboard``
for the split. Adding a third bucket later means changing one function, and the parity test fails
if the buckets stop summing to the total.

THE HALVES ARE COMPLEMENTS, deliberately. ``manual_account_kind`` is NULL for an untyped account,
and ``kind != 'savings'`` is SQL NULL for those — a filter pair built that way drops them from
BOTH halves and the two would silently fail to add up. Here the test is ``kind == SAVINGS_KIND``
and everything else is the other half, so an untyped account always lands somewhere.

EXACT, AND IN THE BASE (#1849, ADR-0045). The walk reads the ``balance_minor`` twins #1847's
triggers write, puts each row through ``card_balance.measured_money`` and folds each half through
``fx.sum_to_base``: every currency's total within the half converted and rounded once, never a
row, into the base the caller names. The total is the two halves added, and adding never rounds,
so the halves reconcile to it exactly; a currency held in both halves is rounded once in each.
:func:`account_balances_in_base` and :func:`running_balances_exact` are that walk.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import and_, func, not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, from_minor, minor_exponent
from app.core.sql_functions import byte_order
from app.models.account import Account
from app.models.transaction import Transaction
from app.services import card_balance, fx
from app.services.duplicate_pairs import moved_its_balance

SAVINGS_KIND = "savings"


@dataclass(frozen=True)
class BaseBalances:
    """The account balances in ``base``, exactly, split into complementary halves (#1849).

    A half is ``None`` when one of its accounts is withheld — a balance nobody established, a
    currency without a quote — and the total with it; ``total == savings + non_savings`` whenever
    both halves are there, because the total is built as that sum.
    """

    base: str
    total: Money | None
    savings: Money | None
    non_savings: Money | None
    count: int
    unverified_cards: int
    unconvertible: frozenset[str]
    #: The accounts that hold money (a balance above zero), summed as the halves are, before any
    #: card or loan account owed is taken off: what the accounts own (INV-5). None with the total.
    held: Money | None = None


def _is_code(code: str) -> bool:
    """Whether ``code`` is an ISO 4217 code in capitals, which an amount needs."""
    try:
        minor_exponent(code)
    except ValueError:
        return False
    return True


def converts_to_base(
    code: str,
    base: str,
    quotes: Mapping[str, Decimal],
    coin_prices: Mapping[str, Decimal] | None = None,
) -> bool:
    """Whether an amount of ``code`` has a figure in ``base`` at these quotes (#1849): `fx.to_base`
    of a zero answers. A code that is no ISO 4217 code in capitals has none."""
    if not _is_code(code):
        return False
    return fx.to_base(from_minor(0, code), base, quotes, coin_prices) is not None


async def account_balances_in_base(
    session: AsyncSession,
    base: str,
    quotes: Mapping[str, Decimal],
    coin_prices: Mapping[str, Decimal] | None = None,
) -> BaseBalances:
    """Sum every account that counts, exactly, in ``base``, and split it savings / not-savings.

    COUNTS IS `Account.counts_in_totals` (#1621): active, and not hidden by the reader. It was
    `is_active` alone, so an account the reader hid stayed in net worth while the panel left it out.

    ``quotes`` and ``coin_prices`` (`fx.load_quotes`, `fx.load_coin_prices`) are passed in rather
    than loaded here, so a caller that converts more than accounts at them (net worth converts four
    asset classes) reads them once and cannot drift.

    Unconvertible currency codes are reported back rather than swallowed: the caller's trace names
    the currency that stopped the figure, which is exactly when someone needs to be told.
    """
    rows = (
        await session.execute(
            select(
                Account.balance_minor,
                Account.currency,
                Account.manual_account_kind,
                Account.is_manual,
                Account.balance_source,
            ).where(Account.counts_in_totals())
        )
    ).all()

    unconvertible: set[str] = set()
    amounts: dict[bool, list[Money]] = {True: [], False: []}
    holding: list[Money] = []
    withheld: set[bool] = set()
    unverified = 0
    for minor, currency, kind, is_manual, source in rows:
        code = (currency or base).upper()
        convertible = converts_to_base(code, base, quotes, coin_prices)
        if not convertible:
            unconvertible.add(code)
        if card_balance.is_unverified_minor(minor, kind, is_manual=is_manual, source=source):
            unverified += 1
        # `measured_money` is None for a card whose sign was never established, for a balance
        # nobody measured (#412) and for a twin no trigger could write; a currency without a quote
        # has no figure either. Each withholds the half it lands in, and the total with it — which
        # is the intent. Withholding, not excluding: leaving the row out of the sum would be
        # arithmetically identical to summing zero.
        figure = (
            card_balance.measured_money(minor, code, kind, is_manual=is_manual, source=source)
            if convertible
            else None
        )
        half = kind == SAVINGS_KIND
        if figure is None:
            withheld.add(half)
        else:
            amounts[half].append(figure)
            if figure.amount > 0:
                holding.append(figure)

    savings, non_savings = (
        None if half in withheld else fx.sum_to_base(amounts[half], base, quotes, coin_prices)
        for half in (True, False)
    )
    total = None if savings is None or non_savings is None else savings + non_savings
    return BaseBalances(
        base=base,
        total=total,
        savings=savings,
        non_savings=non_savings,
        count=len(rows),
        unverified_cards=unverified,
        unconvertible=frozenset(unconvertible),
        held=None if total is None else fx.sum_to_base(holding, base, quotes, coin_prices),
    )


@dataclass(frozen=True)
class ExactRunningBalances:
    """What was left on ONE account after each of a list's bookings, exactly (#1077, F19; #1849).

    ``currency`` is the account's own; ``after`` maps a transaction id to the balance its booking
    left — ``None`` where the figure is withheld.
    """

    currency: str
    after: dict[str, Money | None]


async def running_balances_exact(
    session: AsyncSession, account_id: str, bookings: Sequence[tuple[date, str]]
) -> ExactRunningBalances | None:
    """What each of ``bookings`` left on ``account_id``, walked back from THIS module's figure.

    THE SAME FIGURE AT THE TOP. The walk starts from the term :func:`account_balances_in_base` puts
    into its sum for this account — ``card_balance.measured_money`` of the ``balance_minor`` twin,
    in the account's own currency, before any conversion — so the account's newest booking reads
    exactly the balance the dashboard and the net-worth trace count for it, and a figure they
    withhold (a card whose sign nobody established, a balance nobody measured) is withheld on every
    row. Each older booking reads the next newer one's figure less that newer booking's amount
    (its ``amount_minor`` twin): integers, so the walk is exact however long it is.

    WHICH ROWS MOVE IT: every row :func:`duplicate_pairs.moved_its_balance` says moved this
    account — the predicate the snapshot walk and the reconcile read (#1345) — so a bank row the
    reader hid, which the list no longer shows, is still inside the figures around it. In the order
    a date sort lists them: booking date, then id by its bytes (`byte_order`, #2924), so the page's
    newest and oldest by Python's `max` and `min` are the database's on PostgreSQL too. Two queries
    whatever the page: the sums of all that is newer than the page, then the rows from the page's
    newest to its oldest.

    ``None`` — no walk — where no walk over the account's own rows reproduces its balance:

    - a hand-kept account: its figure is the reader's statement, moved by restatements and by
      transfers booked on OTHER accounts (#1196), so taking its own rows off it would print a
      history nobody had;
    - an account the dashboard does not count (inactive): there is no figure to agree with.

    ``None`` in ``after`` on every row the walk reaches only across a booking in another currency
    than the account's: taking it off the balance would add two currencies raw, and no rate for its
    day is on file. The walk stops there, as the sparkline's backfill and the net-worth history stop
    at it (#1559); the rows on this side of it keep their figure. A booking whose twin is NULL — a
    float no trigger could make a whole minor amount of — stops it the same way: it cannot be taken
    off, and a SQL sum would pass over it as if it were zero, so the sums count the twins they add.
    """
    row = (
        await session.execute(
            select(
                Account.balance_minor,
                Account.currency,
                Account.manual_account_kind,
                Account.is_manual,
                Account.balance_source,
                Account.is_active,
            ).where(Account.id == account_id)
        )
    ).one_or_none()
    if row is None:
        return None
    minor, currency, kind, is_manual, source, is_active = row
    if is_manual or not is_active:
        return None
    code = (currency or await fx.get_base_currency(session)).upper()
    if not bookings:
        return ExactRunningBalances(currency=code, after={})

    newest_day, newest_id = max(bookings)
    oldest_day, oldest_id = min(bookings)
    on_this_account = (Transaction.account_id == account_id, moved_its_balance())
    newer = or_(
        Transaction.booking_date > newest_day,
        and_(Transaction.booking_date == newest_day, byte_order(Transaction.id) > newest_id),
    )
    older = or_(
        Transaction.booking_date < oldest_day,
        and_(Transaction.booking_date == oldest_day, byte_order(Transaction.id) < oldest_id),
    )
    # Per currency, so a foreign booking is SEEN rather than summed in with the rest; with the rows
    # and the twins counted, so a row without a twin is seen too.
    newer_sums = (
        await session.execute(
            select(
                Transaction.currency,
                func.sum(Transaction.amount_minor),
                func.count(),
                func.count(Transaction.amount_minor),
            )
            .where(*on_this_account, newer)
            .group_by(Transaction.currency)
        )
    ).all()
    window = (
        await session.execute(
            select(Transaction.id, Transaction.amount_minor, Transaction.currency)
            .where(*on_this_account, not_(newer), not_(older))
            .order_by(Transaction.booking_date.desc(), byte_order(Transaction.id).desc())
        )
    ).all()

    left = (
        card_balance.measured_money(minor, code, kind, is_manual=is_manual, source=source)
        if _is_code(code)
        else None
    )
    for cur, total, bookings_newer, twins in newer_sums:
        if left is None or str(cur).upper() != code or twins != bookings_newer:
            left = None
            break
        left -= from_minor(total, code)
    after: dict[str, Money | None] = {}
    for txn_id, amount_minor, cur in window:
        after[txn_id] = left
        # A booking in another currency ends the walk (#1559), and so does one without a twin: its
        # own row keeps the figure it left, and every older row is withheld.
        left = (
            left - from_minor(amount_minor, code)
            if left is not None and amount_minor is not None and str(cur).upper() == code
            else None
        )
    return ExactRunningBalances(currency=code, after=after)
