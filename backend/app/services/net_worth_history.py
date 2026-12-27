"""Net worth on a day in the past: one answer for every reader of its history (#1559, ADR-0038).

THE RULE. A component of net worth counts from the first day Balance knows its value. Before that
day it does not count, and the answer says so: `unknown_legs` names every leg with a member the
figure could not count. A day before today falls in one of three cases:

1. THE DAY HAS A STORED SNAPSHOT. The snapshot, plus the LATE ENTRY: every component created after
   that day (the local date of its `created_at`) whose value on that day was already known. A house
   typed in today with a valuation from 2020 belongs in every snapshot since 2020, and so does an
   account linked later whose bookings reach back. A debt subtracts. The stored row is never
   rewritten: the correction adds, at read time, what the measurement could not have seen. And it
   takes off what the measurement saw and nothing counts any more (#1743): an account out of every
   total now, hidden or switched off, on a snapshot that counted it (in none of its periods out,
   `AccountHidePeriod`, #1974), at its value on the snapshot's day. One whose value that day is not
   known or cannot be stated stays in, as measured, and so does one out since a day nothing kept.
   A closed account counts up to its closing day, so a snapshot written in the period out the close
   opened gets it back up to that day, late: the close's day and those a later one reaches (#2164).
2. THE DAY PRECEDES THE FIRST SNAPSHOT, or there is none. Computed in full from the dated facts
   below, and marked `computed`.
3. THE DAY FALLS IN A GAP BETWEEN SNAPSHOTS. The answer for the last snapshot before it, dated with
   that snapshot's day. A gap stays a gap.

Today and later are not answered here. That is the live figure
(`net_worth.compute_net_worth_in_base`), which every caller already reads for a running period.

WHAT "KNOWN ON D" IS, per component, and only active ones, as the live figure counts them:

    account                   its balance now, minus the bookings after D that moved it
                              (`duplicate_pairs.moved_its_balance`); the balance passes
                              `card_balance.is_unverified_minor` first. ONE RULE, linked or hand-kept, with
                              bookings or without (#1559): known from the first of its first
                              booking and, when the balance is the reader's, the day it was stated
                              for (its creation, or `balance_as_of` when that is earlier). With
                              neither, from the first day its balance was measured (its first daily
                              row in `account_balance_snapshots` written on that day itself, not
                              one the backfill filled in later), else from the day it was created.
                              A bank's `balance_as_of` is not one of them: every sync stamps it
                              with today. A measured day never starts an account with bookings: a
                              reload can drop the ones before the bank's window, and the walk
                              would read that gap as a flat balance. A restatement has no dated
                              row, so the walk reads the restated balance back to every day it
                              reaches.
    an account whose balance  the same, corrected by the bank's own figures (#1635). Up to its
    the bank states           newest booking that carries the balance the bank left after it
                              (`balance_after_transaction`), alone on its day, not pending and in
                              its own currency, it is the first such balance on or after D minus
                              the bookings after D up to that booking; after the newest, the walk
                              from today. And when its daily rows written on their own day stood
                              still around most days its bookings moved it, it is not walked at
                              all: its balance on every day it is known.
    a booking in another      ends the walk: the account is not known before the newest one. What
    currency than its account it moved in the account's own currency was the bank's rate of its
                              day, which is not on file (#1559). The sparkline's backfill and the
                              transaction list's running balance stop at it too.
    a hand-kept account the   also minus what the one-sided transfer pass moved into it after D:
    transfer pass moved       the bank rows that carry `moved_manual_account_id`, each of which
                              changed its balance by minus its amount (`transfer_matcher`): the
                              move the pass kept on the row, in the pot's own currency
                              (`moved_manual_minor_units`, #2273), else, for a move made before
                              the pass kept one, the row's own amount. The bank account's own walk
                              adds that row back before it, so without this the money counted
                              twice before every move. They do not change the day it is known from.
    asset or debt             the last valuation on or before D. Known from the first valuation.
    investment                the last `investment_snapshots` value on or before D, read in the
                              holding's currency, as the `current_value` it is promoted into is.
                              Known from the first one. With no dated value on or after the day
                              `last_valued` names, its own figure is its newest dated value, on
                              that day (#1559): one typed in back-dated is older history and leaves
                              the figure, as `investments._keep_the_stated_figure` keeps it (RPT-6).
    crypto wallet             never. A wallet has no history, so it counts only inside a snapshot.

EXACT, IN THE INSTALLATION'S BASE (#1849, ADR-0045). Every amount is its whole-minor-unit twin
(#1847), each component's value on the day is exact in its own currency, and each step the live
figure folds has its currencies' totals converted ONCE into the base (`_counted`, #1999) at the
quotes as they stood on the day it is valued on (#1688; `quotes_as_of`, the rule of `fx.quotes_on`)
and rounded once (`fx.sum_to_base`). A stored snapshot is a total of the base, never converted. A
currency without a quote that day, an unverified card, a missing twin or a code that is no currency
withholds the day's `figure`, as it withholds the live one; so does a day on which nothing is known:
an empty sum is not a net worth of zero.

A COMPUTED FIGURE IS NEVER STORED. Nothing here writes. `NetWorthSnapshot` has no provenance
column, so a computed day written down would read as a measurement forever after. That is why
`main.py` removed the old backfill, and that decision stands for writing.

ONE PURE FUNCTION OVER THE ROWS, AND A LOADER. `load_history` reads the rows once; `resolve`
answers a day from them, and `series_days` picks the days a chart draws. Neither of those two
touches the database, so the summary, the history chart, the trend endpoint, Insights, the report
builder and the copilot cannot answer one day two ways.
"""
from __future__ import annotations

import calendar
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from functools import cached_property
from typing import Any

from sqlalchemy import and_, func, not_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, decimal_from_json, from_minor, to_minor
from app.core.timezone import local_date_of
from app.services import card_balance, exact_figures, fx
from app.services.account_balances import SAVINGS_KIND
from app.services.net_worth_entries import (
    LEG_ACCOUNT,
    LEG_ASSET,
    LEG_CRYPTO,
    LEG_INVESTMENT,
    LEG_LIABILITY,
)

#: The `balance_source` of a balance the bank stated (`sync_service`, `card_balance`).
_BANK_STATED = "provider"
#: The `balance_source`s of a balance the bank's own figures state: its answer to /balances, or the
#: running balance of its newest booking when that answer had none (`sync_service`, #1635).
_FROM_THE_BANK = frozenset({_BANK_STATED, "transactions"})
#: Where a synced booking carries the balance the bank left after it: the four spellings
#: `sync_extractors` reads (#1635).
_RUNNING_KEYS = (
    "balance_after_transaction",
    "balanceAfterTransaction",
    "running_balance",
    "runningBalance",
)
#: A bank balance does not follow its bookings when its daily rows written on their own day stood
#: still around more than half the days its bookings moved it, over at least this many (#1635).
_STILL_MIN_DAYS = 5
#: Around a booking day: from three days before it to the day after, every such row the same. A
#: bank may move its balance before the booking date (a card payment held at the till) or after it
#: (a booking posted after that day's last sync), and neither is a balance standing still.
_STILL_AROUND = tuple(timedelta(days=n) for n in range(-3, 2))


def _running_balance(raw: object) -> tuple[Decimal, str | None] | None:
    """The balance the bank left after a booking and its currency, read off a synced row's payload
    the way `sync_extractors` reads it, as the decimal it sent; None when there is none that reads
    as a finite number (#1635)."""
    if not isinstance(raw, dict):
        return None
    value = next((raw[key] for key in _RUNNING_KEYS if raw.get(key)), None)
    currency = value.get("currency") if isinstance(value, dict) else None
    amount = value.get("amount") if isinstance(value, dict) else value
    try:
        stated = decimal_from_json(amount)
    except (TypeError, ValueError):
        return None
    return stated, (currency if isinstance(currency, str) else None)


def _whole(amount: Decimal, currency: str) -> int | None:
    """`amount` in whole minor units of `currency`; None where it is no whole amount of it."""
    try:
        return to_minor(Money(amount, currency))
    except ValueError:
        return None


#: A booking or a move as the walk reads it: (booking_date, whole minor units of its currency or
#: None where its twin is missing, its currency code).
Move = tuple[date, int | None, str]


@dataclass(frozen=True)
class Holding:
    """One component of net worth, with the history Balance has for it. Every amount is in whole
    minor units of its currency (#1849): an account's or a dated value's in `currency`, a move's in
    its own. A code the row did not carry is the base, as the twins read it (`load_holdings`)."""

    leg: str
    currency: str | None
    #: The local day its row was created.
    created: date
    #: An account's balance now, as `card_balance.is_unverified_minor` lets it count: None when it
    #: may not be summed.
    balance: int | None = 0
    #: An account's bookings that moved its balance, oldest first: one move per day and currency,
    #: the day's sum, with a None move beside it when one of that day's bookings has no twin.
    moves: tuple[Move, ...] = ()
    #: A hand-kept account's moves made by the one-sided transfer pass, oldest first, each what it
    #: did to this balance: minus the move kept on the bank row, in this account's currency, else
    #: minus the bank row's amount (#2273).
    moved_in: tuple[Move, ...] = ()
    #: Its first booking's day when `moves` holds sums (`load_holdings(walk_to=...)`), None
    #: without one; read from `moves` otherwise.
    booked_from: date | None = None
    #: The first day a hand-kept account's balance was stated for: the day it was created, or
    #: `balance_as_of` when that is earlier (`_stated_from`). None for a balance the bank states.
    stated_from: date | None = None
    #: The day of its first daily row written on that day itself (`_first_measured`): it starts
    #: only an account with neither a booking nor a stated day.
    measured_from: date | None = None
    #: The balances the bank sent with a booking alone on its day, oldest first, as (booking_date,
    #: amount): a day is walked back from the first of them on or after it, and only a day after
    #: the newest from `balance` (#1635).
    anchors: tuple[tuple[date, int], ...] = ()
    #: False when the bank's balance does not follow the account's bookings (#1635): it is then not
    #: walked, and counts as `balance` on every day it is known.
    walked: bool = True
    #: The dated values of an asset, a debt or an investment, oldest first, as (day, value), None
    #: where a row's twin is missing.
    observed: tuple[tuple[date, int | None], ...] = ()
    #: Whether it counts today. An inactive component counts on no calculated day, but it is inside
    #: the stored snapshots made while it was active (`entry_day`).
    active: bool = True
    #: An asset's, a debt's, an investment's or a wallet's last change (`updated_at`, a local day)
    #: while it is switched off: switching off is a change, so on any later day it was already
    #: off (`components_on`, #2899). None for one that counts today.
    changed: date | None = None
    #: An account's kind (`manual_account_kind`): Ready to assign leaves the tracking kinds out. An
    #: asset's or a debt's kind (`ManualAsset.kind`): the statement of net worth's line (RPT-6).
    kind: str | None = None
    #: The periods an account counted in no total (`AccountHidePeriod`, #1974), oldest first, as
    #: (first day, day it counted again), the second None while it still counts in none.
    out: tuple[tuple[date, date | None], ...] = ()
    #: The last day a closed account was open (`Account.closed_on`, #1078): no day after it holds
    #: it. None for an open one, and for a hidden or left-out one, which counts on no day at all.
    closed_on: date | None = None

    def open_on(self, day: date) -> bool:
        """False on a day after a closed account's closing day, True on every other day."""
        return self.closed_on is None or day <= self.closed_on

    @cached_property
    def known_from(self) -> date | None:
        """The first day this component's value is known, or None when it never is."""
        if self.leg == LEG_ACCOUNT:
            booked = self.booked_from
            if booked is None and self.moves:
                booked = self.moves[0][0]
            # ONE RULE FOR EVERY ACCOUNT (#1559), as the module docstring states it. A measured day
            # never starts an account with bookings: a reload can drop the ones before the bank's
            # window, and the walk would read that gap as a flat balance.
            starts = [day for day in (booked, self.stated_from) if day is not None]
            if starts:
                first = min(starts)
            elif self.measured_from is not None:
                first = self.measured_from
            else:
                first = self.created
            return first if self._walk_ends is None else max(first, self._walk_ends)
        if self.leg == LEG_CRYPTO:
            return None
        return self.observed[0][0] if self.observed else None

    @cached_property
    def _walk_ends(self) -> date | None:
        """The day of an account's newest booking in another currency than its own, which the walk
        back does not cross (#1559): what it moved in this currency was the bank's rate of its day,
        and no such rate is on file. None when every booking is in the account's currency."""
        return max((day for day, _amount, code in self.moves if code != self.currency), default=None)

    @cached_property
    def _walks(self) -> dict[str, tuple[tuple[date, ...], tuple[int, ...], tuple[int, ...]]]:
        """Per currency: the booking days, and at i the exact sum of that currency's bookings from
        the i-th on, added newest first as the backward walk adds them, and how many of those have
        no twin: a walk over one of them is withheld, and only such a walk."""
        grouped: dict[str, list[int | None]] = {}
        days: dict[str, list[date]] = {}
        for day, minor, code in sorted(self.moves + self.moved_in, key=lambda move: move[0]):
            grouped.setdefault(code, []).append(minor)
            days.setdefault(code, []).append(day)
        walks: dict[str, tuple[tuple[date, ...], tuple[int, ...], tuple[int, ...]]] = {}
        for code, amounts in grouped.items():
            sums = [0] * (len(amounts) + 1)
            unread = [0] * (len(amounts) + 1)
            for i in range(len(amounts) - 1, -1, -1):
                sums[i] = sums[i + 1] + (amounts[i] or 0)
                unread[i] = unread[i + 1] + (amounts[i] is None)
            walks[code] = (tuple(days[code]), tuple(sums), tuple(unread))
        return walks

    @cached_property
    def _observed_days(self) -> tuple[date, ...]:
        return tuple(day for day, _value in self.observed)

    @cached_property
    def _anchor_days(self) -> tuple[date, ...]:
        return tuple(day for day, _stated in self.anchors)

    @property
    def sign(self) -> int:
        """What the component does to net worth: a debt subtracts."""
        return -1 if self.leg == LEG_LIABILITY else 1

    def out_since(self, day: date) -> date | None:
        """The first day of the period out `day` falls in, else None. A day's snapshot is written at
        23:55, so a period holds the day it began and not the day it ended."""
        return next(
            (first for first, back in self.out if first <= day and (back is None or day < back)),
            None,
        )

    def exact_on(self, day: date) -> list[Money | None] | None:
        """The value on `day` exactly, unsigned, as the amounts of the currencies it is made of, or
        None while it is not known: a dated value is the last on or before `day`, an account its
        walk (`walked_on`). A part that cannot be stated (an unverified card, a missing twin, a
        code that is no currency) is None, which withholds the day's figure."""
        first = self.known_from
        if first is None or day < first:
            return None
        if self.leg == LEG_ACCOUNT:
            return self.walked_on(day)
        minor = self.observed[bisect_right(self._observed_days, day) - 1][1]
        return [_money(minor, self.currency)]

    def walked_on(self, day: date) -> list[Money | None]:
        """An account's value on `day` by its walk alone, known that day or not: `exact_on` from
        `known_from` on. Ready to assign reads it on every past day (#1743): a month before an
        account is known still has a pool, and the walk over the rows on file is the figure the
        budget always took there. Each currency's part is summed in whole minor units."""
        if not self.walked:
            # The bank's balance does not follow these bookings (#1635): taking them off would
            # move a figure the bank never moved, so it counts as stated.
            return [_money(self.balance, self.currency)]
        k = bisect_left(self._anchor_days, day)
        if k < len(self.anchors):
            # Up to the newest balance the bank sent with a booking, the walk starts at the first
            # of them on or after `day` (#1635): only the bookings after `day` up to it move it, so
            # what the bookings never explain stays after the newest, and each holds on its day.
            anchor_day, stated = self.anchors[k]
            parts = [_money(stated, self.currency)]
            ends = {code: bisect_right(walk[0], anchor_day) for code, walk in self._walks.items()}
        else:
            # The balance now, minus every booking after `day` that moved it: the sparklines' walk
            # (`sync_service.backfill_account_balance_snapshots`).
            parts = [_money(self.balance, self.currency)]
            ends = {code: len(walk[0]) for code, walk in self._walks.items()}
        for code, (days, sums, unread) in self._walks.items():
            i, j = bisect_right(days, day), ends[code]
            if i < j:
                # What the bookings from the i-th to before the j-th took off.
                parts.append(None if unread[i] > unread[j] else _money(sums[j] - sums[i], code))
        return parts


def _money(minor: int | None, currency: str | None) -> Money | None:
    """Whole minor units of `currency` as `Money`; None where the amount or the code is none."""
    if minor is None or currency is None:
        return None
    try:
        return from_minor(minor, currency)
    except ValueError:
        return None


#: Per currency, every publication in the rate history as the exact quote it was made from, oldest
#: first: (days, quotes), None where a publication is the inverse of no quote (#1849).
QuoteHistory = dict[str, tuple[tuple[date, ...], tuple[Decimal | None, ...]]]


async def load_quote_history(db: AsyncSession) -> QuoteHistory:
    """Every publication of every currency as its exact quote, read once (#1688, #1849): a chart
    asks one day per point, and `fx.quotes_on` is a query each. Each is read as `fx.quotes_on` reads
    it (`fx._exact_quote`); a publication that is the inverse of no quote stays in, as None, so its
    days keep the current quote rather than the publication before it (#1868)."""
    from app.models.exchange_rate import ExchangeRateHistory

    rows = await db.execute(
        select(
            ExchangeRateHistory.currency,
            ExchangeRateHistory.day,
            ExchangeRateHistory.rate,
            ExchangeRateHistory.quote,
        ).order_by(ExchangeRateHistory.currency, ExchangeRateHistory.day)
    )
    grouped: dict[str, list[tuple[date, Decimal | None]]] = {}
    for currency, day, rate, quote in rows.all():
        grouped.setdefault(currency.upper(), []).append((day, fx._exact_quote(rate, quote)))
    return {
        code: (tuple(day for day, _quote in pubs), tuple(quote for _day, quote in pubs))
        for code, pubs in grouped.items()
    }


def quotes_as_of(
    current: Mapping[str, Decimal], history: QuoteHistory, day: date
) -> dict[str, Decimal]:
    """`fx.quotes_on`'s rule over a history read once (#1849): per currency the quote of the last
    publication on or before `day`, and the current quote for a currency with none by then or
    whose last one is the inverse of no quote. `test_net_worth_history_parity.py` holds the two to
    one answer."""
    quotes = dict(current)
    for code, (days, values) in history.items():
        i = bisect_right(days, day)
        quote = values[i - 1] if i else None
        if quote is not None:
            quotes[code] = quote
    return quotes


@dataclass(frozen=True)
class History:
    """The rows every past day is answered from: the stored snapshots, the components, and what
    they convert at: the installation's base, the quotes now (`fx.load_quotes`), every
    publication's quote (#1688: a day is valued at the quotes as they stood on it) and the coins'
    prices."""

    #: Stored snapshots, oldest first, as (snapshot_date, total in whole minor units of the base),
    #: None where the total's twin is missing.
    snapshots: tuple[tuple[date, int | None], ...]
    holdings: tuple[Holding, ...]
    base: str
    quotes: Mapping[str, Decimal]
    quote_history: QuoteHistory = field(default_factory=dict)
    coin_prices: Mapping[str, Decimal] = field(default_factory=dict)
    #: The accounts out of every total since a day on file (#1743, #1974): they count nowhere now,
    #: and the stored snapshots outside their periods out held them (`held_then`). In `holdings`
    #: only when closed (#1078), for the days up to the closing day.
    gone: tuple[Holding, ...] = ()

    def held_then(self, stored_day: date) -> Iterable[Holding]:
        """The accounts `gone` that the snapshot of `stored_day` held and that no longer count on
        it: there by then, in no period out that day (`Holding.out_since`), and not open that day."""
        return (
            holding
            for holding in self.gone
            if holding.created <= stored_day
            and holding.out_since(stored_day) is None
            and not (holding.closed_on is not None and holding.open_on(stored_day))
        )

    def missed_then(self, stored_day: date) -> Iterable[Holding]:
        """The closed accounts `gone` that count on `stored_day` and that its snapshot did not hold,
        written in the period out the close opened, the open one (#2164): up to the closing day."""
        from app.models.account import HIDE_DAY_NOT_ON_FILE

        return (
            holding
            for holding in self.gone
            if holding.closed_on is not None
            and holding.created <= stored_day
            and holding.open_on(stored_day)
            and (since := holding.out_since(stored_day)) not in (None, HIDE_DAY_NOT_ON_FILE)
            and (since, None) in holding.out
        )

    def quotes_on(self, day: date) -> dict[str, Decimal]:
        """The quotes as they stood on `day`: the history's last publication, else today's."""
        return quotes_as_of(self.quotes, self.quote_history, day)

    @cached_property
    def snapshot_days(self) -> tuple[date, ...]:
        return tuple(day for day, _total in self.snapshots)

    @cached_property
    def first_known(self) -> date | None:
        """The first day on which any component's value is known."""
        return min((h.known_from for h in self.holdings if h.known_from is not None), default=None)

    @property
    def first_day(self) -> date | None:
        """The first day the series has a point: its first snapshot, or earlier if a value is."""
        first_stored = self.snapshot_days[0] if self.snapshot_days else None
        candidates = [day for day in (first_stored, self.first_known) if day is not None]
        return min(candidates, default=None)


def entry_day(snapshot_days: Sequence[date], holding: Holding) -> date:
    """The day the component joins the series: the first point of it that counts it.

    Before the first stored snapshot every point is calculated, and an active component counts
    from its first known day. Inside the stored series a component is in a snapshot once its row
    existed (the measurement saw it) or, while active, once its value was known (the late entry of
    `resolve`). So it enters on its first known day when that comes before the snapshots, and
    otherwise on the first snapshot that holds it: a wallet, which is never calculated, on the
    first snapshot after it was added, not on the day it was added. A component no snapshot holds
    yet enters with the live figure, on the day its row was created.
    """
    known = holding.known_from if holding.active else None
    if known is not None and (not snapshot_days or known < snapshot_days[0]):
        return known
    since = holding.created if known is None else min(holding.created, known)
    i = bisect_left(snapshot_days, since)
    return snapshot_days[i] if i < len(snapshot_days) else holding.created


@dataclass(frozen=True)
class NetWorthDay:
    """Net worth on one day, and how much of it Balance could state."""

    day: date
    #: The day the figure belongs to: `day` itself, or in a gap the snapshot it carries.
    as_of: date | None
    #: True when the figure was calculated because the day precedes the first stored snapshot.
    computed: bool
    #: On a computed day, the legs with a member not in the figure because its value was not
    #: known yet that day. Empty otherwise: a stored snapshot measured what there was, and a part
    #: added later whose value that day is not known was simply not there yet.
    unknown_legs: tuple[str, ...]
    #: On a stored day, whether the late entry added a part, a closed account given back too
    #: (#2164); the card's panel says so (#1559). False on a computed day and on the live figure.
    late_entry: bool = False
    #: On a stored day, whether an account hidden since was taken off it (#1743): the figure is
    #: then not the one recorded on that date, and the card's panel says so. False elsewhere.
    less_hidden: bool = False
    #: The figure in the installation's base, or None: a currency without a quote, a card whose
    #: sign was never established, a missing twin, or a day on which nothing was known yet.
    figure: Money | None = None


def _counted(
    history: History, day: date, holdings: Iterable[Holding]
) -> tuple[Money | None, int, set[str]]:
    """The sum in the base of the holdings known on `day`, how many were known, and the legs left
    out; None where a part or a currency is withheld. FOLDED PER STEP AS THE LIVE FIGURE IS (#1999,
    `net_worth.compute_net_worth_in_base`): the accounts' savings half and the rest, then each other
    leg, each currency's total in a step converted once at the quotes of `day` (`fx.sum_to_base`)."""
    steps: dict[tuple[str, bool], list[Money]] = {}
    withheld = False
    counted = 0
    unknown: set[str] = set()
    for holding in holdings:
        value = holding.exact_on(day)
        if value is None:
            unknown.add(holding.leg)
            continue
        counted += 1
        parts = steps.setdefault(
            (holding.leg, holding.leg == LEG_ACCOUNT and holding.kind == SAVINGS_KIND), []
        )
        for part in value:
            if part is None:
                withheld = True
            elif holding.sign < 0:
                # A debt subtracts.
                parts.append(from_minor(-to_minor(part), part.currency))
            else:
                parts.append(part)
    if withheld:
        return None, counted, unknown
    quotes = history.quotes_on(day)
    total = exact_figures.add(
        (fx.sum_to_base(parts, history.base, quotes, history.coin_prices) for parts in steps.values()),
        history.base,
    )
    return total, counted, unknown


def resolve(history: History, day: date) -> NetWorthDay:
    """Net worth on `day` from the rows alone: the three cases of the module docstring, in `Money`
    of the base."""
    i = bisect_right(history.snapshot_days, day)
    if i == 0:
        total, counted, unknown = _counted(history, day, (h for h in history.holdings if h.open_on(day)))
        # An empty sum is not a net worth of zero, and a withheld part withholds the figure.
        figure = total if counted else None
        return NetWorthDay(
            day=day,
            as_of=day,
            computed=True,
            unknown_legs=tuple(sorted(unknown)),
            figure=figure,
        )
    stored_day, stored = history.snapshots[i - 1]
    late, late_counted, _unknown = _counted(
        history,
        stored_day,
        (
            *(h for h in history.holdings if h.created > stored_day and h.open_on(stored_day)),
            *history.missed_then(stored_day),
        ),
    )
    # Less what the snapshot held that counts nowhere now (#1743, case 1 of the module docstring);
    # one whose value cannot be stated stays in: an account that counts nowhere withholds no figure.
    stated = [
        holding
        for holding in history.held_then(stored_day)
        if _counted(history, stored_day, (holding,))[0] is not None
    ]
    held, held_counted, _not_known = _counted(history, stored_day, stated)
    # A stored snapshot is a total of the base and is never converted again.
    snapshot = _money(stored, history.base)
    figure = (
        None if snapshot is None or late is None or held is None else snapshot + late - held
    )
    return NetWorthDay(
        day=day,
        as_of=stored_day,
        computed=False,
        unknown_legs=(),
        late_entry=late_counted > 0,
        less_hidden=held_counted > 0,
        figure=figure,
    )


def _month_ends(start: date, end: date) -> list[date]:
    """Every last day of a month from `start` to `end`, both included."""
    ends: list[date] = []
    year, month = start.year, start.month
    while True:
        last = date(year, month, calendar.monthrange(year, month)[1])
        if last > end:
            return ends
        ends.append(last)
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)


def series_days(
    history: History, *, from_date: date | None, to_date: date | None, today: date
) -> list[date]:
    """The days a chart of net worth draws from `from_date` to `to_date`, oldest first.

    Every stored snapshot in the window, today's included when one is stored (the caller puts the
    live figure there). Before the first snapshot, where nothing was measured, one computed point
    per month end plus the window's edges: its first day, or the first day anything is known when
    the window starts earlier, and its last day when the window ends before the snapshots begin.
    Today is never computed; it is the live figure's.
    """
    last = today if to_date is None else min(to_date, today)
    days = {
        day
        for day in history.snapshot_days
        if (from_date is None or day >= from_date) and day <= last
    }
    first_known = history.first_known
    if first_known is None:
        return sorted(days)
    start = first_known if from_date is None else max(from_date, first_known)
    end = min(last, today - timedelta(days=1))
    if history.snapshot_days:
        end = min(end, history.snapshot_days[0] - timedelta(days=1))
    if start <= end:
        days.add(start)
        days.update(_month_ends(start, end))
        if to_date is not None and start <= to_date <= end:
            days.add(to_date)
    return sorted(days)


async def _stored_snapshots(db: AsyncSession) -> tuple[tuple[date, int | None], ...]:
    from app.models.net_worth_snapshot import NetWorthSnapshot

    rows = await db.execute(
        select(NetWorthSnapshot.snapshot_date, NetWorthSnapshot.total_balance_minor).order_by(
            NetWorthSnapshot.snapshot_date
        )
    )
    return tuple(rows.tuples().all())


async def _first_measured(
    db: AsyncSession, ids: Sequence[str] | None = None
) -> dict[str, date]:
    """Each account's first day measured: its first daily row written on that day itself (#1559).

    `record_net_worth_snapshot` writes today's row for every account it can count; the backfill
    writes the days before it all at once, and those are a walk, not a measurement. So a row counts
    only when it was written before its own day ended in the installation's zone (`local_date_of`,
    #1983): the nightly writer's 23:55 is past 22:00 UTC on an Amsterdam winter day. SQL keeps the
    rows written less than 36 hours after their day began in UTC, the latest any zone's day ends
    (UTC-12); it compares the two as text, and both begin "YYYY-MM-DD HH:MM:SS".
    """
    from app.models.account_balance_snapshot import AccountBalanceSnapshot

    query = select(
        AccountBalanceSnapshot.account_id,
        AccountBalanceSnapshot.snapshot_date,
        AccountBalanceSnapshot.created_at,
    ).where(
        AccountBalanceSnapshot.created_at
        < func.datetime(AccountBalanceSnapshot.snapshot_date, "+36 hours")
    )
    if ids is not None:
        query = query.where(AccountBalanceSnapshot.account_id.in_(ids))
    rows = await db.execute(query.order_by(AccountBalanceSnapshot.snapshot_date))
    first: dict[str, date] = {}
    for account_id, day, stamp in rows.tuples():
        if account_id not in first and local_date_of(stamp) <= day:
            first[account_id] = day
    return first


async def _periods_out(
    db: AsyncSession, ids: Sequence[str] | None = None
) -> dict[str, tuple[tuple[date, date | None], ...]]:
    """Each account's periods out (`Holding.out`), oldest first."""
    from app.models.account_hide_period import AccountHidePeriod

    query = select(
        AccountHidePeriod.account_id, AccountHidePeriod.hidden_on, AccountHidePeriod.restored_on
    ).order_by(AccountHidePeriod.account_id, AccountHidePeriod.hidden_on, AccountHidePeriod.id)
    if ids is not None:
        query = query.where(AccountHidePeriod.account_id.in_(ids))
    grouped: dict[str, list[tuple[date, date | None]]] = {}
    for account_id, first, back in (await db.execute(query)).tuples().all():
        grouped.setdefault(account_id, []).append((first, back))
    return {account_id: tuple(held) for account_id, held in grouped.items()}


def _stated_from(
    is_manual: bool, source: str | None, as_of: date | None, created: date
) -> date | None:
    """The first day a hand-kept account's balance was stated for (#1559): the day it was created,
    which is when the form states it, or `balance_as_of` when a statement is dated before that. A
    restatement moves `balance_as_of` on and leaves this day where it was. None when the bank
    states the balance, a pot whose own bank was linked since included: every sync stamps its
    `balance_as_of` with today, which would start it on no past day at all."""
    if not is_manual or source == _BANK_STATED:
        return None
    return created if as_of is None else min(as_of, created)


async def _bank_facts(
    db: AsyncSession, accounts: Sequence[Any], base: str
) -> tuple[dict[str, tuple[tuple[date, int], ...]], set[str]]:
    """What the bank's own figures say about walking these accounts back (#1635, ADR-0038), in
    whole minor units of each account's currency (a row without one is in `base`).

    `accounts` are account rows whose balance the bank states (`_FROM_THE_BANK`). Two answers:

    - THE ANCHORS of each, oldest first, as (booking_date, balance): every booking that carries the
      balance the bank left after it, not pending, and alone on its day among the rows
      `moved_its_balance` keeps. A day is walked back from the first of them on or after it.
      Alone, because with a second booking that day it is not known which came last, so neither
      balance is the day's close. A balance in another currency than the account's is not its own
      and anchors nothing (#1559); neither does one that is no whole amount of that currency, one
      the sign rule refuses, nor any on an account whose balance today it refuses (#410): a figure
      withheld now stays withheld on every day.
    - THE ACCOUNTS THAT STAND STILL: their daily rows written on their own day (what the bank said
      that day, not a walk filled in afterwards) were equal around more than half the days their
      walked bookings moved them (`_STILL_AROUND`), over at least `_STILL_MIN_DAYS` such days.
      Their bank balance does not follow their bookings, so walking those back would move a figure
      the bank never moved.

    A payload is kilobytes a row, and an account can carry a running balance on most of its
    bookings: the payload is searched as JSON in SQL, and only the fields read here leave it.
    """
    from app.models.account_balance_snapshot import AccountBalanceSnapshot
    from app.models.transaction import Transaction
    from app.services.duplicate_pairs import moved_its_balance
    from app.services.same_booking import PENDING_STATUSES, is_pending

    rows = {row.id: row for row in accounts}
    ids = list(rows)
    payload = Transaction.raw_payload
    carries = or_(*(payload[key].as_string().is_not(None) for key in _RUNNING_KEYS))
    status = func.upper(func.coalesce(payload["status"].as_string(), ""))
    alone = (
        select(Transaction.account_id, Transaction.booking_date)
        .where(Transaction.account_id.in_(ids), moved_its_balance())
        .group_by(Transaction.account_id, Transaction.booking_date)
        .having(func.count() == 1)
        .subquery()
    )
    held: dict[str, list[tuple[date, int]]] = {}
    candidates = await db.execute(
        select(
            Transaction.account_id,
            Transaction.booking_date,
            payload["status"],
            *(payload[key] for key in _RUNNING_KEYS),
        )
        .select_from(Transaction)
        .join(
            alone,
            and_(
                alone.c.account_id == Transaction.account_id,
                alone.c.booking_date == Transaction.booking_date,
            ),
        )
        .where(
            Transaction.account_id.in_(ids),
            moved_its_balance(),
            carries,
            status.notin_(sorted(PENDING_STATUSES)),
        )
        .order_by(Transaction.booking_date)
    )
    for account_id, day, state, *running in candidates.all():
        raw = {"status": state, **dict(zip(_RUNNING_KEYS, running, strict=True))}
        stated = None if is_pending(raw) else _running_balance(raw)
        if stated is None:
            continue
        amount, currency = stated
        row = rows[account_id]
        own = (row.currency or base).upper()
        kind, manual, source = row.manual_account_kind, row.is_manual, row.balance_source
        minor = _whole(amount, own)
        if (
            (currency or own).upper() != own
            or minor is None
            or card_balance.is_unverified_minor(minor, kind, is_manual=manual, source=source)
            or card_balance.is_unverified_minor(
                row.balance_minor, kind, is_manual=manual, source=source
            )
        ):
            continue
        held.setdefault(account_id, []).append((day, minor))
    anchors = {account_id: tuple(days) for account_id, days in held.items()}

    live: dict[str, dict[date, int]] = {}
    for account_id, day, balance, stamp in (
        await db.execute(
            select(
                AccountBalanceSnapshot.account_id,
                AccountBalanceSnapshot.snapshot_date,
                AccountBalanceSnapshot.balance_minor,
                AccountBalanceSnapshot.created_at,
            ).where(AccountBalanceSnapshot.account_id.in_(ids))
        )
    ).all():
        if balance is not None and local_date_of(stamp) == day:
            live.setdefault(account_id, {})[day] = balance
    still: set[str] = set()
    if not live:
        return anchors, still
    moved: dict[str, set[date]] = {}
    minor_sum = Transaction.amount_minor
    for account_id, day, total, unread in (
        await db.execute(
            select(
                Transaction.account_id,
                Transaction.booking_date,
                func.sum(minor_sum),
                func.count() - func.count(minor_sum),
            )
            .where(
                Transaction.account_id.in_(list(live)),
                Transaction.booking_date >= min(min(days) for days in live.values()),
                Transaction.booking_date <= max(max(days) for days in live.values()),
                moved_its_balance(),
            )
            .group_by(Transaction.account_id, Transaction.booking_date, Transaction.currency)
        )
    ).all():
        # Per currency, never added raw: a day moved it when any currency's bookings did, and a
        # booking whose twin is missing is no proof that it did not.
        if total or unread:
            moved.setdefault(account_id, set()).add(day)
    for account_id, days in live.items():
        compared = stood = 0
        for day in moved.get(account_id, ()):
            around = [days[near] for step in _STILL_AROUND if (near := day + step) in days]
            if len(around) < len(_STILL_AROUND):
                continue
            compared += 1
            stood += max(around) == min(around)
        if compared >= _STILL_MIN_DAYS and 2 * stood > compared:
            still.add(account_id)
    return anchors, still


async def load_holdings(
    db: AsyncSession,
    *,
    active_only: bool = True,
    created_after: date | None = None,
    walk_to: date | None = None,
    gone: bool = False,
    switched_off: bool = False,
) -> tuple[Holding, ...]:
    """Every component of net worth with its dated facts, each table read once.

    `active_only` is how the figure counts, the live one and every day here. The entry marker reads
    every row, because a component switched off since still entered the series. `created_after`
    keeps only the components created after that local day: all a snapshot day's late entry needs,
    so a day inside the stored series does not read every booking there is. `walk_to` answers that
    one day only: an account's bookings after it come summed per currency, in SQL, with the day of
    its first booking beside them, instead of one row per booking. An account whose balance the
    bank states carries what the bank's own figures say about its walk (`_bank_facts`, #1635).
    `gone` reads only the accounts out of every total since a day on file (`History.gone`), walked
    as any account is, with their periods out. `switched_off` reads the assets, debts, investments
    and wallets switched off since as well (`active` False), the accounts still as `active_only`
    says (`components_on`, RPT-6). Every amount is its twin (`Holding`).
    """
    from app.models.account import Account
    from app.models.account_hide_period import AccountHidePeriod
    from app.models.crypto_wallet import CryptoWallet
    from app.models.investment import Investment
    from app.models.investment_snapshot import InvestmentSnapshot
    from app.models.manual_asset import LIABILITY_KINDS, ManualAsset, ManualAssetValuation
    from app.models.transaction import Transaction
    from app.services.duplicate_pairs import moved_its_balance

    base = await fx.get_base_currency(db)

    def code(currency: str | None) -> str:
        """A row's currency as its twin is in: a row without one is in the base."""
        return (currency or base).upper()

    def kept(rows: Sequence[Any]) -> list[tuple[Any, date]]:
        """Each row with the local day it was created, less the rows `created_after` drops."""
        out: list[tuple[Any, date]] = []
        for row in rows:
            created = local_date_of(row.created_at)
            if created_after is None or created > created_after:
                out.append((row, created))
        return out

    holdings: list[Holding] = []

    # Counted as the live figure counts it (#1621): an account hidden or left out is on no
    # calculated day either, and a closed one on the days up to its closing day (#1078).
    account_query = select(
        Account.id,
        Account.balance_minor,
        Account.currency,
        Account.manual_account_kind,
        Account.is_manual,
        Account.counts_in_totals().label("counts"),
        Account.balance_source,
        Account.balance_as_of,
        Account.created_at,
        Account.closed_on,
        Account.counts_while_open().label("while_open"),
    )
    if gone:
        # Out now in an open period: one out since a day nothing kept has none, and stays in.
        account_query = account_query.where(
            not_(Account.counts_in_totals()),
            Account.id.in_(
                select(AccountHidePeriod.account_id).where(AccountHidePeriod.restored_on.is_(None))
            ),
        )
    elif active_only:
        account_query = account_query.where(Account.counts_while_open())
    accounts = kept((await db.execute(account_query)).all())
    moves: dict[str | None, list[Move]] = {}
    moved_in: dict[str | None, list[Move]] = {}
    booked_from: dict[str | None, date] = {}
    measured_from: dict[str, date] = {}
    anchors: dict[str, tuple[tuple[date, int], ...]] = {}
    still: set[str] = set()
    periods: dict[str, tuple[tuple[date, date | None], ...]] = {}
    minor = Transaction.amount_minor
    # A sum with a row whose twin is missing is no sum (SQL's would skip the row): withheld.
    summed = (func.sum(minor), func.count() - func.count(minor))
    # A pot's move by the transfer pass stands while the bank row does: hiding, merging or undoing
    # that row reverses the move on the pot (`transactions._reverse_manual_balance`), so a hidden
    # row is not walked out of the pot.
    _still_moves_the_pot = Transaction.duplicate_of_id.is_(None)
    if accounts:
        ids = [row.id for row, _created in accounts]
        pot_codes = {row.id: code(row.currency) for row, _created in accounts}
        measured_from = await _first_measured(db, ids)
        if gone:
            periods = await _periods_out(db, ids)
        # A balance the bank states is walked by what the bank's own figures say (#1635); a balance
        # a person typed is the reader's, and its walk stays as it was.
        stated = [row for row, _created in accounts if row.balance_source in _FROM_THE_BANK]
        if stated:
            anchors, still = await _bank_facts(db, stated, base)
        if walk_to is None:
            # ONE ROW A DAY, NOT ONE A BOOKING (#2696): the walk only ever cuts between two days
            # (`walked_on` bisects on the day), so each day's bookings of a currency come summed in
            # SQL, in whole minor units as the walk adds them, with a None beside the sum when one of
            # them has no twin. Every figure is the one the rows gave; a five-year ledger reads
            # about a tenth of the rows.
            booked_rows = await db.execute(
                select(Transaction.account_id, Transaction.booking_date, Transaction.currency, *summed)
                .where(Transaction.account_id.in_(ids), moved_its_balance())
                .group_by(Transaction.account_id, Transaction.booking_date, Transaction.currency)
                .order_by(Transaction.booking_date)
            )
            for account_id, booked, currency, total, unread in booked_rows.all():
                on_file = moves.setdefault(account_id, [])
                if total is not None:
                    on_file.append((booked, total, code(currency)))
                if unread:
                    on_file.append((booked, None, code(currency)))
            # Oldest first in Python, not in SQL: an ORDER BY on the day made the planner walk the
            # whole table by its date index to find the few rows a pot holds.
            moved_rows = await db.execute(
                select(
                    Transaction.moved_manual_account_id,
                    Transaction.booking_date,
                    minor,
                    Transaction.currency,
                    Transaction.moved_manual_minor_units,
                )
                .where(Transaction.moved_manual_account_id.in_(ids), _still_moves_the_pot)
            )
            for pot_id, booked, amount, currency, kept_move in sorted(
                moved_rows.all(), key=lambda row: row[1]
            ):
                if kept_move is not None:
                    # THE MOVE AS THE PASS MADE IT (#2273): kept in the pot's own currency (#1743).
                    moved_in.setdefault(pot_id, []).append((booked, -kept_move, pot_codes[pot_id]))
                    continue
                moved_in.setdefault(pot_id, []).append(
                    (booked, None if amount is None else -amount, code(currency))
                )
        else:
            # One day: what moved after it, summed per currency, dated the day after so the walk
            # takes all of it; and each account's first booking, which is what it is known from.
            after = walk_to + timedelta(days=1)
            first_rows = await db.execute(
                select(Transaction.account_id, func.min(Transaction.booking_date))
                .where(Transaction.account_id.in_(ids), moved_its_balance())
                .group_by(Transaction.account_id)
            )
            booked_from = dict(first_rows.tuples().all())
            sum_query = (
                select(Transaction.account_id, Transaction.currency, *summed)
                .where(
                    Transaction.account_id.in_(ids),
                    Transaction.booking_date > walk_to,  # balance:allow-unbounded-window: a walk back from the balance now takes every booking after the day, as the full walk above does
                    moved_its_balance(),
                )
                .group_by(Transaction.account_id, Transaction.currency)
            )
            # The day is walked from the first anchor on or after it (#1635). When that anchor is
            # later than the day, what was booked after the anchor comes as a sum of its own, dated
            # the day after it: that walk leaves it out, and a booking in another currency in it
            # still ends the walk, as it does in the full walk above.
            reaching: dict[str, date] = {}
            for account_id, held in anchors.items():
                anchor_day = next((day for day, _stated in held if day >= walk_to), walk_to)
                if anchor_day > walk_to:
                    reaching[account_id] = anchor_day
            queries: list[tuple[Any, dict[str, date]]] = [(sum_query, {})]
            if reaching:
                past = or_(
                    *(
                        and_(
                            Transaction.account_id == account_id,
                            Transaction.booking_date > anchor_day,
                        )
                        for account_id, anchor_day in reaching.items()
                    )
                )
                queries = [(sum_query.where(not_(past)), {}), (sum_query.where(past), reaching)]
            for query, anchored in queries:
                for account_id, currency, total, unread in (await db.execute(query)).all():
                    since = anchored.get(account_id)
                    moved_on = after if since is None else since + timedelta(days=1)
                    moves.setdefault(account_id, []).append(
                        (moved_on, None if unread else total, code(currency))
                    )
            moved_after = (
                Transaction.moved_manual_account_id.in_(ids),
                Transaction.booking_date > walk_to,  # balance:allow-unbounded-window: the same walk back, for what the transfer pass moved into a pot
                _still_moves_the_pot,
            )
            # A pot walked from an anchor later than the day (#1635) leaves out what the pass moved
            # into it after that anchor, as it leaves out its own bookings there: those moves come
            # as sums of their own, dated the day after the anchor, which no walk back from it
            # takes. Before, they were dated the day after the day asked, and taken off a figure
            # the anchor already states.
            moved_parts: list[tuple[tuple[Any, ...], dict[str, date]]] = [((), {})]
            if reaching:
                moved_past = or_(
                    *(
                        and_(
                            Transaction.moved_manual_account_id == account_id,
                            Transaction.booking_date > anchor_day,
                        )
                        for account_id, anchor_day in reaching.items()
                    )
                )
                moved_parts = [((not_(moved_past),), {}), ((moved_past,), reaching)]
            for split, anchored in moved_parts:
                # A move the pass kept is summed in the pot's own currency (#2273), as the full walk
                # takes it; one made before the column kept one by its row, as before.
                kept_sum_rows = await db.execute(
                    select(
                        Transaction.moved_manual_account_id,
                        func.sum(Transaction.moved_manual_minor_units),
                    )
                    .where(*moved_after, *split, Transaction.moved_manual_minor_units.is_not(None))
                    .group_by(Transaction.moved_manual_account_id)
                )
                for pot_id, total in kept_sum_rows.all():
                    since = anchored.get(pot_id)
                    moved_on = after if since is None else since + timedelta(days=1)
                    moved_in.setdefault(pot_id, []).append((moved_on, -total, pot_codes[pot_id]))
                moved_sum_rows = await db.execute(
                    select(Transaction.moved_manual_account_id, Transaction.currency, *summed)
                    .where(*moved_after, *split, Transaction.moved_manual_minor_units.is_(None))
                    .group_by(Transaction.moved_manual_account_id, Transaction.currency)
                )
                for pot_id, currency, total, unread in moved_sum_rows.all():
                    since = anchored.get(pot_id)
                    moved_on = after if since is None else since + timedelta(days=1)
                    moved_in.setdefault(pot_id, []).append(
                        (moved_on, None if unread else -total, code(currency))
                    )
    for row, created in accounts:
        unverified = card_balance.is_unverified_minor(
            row.balance_minor, row.manual_account_kind, is_manual=row.is_manual,
            source=row.balance_source,
        )
        holdings.append(
            Holding(
                leg=LEG_ACCOUNT,
                currency=code(row.currency),
                created=created,
                balance=None if unverified else row.balance_minor,
                moves=tuple(moves.get(row.id, ())),
                # Once the pot's own bank is linked its balance is the bank's, and its synced
                # bookings carry the incoming side of every earlier transfer: walking the pass's
                # moves back as well would take them off twice.
                moved_in=(
                    ()
                    if row.balance_source == _BANK_STATED
                    else tuple(moved_in.get(row.id, ()))
                ),
                # Summed moves carry no first day, so it comes beside them; None without a booking.
                booked_from=booked_from.get(row.id) if walk_to is not None else None,
                stated_from=_stated_from(
                    row.is_manual, row.balance_source, row.balance_as_of, created
                ),
                measured_from=measured_from.get(row.id),
                anchors=anchors.get(row.id, ()),
                walked=row.id not in still,
                active=bool(row.counts),
                kind=row.manual_account_kind,
                out=periods.get(row.id, ()),
                closed_on=row.closed_on if row.while_open else None,
            )
        )
    if gone:
        return tuple(holdings)

    asset_query = select(
        ManualAsset.id,
        ManualAsset.kind,
        ManualAsset.currency,
        ManualAsset.is_active,
        ManualAsset.created_at,
        ManualAsset.updated_at,
    )
    if active_only and not switched_off:
        asset_query = asset_query.where(ManualAsset.is_active.is_(True))
    assets = kept((await db.execute(asset_query)).all())
    valuations: dict[str, list[tuple[date, int | None]]] = {}
    if assets:
        valuation_rows = await db.execute(
            select(
                ManualAssetValuation.asset_id,
                ManualAssetValuation.as_of,
                ManualAssetValuation.value_minor,
            )
            .where(ManualAssetValuation.asset_id.in_([row.id for row, _created in assets]))
            .order_by(ManualAssetValuation.as_of, ManualAssetValuation.created_at)
        )
        for asset_id, as_of, value in valuation_rows.all():
            valuations.setdefault(asset_id, []).append((as_of, value))
    for row, created in assets:
        holdings.append(
            Holding(
                leg=LEG_LIABILITY if row.kind in LIABILITY_KINDS else LEG_ASSET,
                currency=code(row.currency),
                created=created,
                observed=tuple(valuations.get(row.id, ())),
                active=bool(row.is_active),
                changed=None if row.is_active else local_date_of(row.updated_at),
                kind=str(row.kind),
            )
        )

    investment_query = select(
        Investment.id,
        Investment.currency,
        Investment.current_value_minor,
        Investment.last_valued,
        Investment.is_active,
        Investment.created_at,
        Investment.updated_at,
    )
    if active_only and not switched_off:
        investment_query = investment_query.where(Investment.is_active.is_(True))
    investments = kept((await db.execute(investment_query)).all())
    values: dict[str, list[tuple[date, int | None]]] = {}
    if investments:
        value_rows = await db.execute(
            select(
                InvestmentSnapshot.investment_id,
                InvestmentSnapshot.snapshot_date,
                InvestmentSnapshot.value_eur_minor,
            )
            .where(InvestmentSnapshot.investment_id.in_([row.id for row, _created in investments]))
            .order_by(InvestmentSnapshot.snapshot_date, InvestmentSnapshot.created_at)
        )
        for investment_id, day, value in value_rows.all():
            values.setdefault(investment_id, []).append((day, value))
    for row, created in investments:
        dated = values.get(row.id, [])
        if row.last_valued is not None and not any(
            day >= row.last_valued.date() for day, _value in dated
        ):
            # VALUED BY HAND (#1559): its own figure is true for the day `last_valued` names
            # (`investments.add_snapshot`, #1341, reads its date as written, a local time). With no
            # dated value on that day or later, that is its newest dated value, so it counts from
            # that day rather than on no calculated day at all; a new figure typed over it moves
            # the day on. A row typed in back-dated is older history and leaves the figure, as
            # `investments._keep_the_stated_figure` stores it (RPT-6).
            dated = [*dated, (row.last_valued.date(), row.current_value_minor)]
        holdings.append(
            Holding(
                leg=LEG_INVESTMENT,
                currency=code(row.currency),
                created=created,
                observed=tuple(dated),
                active=bool(row.is_active),
                changed=None if row.is_active else local_date_of(row.updated_at),
            )
        )

    wallet_query = select(CryptoWallet.is_active, CryptoWallet.created_at, CryptoWallet.updated_at)
    if active_only and not switched_off:
        wallet_query = wallet_query.where(CryptoWallet.is_active.is_(True))
    for row, created in kept((await db.execute(wallet_query)).all()):
        holdings.append(
            Holding(
                leg=LEG_CRYPTO,
                currency=None,
                created=created,
                active=bool(row.is_active),
                changed=None if row.is_active else local_date_of(row.updated_at),
            )
        )

    return tuple(holdings)


async def load_history(db: AsyncSession) -> History:
    """The stored snapshots, the active components and what they convert at, read once."""
    return History(
        snapshots=await _stored_snapshots(db),
        holdings=await load_holdings(db),
        **await _conversion(db),
        gone=await load_holdings(db, gone=True),
    )


async def _conversion(db: AsyncSession) -> dict[str, Any]:
    """What a `History` converts at: the base, the quotes now and the coins' prices
    (`exact_figures.conversion`), and every publication's quote."""
    conversion = await exact_figures.conversion(db)
    return {
        "base": conversion.base,
        "quotes": conversion.quotes,
        "coin_prices": conversion.coin_prices,
        "quote_history": await load_quote_history(db),
    }


async def net_worth_on(db: AsyncSession, day: date) -> NetWorthDay:
    """Net worth on one past day. Today and later are the live figure, which the caller reads."""
    snapshots = await _stored_snapshots(db)
    i = bisect_right(tuple(stored for stored, _total in snapshots), day)
    # Inside the stored series only a late entry can change the answer, so only the components
    # created after the snapshot that answers are read, walked to that snapshot's day. Before the
    # series every component is, walked to the day itself; each walk sums the bookings in SQL.
    # So are the accounts hidden since that it may hold (#1743); a calculated day reads none.
    answering = snapshots[i - 1][0] if i else None
    history = History(
        snapshots=snapshots,
        holdings=await load_holdings(
            db, created_after=answering, walk_to=answering if answering is not None else day
        ),
        **await _conversion(db),
        gone=() if answering is None else await load_holdings(db, walk_to=answering, gone=True),
    )
    return resolve(history, day)


async def components_on(
    db: AsyncSession, day: date
) -> list[tuple[Holding, list[Money | None] | None]]:
    """Every component that may have counted on a past `day`, with its value that day, or None
    where Balance cannot state it: what the report's statement of net worth itemizes for a period
    that ended before today (RPT-6, #2825), and withholds a line over. Today and later are the live
    figure's.

    The components a calculated day counts (`resolve`), each at `Holding.exact_on`, None while it
    is not known (a wallet's always: a wallet keeps no history), where `resolve` leaves it out and
    names its leg. An asset, a debt, an investment or a wallet switched off since is None where it
    was there by then or known by then: the day it was switched off is not on file, and a stored
    snapshot of that day held it. Two are left out, as the series leaves them out (#2899): one
    switched off whose last change (`Holding.changed`) came before the day, which was off by then;
    and, on a day inside the stored series, one created after the day whose value that day is not
    known, which a stored day counts only once it is known (the late entry of `resolve`).
    """
    from app.models.net_worth_snapshot import NetWorthSnapshot

    first_stored = (await db.execute(select(func.min(NetWorthSnapshot.snapshot_date)))).scalar()
    stored = first_stored is not None and first_stored <= day
    components: list[tuple[Holding, list[Money | None] | None]] = []
    for h in await load_holdings(db, walk_to=day, switched_off=True):
        if not h.open_on(day) or (h.changed is not None and h.changed < day):
            continue
        value = h.exact_on(day)
        if value is None and h.created > day and (stored or not h.active):
            continue
        components.append((h, value if h.active or h.leg == LEG_ACCOUNT else None))
    return components


async def arrived_after(db: AsyncSession, day: date, stored_day: date) -> list[Money | None]:
    """What the bookings that reached Balance after the snapshot of `stored_day` moved in the
    accounts a past `day` counts, up to that day: each currency's sum, None where a row's twin is
    missing (#2899). The statement of net worth reads it where its composed day and the stored
    snapshot disagree: when these bookings are the whole difference, its lines stand.

    A snapshot is written on its own day only (`sync_service`), so a row created on a later local
    day arrived after its last write: booked on or before `day`, it is in that day's walk back from
    the balance now and was not in the balance the snapshot measured. An account created after
    `stored_day` was in no snapshot; the series values it on that day (the late entry of
    `resolve`), so only its rows booked after `stored_day` count. A pot the transfer pass moved for
    such a row was moved after it, so that move counts too, as the pot's walk reads it."""
    from app.core.timezone import local_tz
    from app.models.account import Account
    from app.models.account_hide_period import AccountHidePeriod
    from app.models.transaction import Transaction
    from app.services.duplicate_pairs import moved_its_balance

    base = await fx.get_base_currency(db)
    # The first moment of the local day after `stored_day`, as the naive UTC the columns hold.
    arrived = (
        datetime.combine(stored_day + timedelta(days=1), time(), tzinfo=local_tz())
        .astimezone(UTC)
        .replace(tzinfo=None)
    )
    minor = Transaction.amount_minor
    summed = (func.sum(minor), func.count() - func.count(minor))

    def late(column: Any, *where: Any) -> Any:
        """The rows on the accounts `column` names that the day counts (as `load_holdings` and
        `Holding.open_on` count them, with `where`), booked by `day` and arrived after the snapshot:
        on an account it held, all of them; on one created later, those booked after its day. An
        account out of every total on any day from the snapshot's to `day` (a period out holding
        that day, as `Holding.out_since` reads one, a start not on file included) was not in that
        snapshot or not in that day, so its rows explain nothing."""
        out_then = select(AccountHidePeriod.account_id).where(
            AccountHidePeriod.hidden_on <= day,
            or_(AccountHidePeriod.restored_on.is_(None), AccountHidePeriod.restored_on > stored_day),
        )
        counted = (
            Account.counts_while_open(),
            or_(Account.closed_on.is_(None), Account.closed_on >= day),
            Account.id.not_in(out_then),
            *where,
        )
        held = select(Account.id).where(*counted, Account.created_at < arrived)
        newer = select(Account.id).where(*counted, Account.created_at >= arrived)
        return and_(
            Transaction.booking_date <= day,
            Transaction.created_at >= arrived,
            or_(
                column.in_(held),
                and_(column.in_(newer), Transaction.booking_date > stored_day),
            ),
        )

    moved: list[Money | None] = []
    for currency, total, unread in (
        await db.execute(
            select(Transaction.currency, *summed)
            .where(late(Transaction.account_id), moved_its_balance())
            .group_by(Transaction.currency)
        )
    ).all():
        moved.append(None if unread else _money(total, (currency or base).upper()))
    # The pot's side, as `load_holdings` walks it: not once its own bank states its balance, and
    # only while the bank row stands; the move the pass kept, in the pot's currency, else the row's.
    pot = late(
        Transaction.moved_manual_account_id,
        or_(Account.balance_source.is_(None), Account.balance_source != _BANK_STATED),
    )
    standing = Transaction.duplicate_of_id.is_(None)
    kept = Transaction.moved_manual_minor_units
    pot_codes = {
        pot_id: (currency or base).upper()
        for pot_id, currency in (await db.execute(select(Account.id, Account.currency))).all()
    }
    for pot_id, total in (
        await db.execute(
            select(Transaction.moved_manual_account_id, func.sum(kept))
            .where(pot, standing, kept.is_not(None))
            .group_by(Transaction.moved_manual_account_id)
        )
    ).all():
        moved.append(_money(-total, pot_codes[pot_id]))
    for currency, total, unread in (
        await db.execute(
            select(Transaction.currency, *summed)
            .where(pot, standing, kept.is_(None))
            .group_by(Transaction.currency)
        )
    ).all():
        moved.append(None if unread else _money(-total, (currency or base).upper()))
    return moved


async def entries(db: AsyncSession) -> list[tuple[date, str]]:
    """Every component's entry day (`entry_day`) and leg, active or not, from a light read.

    Only the first day each is known is needed, so bookings, valuations, dated values and daily
    rows are read as their earliest day per component, and bookings also as their newest per
    currency, where a walk ends (#1559); in SQL, not row by row: this runs on every summary.
    """
    from app.models.account import HIDE_DAY_NOT_ON_FILE, Account
    from app.models.crypto_wallet import CryptoWallet
    from app.models.investment import Investment
    from app.models.investment_snapshot import InvestmentSnapshot
    from app.models.manual_asset import LIABILITY_KINDS, ManualAsset, ManualAssetValuation
    from app.models.transaction import Transaction
    from app.services.duplicate_pairs import moved_its_balance

    snapshot_days = tuple(day for day, _total in await _stored_snapshots(db))
    measured_from = await _first_measured(db)
    base = await fx.get_base_currency(db)
    holdings: list[Holding] = []

    # Per account and currency, the first and the newest booking that moved it: the first starts
    # the account, and the newest in another currency than its own is where its walk ends (#1559).
    first_booked: dict[str, date] = {}
    newest: dict[str, list[Move]] = {}
    for account_id, code, earliest, latest in (
        await db.execute(
            select(
                Transaction.account_id,
                Transaction.currency,
                func.min(Transaction.booking_date),
                func.max(Transaction.booking_date),
            )
            .where(moved_its_balance())
            .group_by(Transaction.account_id, Transaction.currency)
        )
    ).tuples().all():
        if account_id is None:  # a row with no account moves no balance
            continue
        first_booked[account_id] = min(earliest, first_booked.get(account_id, earliest))
        newest.setdefault(account_id, []).append((latest, 0, (code or base).upper()))
    periods = await _periods_out(db)
    stays: list[tuple[date, str]] = []
    for (
        account_id, active, currency, is_manual, source, as_of, created_at, balance, kind,
    ) in (
        await db.execute(
            select(
                Account.id,
                # As the loader counts it (#1621, #1078): hidden enters as inactive, closed as open.
                Account.counts_while_open().label("counts"),
                Account.currency,
                Account.is_manual,
                Account.balance_source,
                Account.balance_as_of,
                Account.created_at,
                Account.balance_minor,
                Account.manual_account_kind,
            )
        )
    ).all():
        created = local_date_of(created_at)
        holding = Holding(
            leg=LEG_ACCOUNT,
            currency=(currency or base).upper(),
            created=created,
            booked_from=first_booked.get(account_id),
            # Each currency's newest booking, at no amount: all `known_from` reads of them.
            moves=tuple(newest.get(account_id, [])),
            stated_from=_stated_from(is_manual, source, as_of, created),
            measured_from=measured_from.get(account_id),
            active=bool(active),
            out=periods.get(account_id, ()),
        )
        if not active and any(back is None for _first, back in holding.out):
            # OUT SINCE A KNOWN DAY, IT ENTERS NOWHERE (#1743, #1974), unless the first stored day
            # outside its periods on file is in one whose start nothing kept, is not known there, or
            # its balance now is no figure (`card_balance.is_unverified_minor`): it enters there.
            there = next(
                (
                    day
                    for day in snapshot_days
                    if day >= created and holding.out_since(day) in (None, HIDE_DAY_NOT_ON_FILE)
                ),
                None,
            )
            first = holding.known_from
            stated = not card_balance.is_unverified_minor(
                balance, kind, is_manual=is_manual, source=source
            )
            if there is None or (
                holding.out_since(there) is None and first is not None and first <= there and stated
            ):
                continue
            stays.append((there, LEG_ACCOUNT))
            continue
        holdings.append(holding)

    first_valued = dict(
        (
            await db.execute(
                select(ManualAssetValuation.asset_id, func.min(ManualAssetValuation.as_of)).group_by(
                    ManualAssetValuation.asset_id
                )
            )
        ).tuples().all()
    )
    for asset_id, kind, active, created_at in (
        await db.execute(
            select(ManualAsset.id, ManualAsset.kind, ManualAsset.is_active, ManualAsset.created_at)
        )
    ).all():
        first = first_valued.get(asset_id)
        holdings.append(
            Holding(
                leg=LEG_LIABILITY if kind in LIABILITY_KINDS else LEG_ASSET,
                currency=None,
                created=local_date_of(created_at),
                observed=((first, 0),) if first is not None else (),
                active=bool(active),
            )
        )

    first_dated = dict(
        (
            await db.execute(
                select(
                    InvestmentSnapshot.investment_id, func.min(InvestmentSnapshot.snapshot_date)
                ).group_by(InvestmentSnapshot.investment_id)
            )
        ).tuples().all()
    )
    for investment_id, active, created_at, last_valued in (
        await db.execute(
            select(
                Investment.id, Investment.is_active, Investment.created_at, Investment.last_valued
            )
        )
    ).all():
        first = first_dated.get(investment_id)
        if first is None and last_valued is not None:
            # Its own figure is its one dated value (#1559), as `load_holdings` reads it.
            first = last_valued.date()
        holdings.append(
            Holding(
                leg=LEG_INVESTMENT,
                currency=None,
                created=local_date_of(created_at),
                observed=((first, 0),) if first is not None else (),
                active=bool(active),
            )
        )

    for active, created_at in (
        await db.execute(select(CryptoWallet.is_active, CryptoWallet.created_at))
    ).all():
        holdings.append(
            Holding(
                leg=LEG_CRYPTO, currency=None, created=local_date_of(created_at), active=bool(active)
            )
        )

    return [*stays, *((entry_day(snapshot_days, holding), holding.leg) for holding in holdings)]


async def net_worth_series(
    db: AsyncSession, *, from_date: date | None, to_date: date | None, today: date
) -> list[NetWorthDay]:
    """The days `series_days` picks, each answered by `resolve`, from one read of the rows."""
    history = await load_history(db)
    return [
        resolve(history, day)
        for day in series_days(history, from_date=from_date, to_date=to_date, today=today)
    ]
