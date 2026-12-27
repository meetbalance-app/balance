"""Net worth on a past day, exact and in the installation's base, against an exact oracle (#1849).

A history the loaders read (`load_history`, `net_worth_on`) carries the exact side: the base
(`fx.get_base_currency`), the quotes now and every publication's quote. `resolve` then answers in
`Money`: each component's value that day exactly in its own currency, every currency's total
converted ONCE at the quotes as they stood that day (`quotes_as_of`, `fx.quotes_on`'s rule over the
history read once) and rounded once, a half away from zero; `value` is that figure as a float.

Before #1849 every component was converted on its own at the float rate of the day and the floats
were added, never rounded. This file holds the exact answer to an oracle in exact fractions (each
currency's total at that day's quotes, rounded once) with EUR and with USD as the base, and
`quotes_as_of` to `fx.quotes_on` on every day. The float walk it was also held to is gone (#1849):
the oracle is the recorded figure.

THE LEDGER: a euro account, a dollar account and a yen account (no decimals), each with bookings
before today, a dollar loan valued on two days (a debt subtracts, in a step of its own: the history
folds per step, as the live figure does, #1999),
and dollar and yen quotes published on two days, the first of them a quote the second replaces, plus
a publication that is the inverse of no quote, which leaves the current quote standing as
`fx.quotes_on` does.
"""
from __future__ import annotations

import dataclasses
from datetime import date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import to_minor
from app.core.timezone import today_local
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate, ExchangeRateHistory
from app.models.manual_asset import ManualAsset, ManualAssetValuation
from app.models.transaction import Transaction
from app.services import fx
from app.services.net_worth_history import (
    History,
    load_history,
    load_quote_history,
    net_worth_on,
    quotes_as_of,
    resolve,
)

#: The quotes now and as published (units per euro), as text.
_NOW = {"USD": "1.25", "JPY": "160"}


def _published(today: date) -> list[tuple[str, date, str | None, float]]:
    """(currency, day, quote, rate): two publications each, and one rate that is the inverse of no
    quote, which `fx.quotes_on` reads as none."""
    return [
        ("USD", today - timedelta(days=40), "1.1", 1.0 / 1.1),
        ("USD", today - timedelta(days=10), "1.25", 1.0 / 1.25),
        ("JPY", today - timedelta(days=40), "150", 1.0 / 150),
        ("JPY", today - timedelta(days=10), "160", 1.0 / 160),
        ("CHF", today - timedelta(days=40), None, 0.9),
    ]


#: Account -> (currency, balance now as text, its bookings as (days back, amount as text)).
_LEDGER = {
    "acc_1849_eur": ("EUR", "2500.00", [(50, "-100.10"), (20, "250.25"), (5, "-33.33")]),
    "acc_1849_usd": ("USD", "1000.01", [(45, "17.17"), (30, "200.00"), (12, "-0.01")]),
    "acc_1849_jpy": ("JPY", "147500", [(42, "1234"), (15, "-2500")]),
}
#: A dollar loan, valued as (days back, value as text).
_LOAN = [(44, "500.55"), (8, "480.15")]


async def _seed(db: AsyncSession) -> date:
    today = today_local()
    db.add_all(
        ExchangeRate(currency=code, rate=1.0 / float(quote), quote=quote, source="ecb")
        for code, quote in _NOW.items()
    )
    db.add(ExchangeRate(currency="CHF", rate=0.9, source="ecb"))
    db.add_all(
        ExchangeRateHistory(currency=code, day=day, rate=rate, quote=quote, source="ecb")
        for code, day, quote, rate in _published(today)
    )
    for account_id, (currency, balance, _bookings) in _LEDGER.items():
        db.add(Account(
            id=account_id, iban=f"NL00ANKR{account_id[-6:]:0>10}", name=account_id,
            balance=float(balance), currency=currency, is_active=True, is_manual=False,
            is_own_account=True, manual_account_kind="checking", balance_source="provider",
        ))
    db.add(ManualAsset(id="loan_1849", name="loan", kind="loan", current_value=480.15,
                       currency="USD", is_active=True))
    await db.flush()
    db.add_all(
        ManualAssetValuation(id=f"val_1849_{back}", asset_id="loan_1849",
                             as_of=today - timedelta(days=back), value=float(value),
                             created_at=datetime(2026, 1, 1))
        for back, value in _LOAN
    )
    for account_id, (currency, _balance, bookings) in _LEDGER.items():
        for n, (back, amount) in enumerate(bookings):
            db.add(Transaction(
                id=f"t_{account_id}_{n}", account_id=account_id,
                booking_date=today - timedelta(days=back), amount=float(amount),
                currency=currency, raw_payload={"status": "BOOK"},
            ))
    await db.commit()
    return today


def _quote_on(code: str, day: date, today: date) -> Fraction:
    """A currency's quote as it stood on `day`: the last publication on or before it that is a
    quote, else the quote now; the euro is 1."""
    if code == "EUR":
        return Fraction(1)
    held = Fraction(Decimal(_NOW[code]))
    for published, on, quote, _rate in _published(today):
        if published == code and on <= day and quote is not None:
            held = Fraction(Decimal(quote))
    return held


def _minor(value: Fraction, exponent: int) -> int:
    scaled = value * 10**exponent
    whole, rest = divmod(abs(scaled.numerator), scaled.denominator)
    whole += 2 * rest >= scaled.denominator
    return whole if scaled >= 0 else -whole


def _oracle(day: date, today: date, base: str) -> int | None:
    """The figure in whole minor units of `base`: each account's balance less its bookings after
    `day`, summed per currency, and the loan's last value on or before `day` subtracted in a step
    of its own; each currency's total in a step converted at the quotes of `day` and rounded once.
    None before anything is known (an account's first booking, the loan's first value)."""
    totals: dict[str, Fraction] = {}
    for currency, balance, bookings in _LEDGER.values():
        if day < today - timedelta(days=max(back for back, _amount in bookings)):
            continue
        after = [Fraction(Decimal(amount)) for back, amount in bookings
                 if today - timedelta(days=back) > day]
        totals[currency] = totals.get(currency, Fraction(0)) + Fraction(Decimal(balance)) - sum(
            after, Fraction(0)
        )
    steps = [totals] if totals else []
    valued = [value for back, value in _LOAN if today - timedelta(days=back) <= day]
    if valued:
        steps.append({"USD": -Fraction(Decimal(valued[-1]))})
    if not steps:
        return None
    return sum(
        _minor(total * _quote_on(base, day, today) / _quote_on(code, day, today),
               0 if base == "JPY" else 2)
        for step in steps
        for code, total in step.items()
    )


def _days(today: date) -> list[date]:
    return [today - timedelta(days=back) for back in (60, 50, 45, 41, 40, 30, 15, 11, 10, 6, 1)]


async def test_every_day_is_the_exact_one_rounded_once(
    db_session: AsyncSession, base_currency: str
) -> None:
    today = await _seed(db_session)
    history = await load_history(db_session)
    assert history.base == base_currency and history.quotes is not None

    answered = 0
    for day in _days(today):
        resolved = resolve(history, day)
        expected = _oracle(day, today, base_currency)
        if expected is None:
            assert resolved.figure is None, day
            continue
        assert resolved.figure is not None, day
        assert resolved.figure.currency == base_currency, day
        assert to_minor(resolved.figure) == expected, day
        one_day = await net_worth_on(db_session, day)
        assert one_day.figure == resolved.figure, day
        answered += 1
    assert answered == 10


async def test_quotes_as_of_is_quotes_on(db_session: AsyncSession) -> None:
    """One rule in two readers: `quotes_as_of` over the history read once, and `fx.quotes_on`, a
    query per day, on every day before, between and after the publications; the CHF publication,
    the inverse of no quote, leaves CHF without one as it does there."""
    today = await _seed(db_session)
    current, held = await fx.load_quotes(db_session), await load_quote_history(db_session)
    for day in [today - timedelta(days=back) for back in (90, 40, 39, 11, 10, 0)]:
        assert quotes_as_of(current, held, day) == await fx.quotes_on(db_session, day), day
    assert "CHF" not in quotes_as_of(current, held, today)


async def test_a_currency_without_a_quote_withholds_the_day(db_session: AsyncSession) -> None:
    today = await _seed(db_session)
    db_session.add(Account(
        id="acc_1849_gbp", iban="NL00ANKR0000001849", name="pounds", balance=10.0,
        currency="GBP", is_active=True, is_manual=False, is_own_account=True,
        manual_account_kind="checking", balance_source="provider",
    ))
    await db_session.flush()
    db_session.add(Transaction(
        id="t_1849_gbp", account_id="acc_1849_gbp", booking_date=today - timedelta(days=55),
        amount=1.0, currency="GBP", raw_payload={"status": "BOOK"},
    ))
    await db_session.commit()

    resolved = resolve(await load_history(db_session), today - timedelta(days=6))

    assert resolved.figure is None
    assert resolved.computed


@pytest.mark.parametrize("stored", ["4000.00", "4000.01"])
async def test_a_stored_day_is_the_snapshot_plus_the_late_entry_exactly(
    db_session: AsyncSession, stored: str
) -> None:
    """A stored snapshot is a total of the base, read as it is and never converted; the late
    entry, every account created after it, is added at its day's quotes, rounded once."""
    from app.models.net_worth_snapshot import NetWorthSnapshot

    today = await _seed(db_session)
    snapshot_day = today - timedelta(days=6)
    db_session.add(NetWorthSnapshot(snapshot_date=snapshot_day, total_balance=float(stored)))
    await db_session.commit()
    history = await load_history(db_session)

    def created(on: date) -> History:
        return dataclasses.replace(
            history, holdings=tuple(dataclasses.replace(h, created=on) for h in history.holdings)
        )

    # The accounts were created today, after the snapshot: in the snapshot when created before it.
    held, late = created(snapshot_day - timedelta(days=1)), created(snapshot_day + timedelta(days=1))

    alone = resolve(held, today - timedelta(days=3))
    with_late = resolve(late, today - timedelta(days=3))

    assert alone.figure is not None and with_late.figure is not None
    assert to_minor(alone.figure) == int(Decimal(stored).scaleb(2))
    assert not alone.late_entry and with_late.late_entry
    assert to_minor(with_late.figure) == int(Decimal(stored).scaleb(2)) + _oracle(
        snapshot_day, today, "EUR"
    )
