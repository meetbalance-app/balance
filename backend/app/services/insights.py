"""Deterministic financial insights engine.

Discovery-style analyses the user could not eyeball from the dashboard: silent price creep
on recurring bills (indexation), per-category spending velocity, newly started or lapsed
recurring charges, possible double charges and statistically unusual expenses.

This is intentionally DISTINCT from :mod:`app.services.alerts` (threshold notifications:
budget overrun, low balance, goal risk, sync errors, a subscription spike, cancel-by
deadlines). Insights surface slow trends and anomalies, not threshold breaches; the two do
not overlap.

Every number is computed locally here; the copilot only narrates the English ``detail``
(privacy invariant). EXACT SINCE #1849 (ADR-0045): every amount is `Money` in the installation's
base. A recurring group's figures and the copilot's category reading are `Money` of the base, at
one conversion (`exact_figures.conversion`); a transaction is its twin converted once. Every
floor is the same money on every base (`assistant.base_threshold`), compared exactly; a ratio is
of whole minor units, a mean divided once and rounded once. An insight names its base and carries
an amount as the number `MoneyNumber` sends (`money_number`), its `metric` a number of `unit`.
"""
from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from datetime import date, timedelta
from decimal import Decimal
from fractions import Fraction
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import CAT_INTERNAL, CAT_UNCATEGORIZED
from app.core.currency_sign import sign_of
from app.core.money import Money, divide, from_minor, to_minor
from app.core.timezone import today_local
from app.models.category import Category
from app.models.transaction import Transaction
from app.schemas.dashboard import Insight, InsightKind
from app.schemas.money import money_number
from app.services import assistant as A
from app.services import exact_figures, fx, observed_months
from app.services.exact_figures import Conversion
from app.services.merchant_lookup import strip_payment_metadata
from app.services.recurring_expenses import (
    _CADENCE_MONTHS,
    RecurringExpenseGroup,
    _next_on_the_calendar,
    detect_recurring_expenses,
)


def _abs(value: Money) -> Money:
    return Money(abs(value.amount), value.currency)


_CADENCE_WORD = {"weekly": "week", "monthly": "month", "quarterly": "quarter", "yearly": "year"}
_SEVERITY_RANK = {"info": 0, "notice": 1, "warning": 2, "critical": 3}


async def _price_creep(
    *, today: date, recurring: list[RecurringExpenseGroup], conversion: Conversion
) -> list[Insight]:
    """A recurring bill whose current level is materially higher than a year ago (indexation /
    silent price increase) — the kind of slow creep that never trips a threshold alert.

    THE CARD'S YEAR-OVER-YEAR PAIR (#1453). `monthly_equivalent` is what the item costs a month now
    and `monthly_equivalent_year_ago` what it cost a month a year ago: the two figures the
    subscriptions card's trend line and the copilot's "why is X costing more per year" chip read.
    This pulled each group's payments a second time and took its own medians around the date a
    year back, so the insight and the card could name two different rises for one bill. An item
    younger than a year, or one whose amount could not be converted, has no year-ago figure, and an
    insight is a claim about a figure: with none there is no claim to make.
    """
    base = conversion.base
    floor, yearly_floor = A.base_threshold(5, conversion), A.base_threshold(12, conversion)
    out: list[Insight] = []
    for g in recurring:
        if not g.is_active or g.cadence not in ("monthly", "quarterly", "yearly", "unknown"):
            continue
        figures = g.figures
        if figures is None or figures.average.amount < floor.amount:
            continue
        if not (g.is_fixed_cost or g.is_subscription or g.mandate_ref):
            continue
        current, old = figures.monthly_equivalent, figures.monthly_equivalent_year_ago
        if old is None or to_minor(current) <= 0 or to_minor(old) <= 0:
            continue
        ratio = Fraction(to_minor(current - old), to_minor(old))
        # only increases; ignore garbage outliers
        if ratio < Fraction(4, 100) or ratio > 3:
            continue
        annual_impact = ((current - old) * 12).round()
        if annual_impact.amount < yearly_floor.amount:
            continue
        delta_pct = as_percent(ratio)
        word = f"{_CADENCE_WORD[g.cadence]}ly " if g.cadence in _CADENCE_WORD else ""
        sev = "warning" if ratio >= Fraction(10, 100) else "notice"
        out.append(Insight(
            base_currency=base,
            id=f"price_creep:{g.key_kind}:{g.key_value}",
            kind="price_creep", severity=sev,
            title=f"{g.label} is creeping up",
            detail=(f"{g.label} now costs {sign_of(base)}{current.amount:.2f} a month, up {delta_pct:.0f}% "
                    f"from {sign_of(base)}{old.amount:.2f} a month a year ago — about "
                    f"{sign_of(base)}{annual_impact.amount:.0f} more per year."),
            metric=round(delta_pct, 1), unit="pct",
            merchant=g.label, category_id=g.category_id, category_name=g.category_name,
            evidence={"old_amount": money_number(old), "new_amount": money_number(current),
                      "delta_pct": round(delta_pct, 1), "annual_impact": money_number(annual_impact),
                      "cadence": g.cadence},
            suggested_action=f"Check whether this {word}increase is justified or worth renegotiating.",
            score=delta_pct + money_number(annual_impact) / 10.0, as_of=today,
        ))
    return out


def _new_since(first_whole: date, cadence: str) -> date:
    """The first day a charge billed every ``cadence`` can have started on, on a ledger whose first
    whole month begins on ``first_whole`` (#1781).

    A CHARGE IS NEW ONLY AFTER A WHOLE TURN OF ITS OWN RHYTHM WITHOUT IT. A month without a
    quarterly or a yearly charge is a month it was not due, so it says nothing about whether the
    charge ran before the ledger began. The turn is the detector's own step
    (`recurring_expenses._next_on_the_calendar`): a month, a quarter or a year on. A weekly charge
    takes the month, the unit a ledger is seen in (`observed_months`).
    """
    return _next_on_the_calendar(
        first_whole, cadence if cadence in _CADENCE_MONTHS else "monthly", 0.0
    )


async def _new_recurring(
    *, today: date, recurring: list[RecurringExpenseGroup], first_whole: date | None,
    conversion: Conversion,
) -> list[Insight]:
    """A notable recurring charge that started in the last ~10 weeks (a converted free trial,
    a new subscription you may have forgotten)."""
    # Seen for the first time is not started (#1781): on a young ledger every charge was first seen
    # in the last 75 days. With no whole month there is no new charge (`_new_since`).
    if first_whole is None:
        return []
    base, floor = conversion.base, A.base_threshold(8, conversion)
    out: list[Insight] = []
    for g in recurring:
        if not g.is_active or g.first_date < today - timedelta(days=75):
            continue
        if g.first_date < _new_since(first_whole, g.cadence):
            continue
        # An insight is a claim about a figure (#1453): a charge whose amount could not be converted
        # has none, so it is not reported. `abs(None)` raised here and took every other insight down.
        if g.figures is None:
            continue
        monthly = _abs(g.figures.monthly_equivalent)
        if monthly.amount < floor.amount or g.occurrences < 2:
            continue
        annual = _abs(g.figures.annual_cost)
        out.append(Insight(
            base_currency=base,
            id=f"new_recurring:{g.key_kind}:{g.key_value}",
            kind="new_recurring", severity="notice",
            title=f"New recurring charge: {g.label}",
            detail=(f"A new recurring charge started on {g.first_date.isoformat()}: {g.label}, "
                    f"about {sign_of(base)}{monthly.amount:.2f}/month ({sign_of(base)}{annual.amount:.0f}/year)."),
            metric=money_number(monthly), unit="eur",
            merchant=g.label, category_id=g.category_id, category_name=g.category_name,
            evidence={"monthly": money_number(monthly), "annual": money_number(annual),
                      "since": g.first_date.isoformat(), "cadence": g.cadence},
            suggested_action="Confirm you meant to start this and it isn't a free trial that converted.",
            score=money_number(monthly) * 2.0, as_of=today,
        ))
    out.sort(key=lambda i: i.score, reverse=True)
    return out[:3]


async def _dormant_recurring(
    *, today: date, recurring: list[RecurringExpenseGroup], conversion: Conversion,
) -> list[Insight]:
    """A previously regular charge that has stopped — verify it was an intended cancellation and
    not a failed direct debit or an expired card."""
    base, floor = conversion.base, A.base_threshold(5, conversion)
    out: list[Insight] = []
    for g in recurring:
        if g.is_active or g.occurrences < 4 or g.confidence < 0.5:
            continue
        # No figure, no claim (#1453): the rule `_new_recurring` keeps.
        if g.figures is None:
            continue
        monthly = _abs(g.figures.monthly_equivalent)
        if monthly.amount < floor.amount:
            continue
        age = (today - g.last_date).days
        if age > 365:  # too old to be actionable
            continue
        out.append(Insight(
            base_currency=base,
            id=f"dormant_recurring:{g.key_kind}:{g.key_value}",
            kind="dormant_recurring", severity="info",
            title=f"{g.label} stopped recurring",
            detail=(f"{g.label} was a recurring {sign_of(base)}{monthly.amount:.2f}/month charge but hasn't appeared since "
                    f"{g.last_date.isoformat()} ({age} days). It may have lapsed or been canceled."),
            metric=money_number(monthly), unit="eur",
            merchant=g.label, category_id=g.category_id, category_name=g.category_name,
            evidence={"monthly": money_number(monthly), "last_seen": g.last_date.isoformat(), "days_ago": age},
            suggested_action="Verify the stop was intended and not a failed payment or expired card.",
            score=money_number(monthly) * 0.5, as_of=today,
        ))
    out.sort(key=lambda i: i.score, reverse=True)
    return out[:3]


async def _subscription_creep(
    *, today: date, recurring: list[RecurringExpenseGroup], first_whole: date | None,
    conversion: Conversion,
) -> list[Insight]:
    """The aggregate view: several small new recurring charges quietly adding up over 6 months."""
    # A CHARGE IS NEW ONLY AFTER A TURN THE LEDGER SAW WITHOUT IT (#1713, #1781). The window opens
    # a whole turn of the charge's cadence after the first month the ledger saw whole
    # (`first_whole`, from `observed_months.first_whole_month`; `_new_since`): a charge first seen
    # before that may have run before the ledger began, and a month without a quarterly charge is a
    # month it was not due. With no whole month there is no new charge.
    if first_whole is None:
        return []
    since = today - timedelta(days=180)
    started = [
        g for g in recurring
        if g.is_active and g.first_date >= max(since, _new_since(first_whole, g.cadence))
    ]
    # A TOTAL WITH AN UNKNOWN PART IS UNKNOWN (#1581). A charge started in the window whose cost
    # could not be converted was left out, and the others were reported as what the new charges
    # add up to. Whether it clears the floor of 2 is unknown too, so it may be one of them: there
    # is no total, and an insight is a claim about a figure (`_new_recurring`'s rule, #1453).
    base = conversion.base
    each, total, warn = (A.base_threshold(n, conversion).amount for n in (2, 15, 50))
    if any(g.figures is None for g in started):
        return []
    sizes = {id(g): _abs(g.figures.monthly_equivalent) for g in started if g.figures is not None}
    new = [g for g in started if sizes[id(g)].amount >= each]
    if len(new) < 2:
        return []
    total_money = sum((sizes[id(g)] for g in new[1:]), sizes[id(new[0])])
    if total_money.amount < total:
        return []
    annual = (total_money * 12).round()
    labels = ", ".join(
        g.label for g in sorted(new, key=lambda g: sizes[id(g)].amount, reverse=True)[:4]
    )
    sev = "warning" if total_money.amount >= warn else "notice"
    return [Insight(
        base_currency=base,
        id="subscription_creep", kind="subscription_creep", severity=sev,
        title="Your recurring costs are climbing",
        detail=(f"{len(new)} new recurring charges in the last 6 months add about "
                f"{sign_of(base)}{total_money.amount:.0f}/month ({sign_of(base)}{annual.amount:.0f}/year): {labels}."),
        metric=money_number(total_money), unit="eur",
        evidence={"count": len(new), "monthly_total": money_number(total_money), "annual_total": money_number(annual)},
        suggested_action="Review the new subscriptions and cancel any you no longer use.",
        score=money_number(total_money), as_of=today,
    )]


async def _category_trend(
    db: AsyncSession, *, today: date, conversion: Conversion, filters: list,
    first_whole: date | None,
) -> list[Insight]:
    """A spending category that is structurally accelerating — the recent 3 months each above the
    prior-3-month average (sustained, not a one-off spike). The 'spending velocity' signal."""
    month_start = today.replace(day=1)
    start = month_start
    for _ in range(6):
        start = (start - timedelta(days=1)).replace(day=1)
    # A MONTH THE LEDGER DID NOT SEE WHOLE IS NO MONTH OF 0 (#1713): the six months start at
    # `first_whole` (`observed_months.first_whole_month`), or there is no trend to read.
    if first_whole is None or start < first_whole:
        return []

    months: list[tuple[int, int]] = []
    yr, mo = start.year, start.month
    while (yr, mo) < (month_start.year, month_start.month):
        months.append((yr, mo))
        mo, yr = (1, yr + 1) if mo == 12 else (mo + 1, yr)

    base = conversion.base
    by_cat: dict[str, dict[tuple[int, int], Money]] = defaultdict(dict)
    # A single unconvertible row makes its category's whole 6-month series unanswerable, so that
    # category drops out rather than reporting a rise measured from not-a-number. The others stay.
    unconvertible_cats: set[str] = set()
    # PER PART, AS THE CARD COUNTS (#1707): a part filed under a category left out of the totals is
    # no spending to rise, and a part filed elsewhere under a left-out parent is.
    excluded = await A._cashflow_excluded_category_ids(db)
    for y, m in months:
        # THE CATEGORY CARD'S MONTH (#1453): split-aware per category through the copilot's one
        # category reading, where this grouped raw rows on `category_id` and charged a split to its
        # parent in full.
        first = date(y, m, 1)
        last = (date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)) - timedelta(days=1)
        spend = await A._category_spend_in_base(
            db,
            [Transaction.booking_date >= first, Transaction.booking_date <= last, *filters],
            conversion,
            excluded_category_ids=excluded,
        )
        for cid, spent in spend.items():
            if cid in (CAT_UNCATEGORIZED, CAT_INTERNAL):
                continue
            if spent is None:
                unconvertible_cats.add(cid)
                continue
            by_cat[cid][(y, m)] = spent

    names: dict[str, str] = dict((await db.execute(select(Category.id, Category.name))).all())
    low, rise = (to_minor(A.base_threshold(n, conversion)) for n in (60, 120))
    out: list[Insight] = []
    for cid, buckets in by_cat.items():
        if cid in unconvertible_cats:
            continue
        zero = Money(Decimal(0), base)
        series = [to_minor(buckets.get(mk, zero)) for mk in months]
        if len(series) < 6:
            continue
        # EXACT (#1849): the two three-month means are compared through their sums, in whole minor
        # units, so no mean is rounded before it is judged: a mean under 20 is a sum under 60, a
        # rise of 40 a rise of 120 in the sums, and 125 % a ratio of the sums.
        prior, recent = sum(series[:3]), sum(series[3:])
        if prior < low or recent * 100 < prior * 125 or (recent - prior) < rise:
            continue
        if 3 * min(series[3:]) < prior:
            continue
        ratio = Fraction(recent - prior, prior)
        pct = as_percent(ratio)
        prior3 = divide(from_minor(prior, base), 3)
        recent3 = divide(from_minor(recent, base), 3)
        name = names.get(cid, cid)
        sev = "warning" if ratio >= Fraction(60, 100) else "notice"
        out.append(Insight(
            base_currency=base,
            id=f"category_trend:{cid}", kind="category_trend", severity=sev,
            title=f"Spending on {name} is rising",
            detail=(f"You're spending more on {name}: about {sign_of(base)}{recent3.amount:.0f}/month lately vs "
                    f"{sign_of(base)}{prior3.amount:.0f}/month earlier (+{pct:.0f}%)."),
            metric=round(pct, 1), unit="pct",
            category_id=cid, category_name=name,
            evidence={"recent_monthly": money_number(recent3), "prior_monthly": money_number(prior3),
                      "delta_pct": round(pct, 1)},
            suggested_action=f"Check what's driving the increase in {name}.",
            score=money_number(divide(from_minor(recent - prior, base), 3)) * 0.5, as_of=today,
        ))
    out.sort(key=lambda i: i.score, reverse=True)
    return out[:2]


def _middle(ordered: list[int]) -> Fraction:
    """The middle of whole numbers in order (at least one), as `statistics.median` of their
    fractions gives it: the one in the middle, or half the sum of the two there."""
    half = len(ordered) // 2
    if len(ordered) % 2:
        return Fraction(ordered[half])
    return Fraction(ordered[half - 1] + ordered[half], 2)


async def _rows_in_base(db: AsyncSession) -> Callable[[int | None, str | None], Money | None]:
    """How a row's amount reads in the base (#1849): its minor-unit twin in its own currency,
    converted once and rounded once (`fx.to_base`); None where it cannot be — no twin, no ISO code,
    no quote — as `fx.to_eur`'s not-a-number was."""
    base = await fx.get_base_currency(db)
    quotes, coins = await fx.load_quotes(db), await fx.load_coin_prices(db)

    def read(minor: int | None, currency: str | None) -> Money | None:
        if minor is None or not currency:
            return None
        try:
            amount = from_minor(minor, currency.upper())
        except ValueError:
            return None
        if amount.currency == base:
            # What `fx.to_base` gives an amount already in the base, without its division by one:
            # a few thousand rows a first screen (#2696).
            return amount
        return fx.to_base(amount, base, quotes, coins)

    return read


async def _duplicate_charge(
    db: AsyncSession, *, today: date, filters: list, conversion: Conversion,
) -> list[Insight]:
    """The same merchant billing an identical amount twice within a week — a possible double
    charge worth disputing. Conservative: an exact-amount pair (not a regular series), ≥ 25.
    Exact (#1849): each amount is the row's in the base, and the pair is the same whole number of
    minor units."""
    in_base = await _rows_in_base(db)
    base, floor = conversion.base, A.base_threshold(25, conversion)
    rows = (await db.execute(
        select(Transaction.id, Transaction.booking_date, Transaction.counterparty_name,
               Transaction.currency, Transaction.amount_minor).where(
            Transaction.amount < 0,
            Transaction.booking_date >= today - timedelta(days=45),
            Transaction.counterparty_name.is_not(None),
            Transaction.counterparty_name != "",
            Transaction.is_subscription.is_(False),
            *filters,
        )
    )).all()
    groups: dict[tuple[str, int], list[tuple[date, str, Money, str]]] = defaultdict(list)
    for tid, d, name, cur, minor in rows:
        if d is None:
            continue
        amount = in_base(minor, cur)
        # A row no rate converts is left out: kept as not-a-number it never paired, which read as
        # "no duplicates found".
        if amount is None or abs(amount.amount) < floor.amount:
            continue
        clean = (strip_payment_metadata(name or "") or (name or "")).strip()
        key = (" ".join(clean.split()).casefold(), abs(to_minor(amount)))
        groups[key].append((d, tid, _abs(amount), clean or (name or "")))
    out: list[Insight] = []
    for items in groups.values():
        if len(items) != 2:  # a pair, not a recurring series
            continue
        items.sort()
        (d1, i1, charged, name), (d2, i2, _e2, _n2) = items
        days = (d2 - d1).days
        if days < 0 or days > 7:
            continue
        out.append(Insight(
            base_currency=base,
            id=f"duplicate_charge:{i1}:{i2}", kind="duplicate_charge", severity="warning",
            title=f"Possible double charge at {name}",
            detail=(f"{name} was charged {sign_of(base)}{charged.amount:.2f} twice within {days} day(s) "
                    f"({d1.isoformat()} and {d2.isoformat()}). This may be a duplicate."),
            metric=money_number(charged), unit="eur", merchant=name,
            evidence={"amount": money_number(charged), "first_date": d1.isoformat(),
                      "second_date": d2.isoformat(), "days_apart": days},
            suggested_action="Verify this isn't a duplicate payment you can dispute or reclaim.",
            score=money_number(charged), as_of=today,
        ))
    out.sort(key=lambda i: i.score, reverse=True)
    return out[:2]


async def duplicate_charge_signals(
    db: AsyncSession, *, reference: date | None = None
) -> list[Insight]:
    """Public entry to the duplicate-charge detector. Promoted to an *actionable* alert by
    `alerts._duplicate_charge_alerts` (dismiss / "it's fine"), so it is surfaced there rather
    than in the passive insights feed — told once, in the channel where you can act on it."""
    today = reference or today_local()
    filters = await A._cashflow_filters(db)
    return await _duplicate_charge(
        db, today=today, filters=filters, conversion=await exact_figures.conversion(db)
    )


async def _large_unusual(
    db: AsyncSession, *, today: date, filters: list, conversion: Conversion,
) -> list[Insight]:
    """A recent expense that is a strong statistical outlier against the user's typical
    transaction size (robust median + MAD), excluding known recurring/fixed costs. Exact (#1849):
    each amount is the row's in the base, and the median, the MAD and the threshold are exact
    fractions of minor units; the median shown is rounded once."""
    in_base = await _rows_in_base(db)
    base = conversion.base
    rows = (await db.execute(
        select(Transaction.id, Transaction.booking_date, Transaction.counterparty_name,
               Transaction.description, Transaction.currency, Transaction.amount_minor,
               Transaction.category_id).where(
            Transaction.amount < 0,
            Transaction.booking_date >= today - timedelta(days=120),
            # BOUNDED HERE RATHER THAN IN THE LOOP BELOW, because these rows do two jobs: the
            # median and MAD are built from ALL of them, and only then is the last 30 days picked
            # out to report. A bound applied only where the report is assembled would leave a
            # charge that has not been made inside the baseline it is being compared against.
            Transaction.booking_date <= today,
            Transaction.is_subscription.is_(False),
            Transaction.is_fixed_cost.is_(False),
            *filters,
        )
    )).all()
    # Unconvertible rows leave the baseline: one of them makes the median not-a-number, and then
    # `eur < threshold` is False for every transaction of the last 30 days — the filter that picks
    # the two unusual ones would have admitted all of them.
    sizes = {r[0]: abs(to_minor(a)) for r in rows if (a := in_base(r[5], r[4])) is not None}
    vals = sorted(sizes.values())
    if len(vals) < 12:
        return []
    # The median and the MAD of whole minor units, exactly as `statistics.median` of their
    # fractions gives them, without sorting fractions (#2696): the median is a whole number or a
    # half, so each distance is taken doubled, a whole number, and the middle of those halved.
    med = _middle(vals)
    twice = int(2 * med)
    mad = _middle(sorted(abs(2 * v - twice) for v in vals)) / 2 or (med / 2)
    threshold = max(med + 6 * mad, med * 4, Fraction(to_minor(A.base_threshold(150, conversion))))
    recent: list[tuple[int, date, str, str, str | None]] = []
    for tid, d, name, desc, _cur, _minor, cid in rows:
        if d is None or d < today - timedelta(days=30):
            continue
        size = sizes.get(tid)
        if size is None or size < threshold:
            continue
        raw = name or desc or "Unknown"
        label = (strip_payment_metadata(raw) or raw).strip()[:60] or "Unknown"
        recent.append((size, d, label, tid, cid))
    recent.sort(reverse=True, key=lambda x: x[0])
    median_shown = divide(from_minor(med.numerator, base), med.denominator)
    out: list[Insight] = []
    for size, d, label, tid, cid in recent[:2]:
        paid = from_minor(size, base)
        out.append(Insight(
            base_currency=base,
            id=f"large_unusual:{tid}", kind="large_unusual", severity="notice",
            title=f"Unusually large expense: {label}",
            detail=(f"{sign_of(base)}{paid.amount:.0f} at {label} on {d.isoformat()} is well above your typical "
                    f"transaction (median {sign_of(base)}{median_shown.amount:.0f})."),
            metric=money_number(paid), unit="eur", merchant=label, category_id=cid,
            evidence={"amount": money_number(paid), "median": money_number(median_shown), "date": d.isoformat()},
            suggested_action="Make sure this large charge is expected.",
            score=money_number(paid) / 10.0, as_of=today,
        ))
    return out


async def detect_insights(
    db: AsyncSession, *, reference: date | None = None, limit: int = 12,
) -> list[Insight]:
    """Run every analyzer, de-duplicate by id, and return the most important insights first
    (critical → warning → notice → info; ties broken by score)."""
    today = reference or today_local()
    conversion = await exact_figures.conversion(db)
    filters = await A._cashflow_filters(db)
    first_whole = await observed_months.first_whole_month(db, filters)
    recurring = await detect_recurring_expenses(db, reference=today)

    collected: list[Insight] = []
    collected += await _price_creep(today=today, recurring=recurring, conversion=conversion)
    collected += await _new_recurring(
        today=today, recurring=recurring, first_whole=first_whole, conversion=conversion
    )
    collected += await _dormant_recurring(today=today, recurring=recurring, conversion=conversion)
    collected += await _subscription_creep(
        today=today, recurring=recurring, first_whole=first_whole, conversion=conversion
    )
    collected += await _category_trend(
        db, today=today, conversion=conversion, filters=filters, first_whole=first_whole
    )
    # Duplicate charges are surfaced as actionable ALERTS (alerts._duplicate_charge_alerts),
    # not in this passive feed — see duplicate_charge_signals() above.
    collected += await _large_unusual(db, today=today, filters=filters, conversion=conversion)

    seen: dict[str, Insight] = {}
    for ins in collected:
        seen.setdefault(ins.id, ins)
    ranked = sorted(seen.values(), key=lambda i: (_SEVERITY_RANK[i.severity], i.score), reverse=True)
    return ranked[:limit]


#: Insight kinds whose ``detail`` names a counterparty, a single charge's amount or its date.
#:
#: These are withheld from the copilot whenever ``ASSISTANT_SHARE_TRANSACTIONS`` is off. The
#: switch promises the reader that "individual transactions are NOT sent", and
#: "A new recurring charge started on 2026-03-14: <merchant>, about EUR 13.99/month" IS an
#: individual transaction however it is phrased — the counterparty, the amount to the cent and
#: the date are exactly the three facts the switch names (#469).
#:
#: Anything NOT listed here is treated as safe, so a new kind must be classified deliberately —
#: ``test_every_insight_kind_is_classified`` fails on an unclassified one rather than letting it
#: through.
TRANSACTION_LEVEL_KINDS: frozenset[str] = frozenset({
    "price_creep",
    "new_recurring",
    "dormant_recurring",
    "subscription_creep",
    "duplicate_charge",
    "large_unusual",
})

#: The kinds that name a CATEGORY and computed totals and never a transaction, so they may leave
#: this machine with the transactions switch off: what the screen promises ("your category and
#: account names", "the computed totals"). ``category_trend`` gives two monthly averages; the
#: Insights page's four findings give a category against its own normal, or the share of income
#: kept. A kind in neither set fails ``test_every_insight_kind_is_classified``.
CATEGORY_LEVEL_KINDS: frozenset[str] = frozenset({
    "category_trend",
    "category_above_normal",
    "category_below_normal",
    "category_streak",
    "savings_rate",
})


def without_transaction_detail(insights: list[Insight]) -> list[Insight]:
    """The insights that may leave this machine while the transactions switch is off."""
    return [i for i in insights if i.kind not in TRANSACTION_LEVEL_KINDS]


def summarize_for_brief(insights: list[Insight], *, top: int = 2) -> str:
    """A compact one-liner of the top insights for the copilot's always-on grounding brief."""
    if not insights:
        return ""
    return "noteworthy — " + " | ".join(i.detail for i in insights[:top])


# Pure functions over monthly series (the designer's brief, §3 and §5), so every rule is one unit
# test away. A SERIES maps "YYYY-MM" to `Money` in the installation's base (#1849, ADR-0045) and
# carries EVERY month of the ledger's history window, a month without spending as zero and a month
# a missing rate withheld as None; a month ABSENT from it lies before the ledger began (for the
# running month, series counted up to the same day of the month, #1568, under the same rules).
# That is the line between "spent nothing", which counts toward a normal, and "was not measured",
# which must not — and only the caller, which knows where the ledger starts, can draw it.
#
# EXACT (#1849). A normal is a mean, so it is the one figure here that is divided: the sum of its
# months divided once and rounded once, a half away from zero (`money.divide`). A difference from
# it is in whole minor units of the base. A RATIO is taken against the exact mean (`mean_of`, a
# fraction of minor units), never against the rounded normal. A percentage stays a float
# (ADR-0045, decision 7). A withheld month makes its normal and its band None.

#: The normal looks back this many calendar months, and needs at least this many of them (§3).
NORMAL_WINDOW_MONTHS = 12
NORMAL_MIN_MONTHS = 3
#: 03 (§5): a month counts toward a streak above 106 % of its own normal, three months or more.
STREAK_FACTOR = Decimal("1.06")
STREAK_MIN_MONTHS = 3


def month_shift(month: str, delta: int) -> str:
    """The ``"YYYY-MM"`` ``delta`` calendar months after ``month`` (before it, when negative)."""
    index = int(month[:4]) * 12 + int(month[5:7]) - 1 + delta
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def _months_before(series: Mapping[str, Money | None], month: str) -> list[Money | None]:
    """The values of the up-to-twelve calendar months before ``month`` that the series covers."""
    back = (month_shift(month, -k) for k in range(1, NORMAL_WINDOW_MONTHS + 1))
    return [series[m] for m in back if m in series]


def normal_of(series: Mapping[str, Money | None], month: str) -> Money | None:
    """The reader's normal for ``month``: the mean of the up-to-twelve months before it that the
    ledger covers, divided once and rounded once. None below three of them — the page then says it
    cannot compare yet (§10) — and None where one of them was withheld (#1581)."""
    values = _months_before(series, month)
    measured = [value for value in values if value is not None]
    if len(values) < NORMAL_MIN_MONTHS or len(measured) < len(values):
        return None
    return divide(sum(measured[1:], measured[0]), len(measured))


def mean_of(series: Mapping[str, Money | None], month: str) -> Fraction | None:
    """The normal of :func:`normal_of` before it is rounded: an exact fraction of minor units of
    the base, for a ratio against it. None where the normal is None."""
    values = _months_before(series, month)
    measured = [to_minor(value) for value in values if value is not None]
    if len(values) < NORMAL_MIN_MONTHS or len(measured) < len(values):
        return None
    return Fraction(sum(measured), len(measured))


def as_percent(ratio: Fraction) -> float:
    """An exact ratio as the percentage a reader is shown, the one float it becomes: an integer
    division of the two whole numbers, which Python rounds to the nearest double."""
    percent = ratio * 100
    return percent.numerator / percent.denominator


def percent_of(value: Money, ref: Fraction | Money) -> float | None:
    """(value − ref) / ref as a percentage, exact until the one float it is; None against zero or
    below. ``ref`` is an amount or an exact mean of minor units (:func:`mean_of`)."""
    whole = Fraction(to_minor(ref)) if isinstance(ref, Money) else ref
    if not whole > 0:
        return None
    return as_percent((to_minor(value) - whole) / whole)


def band_of(series: Mapping[str, Money | None], month: str) -> tuple[Money, Money] | None:
    """The middle half of the same months, sorted: index ⌊n/4⌋ to index ⌈3n/4⌉ − 1, which is the
    4th to the 9th value of twelve — the brief's rule. None where the normal is None, and where one
    of those months was not measured (#1581): sorting leaves not-a-number wherever it lands, and
    the band read around it was two other months, stated with confidence."""
    values = _months_before(series, month)
    measured = sorted((value for value in values if value is not None), key=to_minor)
    if len(values) < NORMAL_MIN_MONTHS or len(measured) < len(values):
        return None
    return measured[math.floor(len(values) * 0.25)], measured[math.ceil(len(values) * 0.75) - 1]


def _finding(*, kind: InsightKind, **fields: Any) -> dict[str, Any]:
    """One finding as the page carries it. Every caller spells its kind out as a keyword, which is
    what `test_every_insight_kind_is_classified` reads to know the kind exists."""
    return {"kind": kind, **fields}


def _furthest_from_normal(
    categories: Mapping[str, Mapping[str, Money | None]], month: str, *, sign: int
) -> dict[str, Any] | None:
    """The category whose ``month`` lies furthest from its normal IN MONEY on the side ``sign``
    names, by at least a minor unit of the base: a category at its normal is no finding. A tie goes
    to the lower id, the tiebreak every ranking of categories here uses."""
    best: dict[str, Any] | None = None
    best_minor = 0
    for cid in sorted(categories):
        series = categories[cid]
        normal = normal_of(series, month)
        if normal is None:
            continue
        value = series[month] if month in series else Money(Decimal(0), normal.currency)
        # An unanswerable month is no finding either way.
        if value is None:
            continue
        difference = value - normal
        minor = sign * to_minor(difference)
        if minor <= 0:
            continue
        if best is None or minor > best_minor:
            best_minor = minor
            mean = mean_of(series, month)
            best = {
                "category_id": cid,
                "value": value,
                "normal": normal,
                "difference": difference,
                # A share of nothing is no share: against a zero normal there is no percentage.
                "pct": None if mean is None else percent_of(value, mean),
            }
    return best


def category_above_normal(
    categories: Mapping[str, Mapping[str, Money | None]], month: str
) -> dict[str, Any] | None:
    """01 (§5): the category furthest ABOVE its normal in money, or None when none is."""
    found = _furthest_from_normal(categories, month, sign=1)
    return None if found is None else _finding(kind="category_above_normal", **found)


def category_below_normal(
    categories: Mapping[str, Mapping[str, Money | None]], month: str
) -> dict[str, Any] | None:
    """02 (§5): the category furthest BELOW its normal in money, or None when none is."""
    found = _furthest_from_normal(categories, month, sign=-1)
    return None if found is None else _finding(kind="category_below_normal", **found)


def category_streak(
    categories: Mapping[str, Mapping[str, Money | None]], month: str, *, exclude: str | None = None
) -> dict[str, Any] | None:
    """03 (§5): a category above 106 % of its own normal — the rolling normal of EACH month — for
    three months or more in a row, the last of them ``month``. Never ``exclude``: the brief keeps
    01's category out, so the next streak is taken rather than none. The longest wins, then the
    larger mean excess over the normal, then the lower id.

    Carries the streak's length, the mean of its months (divided once, rounded once) and the normal
    at its first month. A month is above 106 % of its normal when its amount exceeds the exact
    product of its exact mean; the mean excess that breaks a tie is an exact fraction of minor
    units."""
    best: tuple[int, Fraction] | None = None
    found: dict[str, Any] | None = None
    for cid in sorted(categories):
        if cid == exclude:
            continue
        series = categories[cid]
        run: list[tuple[Money, Fraction]] = []  # (value, its exact normal), newest first
        cursor = month
        while cursor in series:
            value, mean = series[cursor], mean_of(series, cursor)
            if value is None or mean is None or not to_minor(value) > Fraction(STREAK_FACTOR) * mean:
                break
            run.append((value, mean))
            cursor = month_shift(cursor, -1)
        if len(run) < STREAK_MIN_MONTHS:
            continue
        key = (len(run), sum((to_minor(v) - n for v, n in run), Fraction(0)) / len(run))
        if best is None or key > best:
            best = key
            values = [v for v, _ in run]
            found = {
                "category_id": cid,
                "months": len(run),
                "mean": divide(sum(values[1:], values[0]), len(run)),
                "normal_before": normal_of(series, month_shift(cursor, 1)),
            }
    return None if found is None else _finding(kind="category_streak", **found)


def savings_rate(
    income: Mapping[str, Money | None], spent: Mapping[str, Money | None], month: str
) -> dict[str, Any] | None:
    """03's fallback when no category is on a streak (§5): the share of the month's income that
    was kept, (income − spent) / income as a percentage, beside the same share of the two normals.
    None without income, since a share of nothing says nothing, and None where either figure of
    the month was withheld. The shares are of whole minor units, a float as a percentage may be."""
    received = income.get(month)
    if received is None or not to_minor(received) > 0:
        return None
    out = spent[month] if month in spent else Money(Decimal(0), received.currency)
    if out is None:
        return None
    pct = as_percent(Fraction(to_minor(received - out), to_minor(received)))
    normal_income, normal_spent = mean_of(income, month), mean_of(spent, month)
    normal_pct: float | None = None
    if normal_income is not None and normal_spent is not None and normal_income > 0:
        normal_pct = as_percent((normal_income - normal_spent) / normal_income)
    return _finding(kind="savings_rate", category_id=None, pct=pct, normal_pct=normal_pct)


#: The words that name an extra on an incoming payment (§8): holiday pay and the year-end bonus, as
#: a Dutch or an English payslip writes them. Words only, never an amount or a calendar guess — a
#: month is "the one with your holiday pay" only when the payment says so.
_INCOME_EXTRA_WORDS: tuple[tuple[Literal["holiday_pay", "year_end"], tuple[str, ...]], ...] = (
    ("holiday_pay", ("vakantiegeld", "vakantietoeslag", "holiday pay")),
    (
        "year_end",
        (
            "eindejaarsuitkering",
            "dertiende maand",  # allow-dutch: the words on the payment, matched verbatim
            "13e maand",  # allow-dutch: the words on the payment, matched verbatim
            "year-end bonus",
            "13th month",
        ),
    ),
)


def income_extra(texts: Iterable[str | None]) -> Literal["holiday_pay", "year_end"] | None:
    """Which extra a month's incoming payments name in their description or counterparty, case
    ignored: holiday pay before the year-end bonus, None when neither is named."""
    folded = [text.casefold() for text in texts if text]
    for kind, words in _INCOME_EXTRA_WORDS:
        if any(word in text for text in folded for word in words):
            return kind
    return None
