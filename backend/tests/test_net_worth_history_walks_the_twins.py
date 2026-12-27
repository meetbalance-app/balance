"""Net worth on a past day walks the whole-minor-unit twins, not the float columns (#1849, ADR-0045).

`load_holdings` read an account's balance, its bookings, a stored snapshot's total and the daily
rows it judges a bank balance by as floats, and the exact side read each one back with
`from_float`; the bank's own balance after a booking was a float too, and two daily rows "stood
still" when they lay within `MONEY_EPSILON`. The walk now sums the twins #1847 keeps beside those
columns (`balance_minor`, `amount_minor`, `total_balance_minor`, the daily rows' `balance_minor`)
per currency, reads the bank's figure exactly, and compares whole minor units.

THE PROBE: a twin that says one cent more than its float, written on its own (the triggers keep the
two equal). The figure follows the twin. A booking whose twin is missing withholds the days walked
over it and only those, never counted as nothing. With EUR and with USD as the base.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import to_minor
from app.core.timezone import today_local
from app.models.account import Account
from app.models.account_balance_snapshot import AccountBalanceSnapshot
from app.models.exchange_rate import ExchangeRate
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.models.transaction import Transaction
from app.services.net_worth_history import load_history, net_worth_on, resolve
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

pytestmark = pytest.mark.asyncio


def _in_base(cents: int, base: BaseCurrency) -> int:
    """`cents` euro cents in whole minor units of the base: converted once, a half away from zero."""
    if base.code == "EUR":
        return cents
    scaled = cents * USD_QUOTE
    return int(scaled.to_integral_value(rounding="ROUND_HALF_UP"))


async def _ledger(db: AsyncSession) -> date:
    """A linked euro account of 1,000.00, booked -1.00 twenty days back and -100.00 ten days back:
    1,100.00 twelve days back, the day asked."""
    today = today_local()
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add(Account(
        id="acc_twin", iban="NL00TWIN0000001849", name="Current", balance=1000.0, currency="EUR",
        is_active=True, is_manual=False, is_own_account=True, manual_account_kind="checking",
        balance_source="provider", created_at=datetime(today.year, today.month, today.day) - timedelta(days=30),
    ))
    await db.flush()
    db.add_all([
        Transaction(id="tw_first", account_id="acc_twin", booking_date=today - timedelta(days=20),
                    amount=-1.0, currency="EUR", raw_payload={"status": "BOOK"}),
        Transaction(id="tw_big", account_id="acc_twin", booking_date=today - timedelta(days=10),
                    amount=-100.0, currency="EUR", raw_payload={"status": "BOOK"}),
    ])
    await db.commit()
    return today - timedelta(days=12)


async def _cents(db: AsyncSession, day: date) -> int | None:
    """The day's figure in whole minor units of the base, from the series and the one-day read,
    which must agree."""
    one = await net_worth_on(db, day)
    series = resolve(await load_history(db), day)
    assert one.figure == series.figure, day
    return None if one.figure is None else to_minor(one.figure)


async def test_a_booking_is_walked_by_its_twin(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    day = await _ledger(db_session)
    assert await _cents(db_session, day) == _in_base(110000, base_currency)
    await db_session.execute(text("UPDATE transactions SET amount_minor = -10001 WHERE id = 'tw_big'"))
    await db_session.commit()
    assert await _cents(db_session, day) == _in_base(110001, base_currency)


async def test_a_balance_is_its_twin(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    day = await _ledger(db_session)
    await db_session.execute(text("UPDATE accounts SET balance_minor = 100001"))
    await db_session.commit()
    assert await _cents(db_session, day) == _in_base(110001, base_currency)


async def test_a_booking_without_its_twin_withholds_only_the_days_it_is_walked_over(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """No figure is a better answer than one that may hold a booking nobody could read; a twin is
    missing only beside a float that is infinite or beyond the twin's bound, which the float walk
    withheld as well. Only a day walked over it is withheld, in the series and in the one-day read
    alike: the day between an older such booking and a newer readable one keeps its figure."""
    day = await _ledger(db_session)
    await db_session.execute(text("UPDATE transactions SET amount_minor = NULL WHERE id = 'tw_first'"))
    await db_session.commit()
    assert await _cents(db_session, day) == _in_base(110000, base_currency)
    await db_session.execute(text("UPDATE transactions SET amount_minor = NULL WHERE id = 'tw_big'"))
    await db_session.commit()
    assert await _cents(db_session, day) is None
    assert await _cents(db_session, today_local() - timedelta(days=5)) == _in_base(
        100000, base_currency
    )


async def test_a_stored_day_is_its_snapshots_twin(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """A stored snapshot is a total of the base, read as its twin and never converted."""
    await _ledger(db_session)
    stored = today_local() - timedelta(days=6)
    db_session.add(NetWorthSnapshot(snapshot_date=stored, total_balance=5000.0))
    await db_session.commit()
    assert await _cents(db_session, stored) == 500000
    await db_session.execute(text("UPDATE net_worth_snapshots SET total_balance_minor = 500001"))
    await db_session.commit()
    assert await _cents(db_session, stored) == 500001


async def test_a_stored_total_off_its_grid_is_its_rounded_twin(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """A float sum of conversions stored before #1849 can lie off the grid. Its twin is that sum
    rounded once, so the day and the gap days after it show a figure, where reading the float back
    as whole minor units refused and blanked them."""
    await _ledger(db_session)
    stored = today_local() - timedelta(days=6)
    db_session.add(NetWorthSnapshot(snapshot_date=stored, total_balance=5000.0042))
    await db_session.commit()
    for day in (stored, stored + timedelta(days=3)):
        assert await _cents(db_session, day) == 500000, day


async def test_a_bank_balance_that_is_no_whole_amount_of_its_currency_anchors_nothing(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The bank's balance after a booking is read as the decimal it sent. One with more decimals
    than its currency has is no balance of it, as one in another currency is not: the walk goes on
    from today's balance. It used to withhold every day walked from it."""
    day = await _ledger(db_session)
    await db_session.execute(text(
        "UPDATE transactions SET raw_payload = json('{\"status\": \"BOOK\", "
        "\"balance_after_transaction\": {\"amount\": \"999.995\", \"currency\": \"EUR\"}}') "
        "WHERE id = 'tw_big'"
    ))
    await db_session.commit()
    (holding,) = (await load_history(db_session)).holdings
    assert holding.anchors == ()
    assert await _cents(db_session, day) == _in_base(110000, base_currency)


async def test_the_banks_balance_after_a_booking_is_read_exactly(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """900.10 after the booking of ten days back: twelve days back is that figure less nothing
    booked between, plus the 100.00 the booking took off, in whole cents."""
    day = await _ledger(db_session)
    await db_session.execute(text(
        "UPDATE transactions SET raw_payload = json('{\"status\": \"BOOK\", "
        "\"balance_after_transaction\": {\"amount\": \"900.10\", \"currency\": \"EUR\"}}') "
        "WHERE id = 'tw_big'"
    ))
    await db_session.commit()
    (holding,) = (await load_history(db_session)).holdings
    assert holding.anchors == ((today_local() - timedelta(days=10), 90010),)
    assert await _cents(db_session, day) == _in_base(100010, base_currency)


async def test_a_bank_balance_stands_still_by_its_twins(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The bank reports 0.50 on every day while six days of bookings come in (#1635): not walked.
    A cent on the twin of each booking day's row, the floats untouched, is a balance that moved
    with its bookings: walked again. The float walk read the floats, which stood still."""
    db_session.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    span = [date(2026, 6, 19) + timedelta(days=n) for n in range(20)]
    booked = [date(2026, 6, 23) + timedelta(days=2 * n) for n in range(6)]
    db_session.add(Account(
        id="acc_still_twin", iban="NL00STIL0000001849", name="Still", balance=0.5, currency="EUR",
        is_active=True, is_manual=False, is_own_account=True, balance_source="provider",
    ))
    await db_session.flush()
    db_session.add(Transaction(id="st_first", account_id="acc_still_twin",
                               booking_date=date(2024, 4, 2), amount=100.0, currency="EUR"))
    db_session.add_all(
        Transaction(id=f"st_{day:%m%d}", account_id="acc_still_twin", booking_date=day,
                    amount=-10.0, currency="EUR")
        for day in booked
    )
    db_session.add_all(
        AccountBalanceSnapshot(account_id="acc_still_twin", snapshot_date=day, balance=0.5,
                               created_at=datetime(day.year, day.month, day.day, 12))
        for day in span
    )
    await db_session.commit()
    (holding,) = (await load_history(db_session)).holdings
    assert holding.walked is False
    assert await _cents(db_session, date(2025, 1, 1)) == _in_base(50, base_currency)

    await db_session.execute(
        text("UPDATE account_balance_snapshots SET balance_minor = 51 WHERE snapshot_date IN ("
             + ", ".join(f"'{day.isoformat()}'" for day in booked) + ")")
    )
    await db_session.commit()
    (holding,) = (await load_history(db_session)).holdings
    assert holding.walked is True
    assert await _cents(db_session, date(2025, 1, 1)) == _in_base(6050, base_currency)
