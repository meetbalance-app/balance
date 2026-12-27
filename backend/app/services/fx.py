"""Multi-currency exchange rates (F7).

Tracks rates against the euro, the ECB's pivot, and converts amounts so that net-worth and
cashflow aggregations across multiple currencies are summable, in the installation's base currency
(`get_base_currency`, #1851) on the exact paths and in euros on the float ones not yet converted.

Rate source: the official daily XML feed of the European Central Bank (ECB). Each publication is
also kept per day (`exchange_rate_history`, #1642), and `rates_on` gives the rates as they stood on
a given day, for a booking that must convert at its own day's rate.
On network errors or when running offline, the last known rate stays in the DB. An amount whose
currency has NO rate is not converted at all — `to_eur` yields NaN and the figure it belongs to is
withheld rather than estimated. See that function for why.

EXACT RATES BESIDE THE FLOAT ONES (#1848, ADR-0045). A refresh keeps the ECB's figure as published,
units per euro, as exact text (`quote`) beside its float inverse (`rate`, euros per unit), which
stays for the code #1849 has not converted. `load_quotes` and `quotes_on` read the quotes back as
`Decimal`, `load_coin_prices` a coin's price, `get_base_currency` the installation's base, and
`to_base`/`sum_to_base` convert a `Money` through the euro, rounded once per figure and once per
currency total by the money core's one rule. `load_rates`, `rates_on`, `to_eur` and `convert` are
unchanged.
"""
from __future__ import annotations

import logging
import math
import sys
import time
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta
from decimal import MAX_PREC, Context, Decimal
from fractions import Fraction
from typing import Any

import httpx
from defusedxml.common import DefusedXmlException
from defusedxml.ElementTree import fromstring as _safe_fromstring
from sqlalchemy import Select, event, func, select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.money import (
    Money,
    Unrounded,
    decimal_from_json,
    decimal_from_text,
    divide,
    from_minor,
    minor_exponent,
    quote_from_rate,
    to_float_for_unconverted,
)
from app.core.timezone import local_date_of, today_local
from app.models.app_setting import AppSetting
from app.models.exchange_rate import ExchangeRate, ExchangeRateHistory
from app.models.money_minor_triggers import BASE_CURRENCY_CACHE_KEY

logger = logging.getLogger(__name__)

#: The currency every ECB figure is quoted against (units per euro): the pivot of every conversion,
#: whatever an installation's base is (ADR-0045).
ECB_PIVOT = "EUR"
#: The pivot under the name it had while it was every installation's base (ADR-0003), kept for the
#: float reads #1849 has not converted (`net_worth_history`). It is NOT the installation's base,
#: which `get_base_currency` reads (#1851): a float rate here is euros per unit, so the currency
#: that needs no rate on a float path is the euro, whatever the base.
BASE_CURRENCY = ECB_PIVOT
#: The `app_settings` row that holds an installation's base currency (#1847).
_BASE_CURRENCY_KEY = "BASE_CURRENCY"
#: The rate source whose `rate` is the price it publishes, euros per coin (CoinGecko), and not the
#: inverse of an ECB quote. #1847's migration tells the two apart by the same `source`.
_PRICE_SOURCES = frozenset({"coingecko"})


class FxRefreshError(RuntimeError):
    """The ECB feed could not be read.

    Nothing is written when this is raised, so the last known rates stay in the database — the
    same "keep the last good value on failure" contract `crypto_service` refers to. What changes
    is that the failure is now SAYABLE: it used to come back as `0`, which is also what a feed
    with nothing new in it returns, so the screen had no way to tell the two apart and showed the
    same nothing for both.
    """

# Currency codes already warned about a missing rate — throttles the missing-rate log to once per
# process per code. The fold itself now yields NaN; this is the operator's copy of the same fact.
_warned_missing_rates: set[str] = set()

# ECB daily euro reference exchange rates (official XML feed).
# Published every working day around 16:00 CET.
_ECB_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
# The same publications, the last ninety days of them (#1642): read once, when the history holds
# too little to convert a recent booking at its own day's rate.
_ECB_HIST_90D_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist-90d.xml"
# Fewer distinct days than this in the history and the next refresh reads the ninety-day feed.
_HISTORY_BACKFILL_BELOW_DAYS = 30
_HTTP_TIMEOUT = 15.0

# XML namespace used in the ECB envelope
_ECB_NS = {
    "gesmes": "http://www.gesmes.org/xml/2002-08-01",
    "ecb": "http://www.ecb.int/vocabulary/2002-08-01/eurofxref",
}

# Short-TTL in-process memo for load_rates(). ECB rates change at most once a
# day, but a single dashboard page load recomputes live net worth several times
# (summary, networth, forecast, safe-to-spend), each calling load_rates() and
# re-running the same SELECT. Caching the result for a few seconds collapses
# those redundant identical reads. Single-process app, so a plain module-level
# cache guarded by a monotonic-clock TTL is sufficient (no cross-process needs).
# refresh_rates() invalidates it so a manual FX refresh is reflected at once.
_RATES_CACHE_TTL = 60.0
# Disabled under pytest so the test suite always reads the live DB (its per-test
# reset truncates exchange_rates without touching this module), matching the
# pre-cache behavior exactly. Mirrors the same "pytest in sys.modules" guard used
# in main.py. Tests that want to exercise the cache flip this flag explicitly.
_RATES_CACHE_ENABLED = "pytest" not in sys.modules
_rates_cache: dict[str, float] | None = None
_rates_cache_expires: float = 0.0


def _invalidate_rates_cache() -> None:
    """Drop the in-process load_rates() memo (used after a rate refresh)."""
    global _rates_cache, _rates_cache_expires
    _rates_cache = None  # pragma: no mutate
    _rates_cache_expires = 0.0  # pragma: no mutate


async def load_rates(db: AsyncSession) -> dict[str, float]:
    """Return a dict currency→(EUR per 1 unit). EUR is always 1.0.

    A stored rate that is no finite number above zero is none, and its currency is left out, so a
    conversion of it is withheld (#1867): the refresh before #1848 could store an infinite rate from
    a quote whose inverse overflows a float, and such a row can still be there."""
    global _rates_cache, _rates_cache_expires
    if _RATES_CACHE_ENABLED and _rates_cache is not None and time.monotonic() < _rates_cache_expires:
        # Hand back a copy so callers that mutate the dict can't poison the cache.
        return dict(_rates_cache)

    rows = await db.execute(select(ExchangeRate.currency, ExchangeRate.rate))
    rates: dict[str, float] = {ECB_PIVOT: 1.0}
    for currency, rate in rows.all():
        if 0 < rate < math.inf:
            rates[currency.upper()] = float(rate)

    if _RATES_CACHE_ENABLED:
        _rates_cache = dict(rates)
        _rates_cache_expires = time.monotonic() + _RATES_CACHE_TTL
    return rates


async def rates_on(db: AsyncSession, day: date) -> dict[str, float]:
    """The rates as they stood on `day`: per currency, the last ECB publication on or before it
    (#1642). The ECB publishes on TARGET working days only, so a Saturday booking takes Friday's.

    A currency with no publication on or before `day` in the history — a booking older than the
    history, or a currency the refresh has not recorded yet — takes the current rate, which is what
    every conversion used before the history existed: never worse than before, and never NaN for a
    currency that does have a rate. A publication that is no finite rate above zero is none, as in
    `load_rates` (#1867).
    """
    rates = await load_rates(db)
    rows = await db.execute(_last_publications(day))
    for currency, rate, _quote in rows.all():
        if 0 < rate < math.inf:
            rates[currency.upper()] = float(rate)
    return rates


def _last_publications(day: date) -> Select[tuple[str, float, str | None]]:
    """Per currency, the history's last publication on or before `day` (#1642): its code, its
    rate and its quote. What `rates_on` and `quotes_on` read."""
    last_day = (
        select(ExchangeRateHistory.currency, func.max(ExchangeRateHistory.day).label("day"))
        .where(ExchangeRateHistory.day <= day)
        .group_by(ExchangeRateHistory.currency)
        .subquery()
    )
    return select(ExchangeRateHistory.currency, ExchangeRateHistory.rate, ExchangeRateHistory.quote).join(
        last_day,
        (ExchangeRateHistory.currency == last_day.c.currency)
        & (ExchangeRateHistory.day == last_day.c.day),
    )


def _is_price(source: str | None) -> bool:
    """A row whose `rate` is a coin's price in euros, as its source publishes it (`_PRICE_SOURCES`)."""
    return source is not None and source.lower() in _PRICE_SOURCES


def _exact_quote(rate: float, quote: str | None) -> Decimal | None:
    """One ECB row's quote, units per euro, exactly (#1848): its `quote` text while that is still the
    figure `rate` was made from, and otherwise the figure `rate` was made from
    (`money.quote_from_rate`, the recovery #1847's migration ran).

    #1847's trigger empties a quote whose rate moved without it, but a database `create_all` made
    has no trigger, so the text is held to its rate here as well: `1.0 / float(quote) == rate` is
    how `rate` is written, to the bit, so the comparison is exact on purpose. None where `rate` is
    the inverse of no quote (the migration refuses such a rate), is zero or below, or is no finite
    number (#1867): an infinite rate is `1.0 / float(quote)` of a quote so small that its inverse
    overflows, which the old refresh stored and `_published_quote` refuses now.
    """
    if quote and math.isfinite(rate):
        try:
            published = decimal_from_text(quote)
            per_eur = to_float_for_unconverted(published)
        except ValueError:
            pass
        else:
            if per_eur > 0 and 1.0 / per_eur == rate:
                return published
    return quote_from_rate(rate)


#: The `exchange_rates` rows one transaction has read, in its session's `info` (#2696).
_RATE_ROWS_KEY = "balance.fx_rate_rows"
_RateRow = tuple[str, float, str | None, str | None, datetime | None]


async def _rate_rows(db: AsyncSession) -> list[_RateRow]:
    """Every `exchange_rates` row, `(currency, rate, quote, source, updated_at)`, read ONCE PER
    TRANSACTION (#2696): `load_quotes`, `load_coin_prices` and `stale_currencies` ask for every
    figure they fold, and the dashboard's first load asked the same table about 150 times.

    Kept in the session's `info` like `get_base_currency`, and dropped when a flush writes a rate
    (`_forget_rates_written`: the refresh, the coin prices) and when the transaction ends
    (`_forget_rate_rows`), so a session never reads a rate older than its own transaction, and a
    commit elsewhere is seen by its next one. The rows are tuples, which nobody can change in place."""
    rows: list[_RateRow] | None = db.info.get(_RATE_ROWS_KEY)
    if rows is None:
        result = await db.execute(
            select(
                ExchangeRate.currency,
                ExchangeRate.rate,
                ExchangeRate.quote,
                ExchangeRate.source,
                ExchangeRate.updated_at,
            )
        )
        rows = [tuple(row) for row in result.all()]
        db.info[_RATE_ROWS_KEY] = rows
    return rows


@event.listens_for(Session, "after_flush")
def _forget_rates_written(session: Session, _flush_context: Any) -> None:
    """A flush that adds, changes or deletes a rate drops the rows `_rate_rows` kept (#2696)."""
    if any(isinstance(obj, ExchangeRate) for obj in (*session.new, *session.dirty, *session.deleted)):
        session.info.pop(_RATE_ROWS_KEY, None)


@event.listens_for(Session, "after_commit")
@event.listens_for(Session, "after_soft_rollback")
def _forget_rate_rows(session: Session, *_args: Any) -> None:
    """The end of a transaction drops the rows `_rate_rows` kept (#2696): the next one reads them again."""
    session.info.pop(_RATE_ROWS_KEY, None)


async def load_quotes(db: AsyncSession) -> dict[str, Decimal]:
    """Every ECB quote held, exactly: currency → units per 1 EUR, and the euro 1 (#1848, ADR-0045).

    The exact side of `load_rates`, for the code #1849 moves off the float. A row without a usable
    `quote` (a database `create_all` made, a demo row, a stale quote) gives the quote its `rate`
    was made from (`_exact_quote`). A rate that is the inverse of no quote, or zero or below, gives
    none, and where it is converted the currency is withheld (`to_base`).

    A CoinGecko row is left out, told apart by its `source` (`_is_price`): its number is a coin's
    price in euros, not the inverse of a quote, and turning it around would make a figure nobody
    published. `load_coin_prices` reads it as the price it is.
    """
    quotes: dict[str, Decimal] = {ECB_PIVOT: Decimal(1)}
    for currency, rate, quote, source, _updated in await _rate_rows(db):
        if _is_price(source):
            continue
        exact = _exact_quote(rate, quote)
        if exact is not None:
            quotes[currency.upper()] = exact
    return quotes


async def quotes_on(db: AsyncSession, day: date) -> dict[str, Decimal]:
    """The quotes as they stood on `day`, exactly: `rates_on`'s rule on `load_quotes` (#1848).

    Per currency the last publication on or before `day`, and the current quote for a currency the
    history holds none of. The history holds ECB publications only (a refresh and the demo write
    it; CoinGecko never does)."""
    quotes = await load_quotes(db)
    rows = await db.execute(_last_publications(day))
    for currency, rate, quote in rows.all():
        exact = _exact_quote(rate, quote)
        if exact is not None:
            quotes[currency.upper()] = exact
    return quotes


async def load_coin_prices(db: AsyncSession) -> dict[str, Decimal]:
    """The coin prices held, exactly: coin → euros per 1 coin, as CoinGecko wrote them (#1848).

    `crypto_service` reads a price exactly and stores its float (`rate`, a Float column until
    #1852); the shortest decimal that reads back as that float (`decimal_from_json`) is the price's
    own digits. A price of zero or below, or one that is no finite number, is none."""
    return {
        currency.upper(): decimal_from_json(rate)
        for currency, rate, _quote, source, _updated in await _rate_rows(db)
        if _is_price(source) and 0 < rate < math.inf
    }


async def get_base_currency(db: AsyncSession) -> str:
    """The installation's base currency (ADR-0045), read from its `app_settings` row (#1847).

    Upper-cased, and the pivot, EUR, where there is no row: a database `create_all` made. Every
    installation that existed got the row, EUR, from #1847's migration, which reads it by the same
    rule. An installation chooses it at its first start and keeps it once its ledger has data
    (`services/base_currency.py`, #1851); the constant `BASE_CURRENCY` is the float paths' pivot.

    ONCE PER SESSION: the answer is kept in the session's `info`, because every float function a
    converted module keeps for its callers asks, and a walk over twelve months asked twelve times.
    A flush that writes the row drops it (`models.money_minor_triggers.read_back_money_twins`), so
    a session that sets a new base reads the new one."""
    cached = db.info.get(BASE_CURRENCY_CACHE_KEY)
    if isinstance(cached, str):
        return cached
    value = await db.scalar(select(AppSetting.value).where(AppSetting.key == _BASE_CURRENCY_KEY))
    base = (value or ECB_PIVOT).upper()
    db.info[BASE_CURRENCY_CACHE_KEY] = base
    return base


def _published_quote(text: str) -> Decimal | None:
    """An ECB figure, units per euro, read exactly from the feed's text (#1848). None for one that
    is no number above zero, or whose inverse the `rate` column cannot hold as a float: a figure
    past what a float holds, or so small that its float is zero or its inverse infinite."""
    try:
        quote = decimal_from_text(text)
        per_eur = to_float_for_unconverted(quote)
    except ValueError:
        return None
    return quote if per_eur > 0 and math.isfinite(1.0 / per_eur) else None


def _publications(root: ET.Element) -> dict[date, dict[str, Decimal]]:
    """Every dated publication in an ECB envelope: day → currency → units per 1 EUR, exactly as sent
    (#1848); a figure `_published_quote` refuses is passed over.

    The daily feed holds one `<Cube time=…>`, the ninety-day feed ninety; each day's `<Cube
    currency=… rate=…>` children sit inside it."""
    days: dict[date, dict[str, Decimal]] = {}
    for day_cube in root.iter(f"{{{_ECB_NS['ecb']}}}Cube"):
        stamp = day_cube.get("time")
        if not stamp:
            continue
        try:
            day = date.fromisoformat(stamp)
        except ValueError:
            continue
        for cube in day_cube:
            currency, rate_str = cube.get("currency"), cube.get("rate")
            if currency and rate_str:
                quote = _published_quote(rate_str)
                if quote is not None:
                    days.setdefault(day, {})[currency.upper()] = quote
    return days


async def _record_history(db: AsyncSession, days: dict[date, dict[str, Decimal]]) -> int:
    """Upsert each (currency, day): the ECB's quote as published and, beside it, euros per unit, the
    float the rate column has always held. Returns the rows written. Does not commit.

    `days` is `_publications`', whose figures are all above zero."""
    rows = [
        {
            "currency": currency,
            "day": day,
            "rate": 1.0 / to_float_for_unconverted(quote),
            "quote": f"{quote:f}",
            "source": "ecb",
        }
        for day, per_currency in days.items()
        for currency, quote in per_currency.items()
    ]
    if not rows:
        return 0
    stmt = sqlite_insert(ExchangeRateHistory).values(rows)
    await db.execute(
        stmt.on_conflict_do_update(
            index_elements=["currency", "day"],
            set_={"rate": stmt.excluded.rate, "quote": stmt.excluded.quote, "source": stmt.excluded.source},
        )
    )
    return len(rows)


async def _backfill_history(db: AsyncSession) -> None:
    """Read the ECB's ninety-day feed once, when the history holds fewer than
    `_HISTORY_BACKFILL_BELOW_DAYS` days. A failure here is logged and changes nothing: the daily
    rate is already stored, and the next refresh tries again."""
    held = (
        await db.execute(select(func.count(func.distinct(ExchangeRateHistory.day))))
    ).scalar_one()
    if held >= _HISTORY_BACKFILL_BELOW_DAYS:
        return
    try:
        async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
            resp = await client.get(_ECB_HIST_90D_URL)
            resp.raise_for_status()
        written = await _record_history(db, _publications(_safe_fromstring(resp.text)))
    except (httpx.HTTPError, ET.ParseError, DefusedXmlException) as exc:
        logger.warning("ECB rate history backfill failed (kept what is stored): %s", exc)
        return
    logger.info("ECB rate history backfilled: %d rate(s)", written)


def _warn_missing_rate(code: str, rates: dict[str, float]) -> None:
    """Emit ONE warning per process per currency code when its rate is missing.

    Every aggregation surface folds through `to_eur`, so this is their shared detectability hook.
    It used to say the fold "then silently values it 1:1" — that is what changed: the fold now
    yields NaN and the figure is withheld. The log line stays because it names the code once for
    the operator, before any response reaches a reader."""
    if code != ECB_PIVOT and code not in rates and code not in _warned_missing_rates:
        _warned_missing_rates.add(code)
        logger.warning(
            "FX rate missing for %s — figures containing it are withheld until the next ECB "
            "refresh; they are not estimated.",
            code,
        )


def to_eur(amount: float, currency: str | None, rates: dict[str, float]) -> float:
    """Convert `amount` in `currency` to EUR. A MISSING RATE YIELDS ``NaN``.

    IT USED TO FALL BACK TO 1.0, and the docstring called that "never loses data". It is the
    other way round: £ 2.680 folded into a total as € 2.680 does not lose the amount, it loses
    the TOTAL — which comes out too low and looks exactly as confident as a correct one. The
    persisted paths already refused this (the daily snapshot, the month close, a crypto wallet);
    the read paths disclosed it globally and shipped the number anyway, so for one missing rate
    the board said ESTIMATED about a server figure while a card said CANNOT CONVERT about a
    client one. A reader then picks, and a number always wins over a warning beside it.

    WHY ``NaN`` RATHER THAN AN EXCEPTION OR A SECOND RETURN TYPE. It composes on its own:
    ``sum()`` of anything containing ``NaN`` is ``NaN``, so a figure becomes unanswerable at the
    place its amounts are ADDED — which is the only place that knows whether this currency is in
    it. `money_agg`'s four helpers and their thirty callers therefore need no change at all, and
    a figure that never touches the currency keeps its value. That is the owner's ruling of
    14 August: only what the currency actually touches goes blank, because a figure that is
    calculable and withheld anyway is as untrue as one that is estimated and looks certain.

    It is also what the frontend has done since 13 August (`toEur` in `lib/utils.ts`), so the two
    sides now answer the same way instead of disagreeing on the same screen.

    ``NaN`` MUST NOT REACH A RESPONSE: it is not valid JSON. `finite_or_none` at the response
    boundary turns it into ``null``, and anything missed fails loudly in the endpoint tests
    rather than shipping a broken body — which is what makes this safe to land in stages.

    EUR IS 1 BY DEFINITION, not by lookup: the pivot needs no rate table, so a euro-only install
    never sees any of this. It is the pivot and not the installation's base (#1851): a float rate is
    euros per unit, and a figure in another base goes through `to_base`.

    THE EXACT COUNTERPART IS `to_base` (#1848): a `Money` into the installation's base on the ECB's
    own quote, rounded once, withheld as ``None``; `sum_to_base` for a total. This stays, float and
    unchanged, for the code #1849 has not converted.
    """
    code = (currency or ECB_PIVOT).upper()
    if code == ECB_PIVOT:
        return amount
    _warn_missing_rate(code, rates)
    rate = rates.get(code)
    return amount * rate if rate is not None and rate > 0 else math.nan


def convert(
    amount: float, currency: str | None, to_currency: str | None, rates: dict[str, float]
) -> float:
    """`amount` in `currency`, expressed in `to_currency`: through EUR, one rate each way (#1574).

    The same currency comes back untouched. Otherwise the amount goes to EUR with `to_eur` and out
    again at the other currency's rate. A MISSING RATE ON EITHER SIDE IS ``NaN``, as `to_eur` makes
    it, and the caller decides what an unanswerable amount means — the transfer pass moves nothing.

    The exact counterpart is `to_base` (#1848), whose cross rate is one figure rounded once; this
    stays, float and unchanged, for the code #1849 has not converted.
    """
    source = (currency or ECB_PIVOT).upper()
    target = (to_currency or ECB_PIVOT).upper()
    if source == target:
        return amount
    eur = to_eur(amount, source, rates)
    if target == ECB_PIVOT:
        return eur
    _warn_missing_rate(target, rates)
    rate = rates.get(target)
    return eur / rate if rate is not None and rate > 0 else math.nan


def to_base(
    amount: Money,
    base: str,
    quotes: Mapping[str, Decimal],
    coin_prices: Mapping[str, Decimal] | None = None,
    *,
    per: int = 1,
) -> Money | None:
    """`amount` in the base currency `base`: one conversion through the euro, exact, rounded ONCE
    (#1848; ADR-0045, decisions 4 and 5).

    `quotes` are the ECB's, units per euro (`load_quotes`, `quotes_on`); a coin converts at its
    price in euros (`coin_prices`, `load_coin_prices`), never at a quote made by turning the price
    around. The figure is the amount times the base's quote over the amount's quote — for a base
    that is not the euro, the cross rate over the euro — kept exact to the end and rounded once, a
    half away from zero, by the money core (`divide`). The euro's quote is 1 by definition, not by
    lookup. An amount already in the base comes back as it is: there is nothing to round.

    `per`, a whole number above zero, makes the figure `amount / per` (#1849): a share of a total
    in another currency, a month of a year's amount or the middle of two amounts, divided and
    converted in the one rounding, where dividing first and converting the result would round twice.

    A MISSING QUOTE GIVES ``None``: the figure is withheld, never a zero and never one to one, as
    `to_eur`'s NaN does on the float paths. So does a quote or a price of zero or below, and a base
    the ECB does not quote, a coin included. `base` is a code in capitals (`ValueError` if not).
    """
    minor_exponent(base)
    if amount.currency == base:
        # `divide` by 1 gives an amount on the grid back as it is; it refuses a `per` that is no
        # whole number above zero.
        return divide(amount, per)
    exact = amount * 1
    divisor = Decimal(1)
    if amount.currency != ECB_PIVOT:
        quote = quotes.get(amount.currency)
        price = (coin_prices or {}).get(amount.currency)
        if quote is not None and quote > 0:
            divisor = quote
        elif price is not None and price > 0:
            exact = exact * price
        else:
            return None
    if base != ECB_PIVOT:
        quote = quotes.get(base)
        if quote is None or quote <= 0:
            return None
        exact = exact * quote
    # At the largest precision a product of a quote and a whole `per` is never rounded.
    return divide(Unrounded(exact.amount, base), Context(prec=MAX_PREC).multiply(divisor, per))


def base_ratio(
    currency: str,
    base: str,
    quotes: Mapping[str, Decimal],
    coin_prices: Mapping[str, Decimal] | None = None,
) -> Fraction | None:
    """What one unit of `currency` is in `base`, exactly: the ratio `to_base` multiplies by before
    its one rounding (#1849), the base's quote over the currency's, or a coin's price in euros.

    For a DECISION made on an amount in the base — a threshold, a band, the middle of a set — that
    must not turn on where a rounding fell: the amount times this ratio is the exact figure
    `to_base` rounds. ``None`` exactly where `to_base` withholds.
    """
    minor_exponent(base)
    if currency == base:
        return Fraction(1)
    ratio = Fraction(1)
    if currency != ECB_PIVOT:
        quote = quotes.get(currency)
        price = (coin_prices or {}).get(currency)
        if quote is not None and quote > 0:
            ratio /= Fraction(quote)
        elif price is not None and price > 0:
            ratio = Fraction(price)
        else:
            return None
    if base != ECB_PIVOT:
        quote = quotes.get(base)
        if quote is None or quote <= 0:
            return None
        ratio *= Fraction(quote)
    return ratio


def sum_to_base(
    amounts: Iterable[Money],
    base: str,
    quotes: Mapping[str, Decimal],
    coin_prices: Mapping[str, Decimal] | None = None,
) -> Money | None:
    """The sum of `amounts` in the base currency: each currency's TOTAL converted and rounded once,
    then the rounded totals added (#1848; ADR-0045, decision 4: "per currency total and never per
    row").

    A sum within one currency is exact, so however many rows a currency has, `to_base` of its total
    is the one rounding it gets, and adding figures already in the base rounds nothing. ``None``
    when any currency in it cannot be converted: the whole figure is withheld, as a NaN withholds a
    float sum folded through `to_eur`. No amounts at all is zero in the base. `money_agg` folds its
    sums through here since #1849.
    """
    totals: dict[str, Money] = {}
    for amount in amounts:
        held = totals.get(amount.currency)
        totals[amount.currency] = amount if held is None else held + amount
    result = from_minor(0, base)
    for total in totals.values():
        converted = to_base(total, base, quotes, coin_prices)
        if converted is None:
            return None
        result += converted
    return result


def finite_or_none(value: float | None) -> float | None:
    """A figure on its way into a response: ``NaN``/``inf`` become ``None``.

    The one place the refusal above turns into the wire format. ``None`` is what the frontend
    already reads as "not measured" and prints as an em-dash — a figure that was never calculated
    may not read as € 0, which is rule 39 and predates all of this.
    """
    if value is None or not math.isfinite(value):
        return None
    return value


async def refresh_rates(db: AsyncSession) -> int:
    """Refresh all rates from the official ECB XML feed.

    Returns the number of updated currencies. On a network, parse or empty-feed error it raises
    `FxRefreshError` and writes nothing, so the existing rates are kept.

    It used to return 0 for all three, which is indistinguishable from a feed that had nothing
    new — and that is what the caller reported to the reader. The scheduled job in `main.py`
    already catches `Exception` around this call, so it keeps running and now logs which of the
    three it was.
    """
    try:
        async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as client:
            resp = await client.get(_ECB_URL)
            resp.raise_for_status()
            raw_xml = resp.text
    except httpx.HTTPError as exc:
        logger.warning("ECB FX rate refresh failed (network): %s", exc)
        raise FxRefreshError("The ECB rate feed could not be reached.") from exc

    try:
        root = _safe_fromstring(raw_xml)
    except (ET.ParseError, DefusedXmlException) as exc:
        logger.warning("ECB FX rate refresh failed (XML parse): %s", exc)
        raise FxRefreshError("The ECB rate feed could not be read.") from exc

    # ECB envelope: <gesmes:Envelope><Cube><Cube time="..."><Cube currency="USD" rate="1.08"/>...
    # Walk all <Cube> elements with a "currency" attribute; a figure that is no usable number
    # (`_published_quote`) is passed over, and a feed without one held no rates.
    fx: dict[str, Decimal] = {}
    for cube in root.iter("{http://www.ecb.int/vocabulary/2002-08-01/eurofxref}Cube"):
        currency = cube.get("currency")
        rate_str = cube.get("rate")
        if currency and rate_str:
            quote = _published_quote(rate_str)
            if quote is not None:
                fx[currency.upper()] = quote
    if not fx:
        logger.warning("ECB FX rate refresh returned no rates — XML may have changed structure.")
        raise FxRefreshError("The ECB rate feed held no rates.")

    # ECB gives rates as "1 EUR → X units of currency": the row keeps X as published (`quote`,
    # #1848) and, for the float paths, EUR per 1 unit = 1/X (`rate`). Both are written together,
    # so #1847's trigger, which empties a quote whose rate moved without it, leaves this one.
    updated = 0
    for currency, quote in fx.items():
        eur_per_unit = 1.0 / to_float_for_unconverted(quote)
        published = f"{quote:f}"
        existing = await db.get(ExchangeRate, currency)
        if existing is None:
            db.add(
                ExchangeRate(
                    currency=currency,
                    rate=eur_per_unit,
                    quote=published,
                    source="ecb",
                )
            )
        else:
            existing.rate = eur_per_unit
            existing.quote = published
            existing.source = "ecb"
        updated += 1

    # THE DAY'S PUBLICATION GOES INTO THE HISTORY TOO (#1642), so a booking converts at the rate of
    # its own day rather than at whatever rate stands when it is converted. Once, while the history
    # is thin, the ninety-day feed fills the weeks before the first refresh that recorded any.
    await _record_history(db, _publications(root))
    await _backfill_history(db)
    await db.commit()
    # A manual/scheduled refresh just changed the rates — drop the memo so the
    # next load_rates() reflects the new values immediately.
    _invalidate_rates_cache()
    return updated


# The ECB publishes its reference rates once every TARGET working day, around 16:00 CET, and the
# daily refresh fetches them at six the next morning. A stored rate is stale once this many
# publications that should have replaced it have gone by: two missed refreshes.
#
# COUNTED IN PUBLICATIONS, NOT IN HOURS (#1626). It was a fixed 48 hours, and `updated_at` moves
# only when the value does: Friday's rate arrives with Saturday's fetch and nothing can replace it
# before Tuesday's, 72 hours later. So every Monday, and on the day after every ECB holiday, each
# figure that folds a foreign currency declared a stale rate while nothing was wrong — which is how
# a warning teaches its reader to skip it.
FX_MAX_MISSED_PUBLICATIONS = 2


def _easter_sunday(year: int) -> date:
    """Gregorian Easter Sunday (Meeus/Jones/Butcher). Good Friday and Easter Monday are the two
    TARGET closing days that move."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    weekday_shift = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * weekday_shift) // 451
    month, day = divmod(h + weekday_shift - 7 * m + 114, 31)
    return date(year, month, day + 1)


def _ecb_publishes_on(day: date) -> bool:
    """A TARGET working day: Monday to Friday, except 1 January, Good Friday, Easter Monday, 1 May,
    25 and 26 December — the days the ECB publishes no reference rate."""
    if day.weekday() >= 5 or (day.month, day.day) in {(1, 1), (5, 1), (12, 25), (12, 26)}:
        return False
    easter = _easter_sunday(day.year)
    return day not in (easter - timedelta(days=2), easter + timedelta(days=1))


def _publications_missed(changed_on: date, today: date) -> int:
    """ECB publications newer than the one a rate that last changed on ``changed_on`` holds, whose
    morning fetch is due by ``today`` — counted up to the ceiling, which is all a caller asks.

    The fetch on ``changed_on`` brought the publication of the working day before it, so every
    working day from ``changed_on`` up to yesterday published something newer. Two shapes count one
    too many, and both warn early rather than late: a refresh pressed by hand after that afternoon's
    publication already holds the day's own rate, and a reading before six counts yesterday's
    publication whose fetch has not run yet.

    WHAT IT CANNOT SEE: ``updated_at`` moves only when the value does, so a publication that
    repeats the stored value to the last decimal counts as missed although it was fetched.
    """
    missed = 0
    day = changed_on
    while day < today and missed < FX_MAX_MISSED_PUBLICATIONS:
        if _ecb_publishes_on(day):
            missed += 1
        day += timedelta(days=1)
    return missed


async def stale_currencies(db: AsyncSession, *, coins: bool = False) -> set[str]:
    """Upper-cased HELD non-EUR currencies whose stored rate has missed
    ``FX_MAX_MISSED_PUBLICATIONS`` ECB publications.

    Disclosure only: the returned rate is unchanged; a figure that folded one of these currencies to
    EUR self-declares ``stale_fx_rate`` so it warns about itself instead of hiding the staleness.
    ``updated_at`` is stored naive-UTC (``func.now()``) and moves when the value does, so its local
    day (``local_date_of``) is the morning the rate last arrived.

    ONLY WHAT THIS INSTALL HOLDS (#1626), by the one definition that also arms the refresh
    (`fx_health.foreign_currencies_held`): a rate left behind by a deleted account or a removed
    wallet warns about nothing. The holdings are read only when some rate has aged. EUR is
    synthetic (never stored), so an all-EUR install returns an empty set. With ``coins``, the coins
    of an active wallet instead (`fx_health.coins_held`, #1984), which net worth alone folds.
    """
    from app.services.fx_health import coins_held, foreign_currencies_held

    today = today_local()
    aged = {
        currency.upper()
        for currency, _rate, _quote, _source, updated in await _rate_rows(db)
        if updated is not None
        and _publications_missed(local_date_of(updated), today) >= FX_MAX_MISSED_PUBLICATIONS
    }
    if not aged:
        return set()
    return aged & await (coins_held(db) if coins else foreign_currencies_held(db))
