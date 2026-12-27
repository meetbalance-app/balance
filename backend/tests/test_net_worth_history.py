"""Net worth in the past counts what was known on that day (#1559, ADR-0038).

THE DEFECT. The owner entered a house of 200.000 with a valuation dated 2020, and the Vermogen card
set to 2020 showed 0. Net worth for a past day came only from the stored daily snapshots, the first
of which is from 2026; before it the reader handed back the earliest snapshot, and a component
entered later was missing from the snapshots that did exist.

THE RULE these tests pin: a component counts from the first day its value is known. A snapshot day
gets the late entry added, a day before the first snapshot is computed in full, and a gap stays a
gap. The properties run the pure half (`net_worth_history.resolve`) with no database; the endpoint
tests replay the owner's case through the routes the Assets tab and the dashboard use.

Exact (#1849): amounts are whole minor units and figures compare with `==`, with EUR and with USD
as the base. A euro figure on the dollar base is the euro total converted once
(`BaseCurrency.of`); a stored snapshot is in the base already and is never converted.
"""
from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, time, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.endpoints._dashboard_helpers import _net_worth_as_of_in_base
from app.core.money import to_minor
from app.core.timezone import now_utc, today_local
from app.models.account import Account
from app.models.account_balance_snapshot import AccountBalanceSnapshot
from app.models.exchange_rate import ExchangeRate
from app.models.investment import Investment
from app.models.manual_asset import ManualAsset, ManualAssetValuation
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.models.transaction import Transaction
from app.services import net_worth_history
from app.services.net_worth_entries import (
    LEG_ACCOUNT,
    LEG_ASSET,
    LEG_CRYPTO,
    LEG_INVESTMENT,
    LEG_LIABILITY,
)
from app.services.net_worth_history import (
    History,
    Holding,
    NetWorthDay,
    entry_day,
    resolve,
    series_days,
)
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency


def _value(day: NetWorthDay) -> float | None:
    """The day's exact figure as a number, None where it is withheld (#1849)."""
    return None if day.figure is None else float(day.figure.amount)

_BASE = date(2019, 1, 1)
DAY = st.integers(min_value=0, max_value=2500).map(lambda n: _BASE + timedelta(days=n))
CENTS = st.integers(min_value=-(10**10), max_value=10**10)
MOVES = st.lists(st.tuples(DAY, CENTS), max_size=25).map(lambda rows: sorted(rows, key=lambda r: r[0]))
BASES = st.sampled_from(["EUR", "USD"])
#: The quotes every pure history converts at: units per euro.
QUOTES = {"EUR": Decimal(1), "USD": USD_QUOTE}
on_both_bases = pytest.mark.parametrize("base", ["EUR", "USD"])


def _account(
    balance: int | None, moves=(), *, created: date = _BASE, currency: str = "EUR"
) -> Holding:
    """An account in `currency` whose bookings are in it too, unless a move names its own."""
    return Holding(
        leg=LEG_ACCOUNT, currency=currency, created=created, balance=balance,
        moves=tuple(move if len(move) == 3 else (*move, currency) for move in moves),
    )


def _history(snapshots=(), *holdings: Holding, base: str = "EUR", quotes=None) -> History:
    return History(
        snapshots=tuple(snapshots), holdings=tuple(holdings), base=base,
        quotes=QUOTES if quotes is None else quotes,
    )


def _cents(holding: Holding, day: date) -> int | None:
    """A holding's value on `day` in whole minor units of its own currency, None while unknown."""
    parts = holding.exact_on(day)
    if parts is None:
        return None
    assert all(part is not None and part.currency == holding.currency for part in parts)
    return sum(to_minor(part) for part in parts if part is not None)


def _figure(history: History, day: date) -> int | None:
    figure = resolve(history, day).figure
    return None if figure is None else to_minor(figure)


def _euros(base: str, cents: int) -> int:
    """Euro cents as whole minor units of `base`: converted once, a half away from zero."""
    if base == "EUR":
        return cents
    return int((cents * USD_QUOTE).to_integral_value(rounding="ROUND_HALF_UP"))


async def _quote_the_dollar(db: AsyncSession) -> None:
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    await db.commit()


# The walk.


@given(balance=CENTS, moves=MOVES, a=DAY, b=DAY, base=BASES)
@settings(deadline=None)
def test_the_walk_moves_by_exactly_the_bookings_between_two_days(balance, moves, a, b, base) -> None:
    """Between two known days an account moves by the bookings in between, and by nothing else."""
    first, last = min(a, b), max(a, b)
    holding = _account(balance, moves, currency=base)
    if not moves or first < moves[0][0]:
        return
    between = sum(amount for day, amount in moves if first < day <= last)
    assert _cents(holding, last) - _cents(holding, first) == between


@given(balance=CENTS, moves=MOVES, day=DAY, base=BASES)
@settings(deadline=None)
def test_from_the_last_booking_on_an_account_is_its_balance(balance, moves, day, base) -> None:
    """Nothing moved it since, so the walk subtracts nothing: the balance itself."""
    if not moves or day < moves[-1][0]:
        return
    assert _cents(_account(balance, moves, currency=base), day) == balance


@given(balance=CENTS, moves=MOVES, day=DAY)
@settings(deadline=None)
def test_before_its_first_booking_an_account_is_not_known(balance, moves, day) -> None:
    if moves and day < moves[0][0]:
        assert _account(balance, moves).exact_on(day) is None


@given(balance=CENTS, stated=st.dictionaries(DAY, CENTS, max_size=4), moves=MOVES, day=DAY)
@settings(deadline=None)
def test_a_day_is_walked_back_from_the_first_bank_balance_on_or_after_it(
    balance, stated, moves, day
) -> None:
    """Up to the newest balance the bank sent with a booking, today's balance plays no part: a day
    is the first of the bank's figures on or after it, less the bookings between the two. Only a
    day after the newest is walked back from today's balance (#1635)."""
    if not moves or day < moves[0][0]:
        return
    anchors = tuple(sorted(stated.items()))
    holding = replace(_account(balance, moves), anchors=anchors)
    ahead = [(anchor, figure) for anchor, figure in anchors if anchor >= day]
    if ahead:
        anchor, figure = ahead[0]
        expected = figure - sum(amount for booked, amount in moves if day < booked <= anchor)
    else:
        expected = balance - sum(amount for booked, amount in moves if booked > day)
    assert _cents(holding, day) == expected


def test_an_account_that_is_not_walked_is_its_balance_on_every_day_it_is_known() -> None:
    """Its bank's balance does not follow its bookings, so none is taken off (#1635): 0.50 from its
    first booking on, never the 200.50 walking them back gives before July 2026."""
    account = replace(
        _account(50, ((date(2024, 4, 2), -30000), (date(2026, 7, 1), -20000))), walked=False
    )
    assert account.exact_on(date(2024, 4, 1)) is None
    for day in (date(2024, 4, 2), date(2025, 12, 31), date(2026, 7, 1)):
        assert _cents(account, day) == 50, day


def test_a_booking_whose_twin_is_missing_withholds_the_days_walked_over_it() -> None:
    """A move the loader could not read (None) is no zero: a day before it has no figure, a day
    after it is not walked over it. Nor is one between an older such move and a newer readable
    one, nor one walked back from a bank balance the move came after (#1635)."""
    account = _account(100000, ((date(2024, 1, 1), 5000), (date(2025, 1, 1), None)))
    assert resolve(_history([], account), date(2024, 6, 1)).figure is None
    assert _figure(_history([], account), date(2025, 6, 1)) == 100000
    older = _account(100000, ((date(2024, 1, 1), None), (date(2025, 1, 1), -10000)))
    assert _figure(_history([], older), date(2024, 6, 1)) == 110000
    anchored = replace(
        _account(100000, ((date(2024, 1, 1), 5000), (date(2024, 6, 1), -2000), (date(2025, 1, 1), None))),
        anchors=((date(2024, 6, 1), 70000),),
    )
    assert _figure(_history([], anchored), date(2024, 3, 1)) == 72000
    assert _figure(_history([], anchored), date(2024, 9, 1)) is None


# The three cases.


@given(stored=CENTS, balance=CENTS, moves=MOVES, offset=st.integers(min_value=0, max_value=400), base=BASES)
@settings(deadline=None)
def test_a_snapshot_day_without_a_late_entry_is_the_snapshot(
    stored, balance, moves, offset, base
) -> None:
    """A component created on or before the snapshot day was measured by it: nothing is added."""
    snapshot_day = _BASE + timedelta(days=1500)
    holding = _account(balance, moves, created=snapshot_day - timedelta(days=offset), currency=base)
    history = _history([(snapshot_day, stored)], holding, base=base)
    day = resolve(history, snapshot_day)
    assert _figure(history, snapshot_day) == stored
    assert (day.as_of, day.computed) == (snapshot_day, False)


@given(stored=CENTS, value=CENTS, known=st.integers(min_value=0, max_value=1500), base=BASES)
@settings(deadline=None)
def test_a_late_entry_adds_its_value_on_the_snapshot_day(stored, value, known, base) -> None:
    """The owner's house: created after the snapshot, valued before it, so the snapshot carries it."""
    snapshot_day = _BASE + timedelta(days=1500)
    house = Holding(
        leg=LEG_ASSET,
        currency=base,
        created=snapshot_day + timedelta(days=30),
        observed=((snapshot_day - timedelta(days=known), value),),
    )
    history = _history([(snapshot_day, stored)], house, base=base)
    assert _figure(history, snapshot_day) == stored + value
    assert resolve(history, snapshot_day).unknown_legs == ()


@on_both_bases
def test_a_debt_entered_late_subtracts_and_a_part_not_yet_valued_is_left_out(base: str) -> None:
    """A stored day names no unknown leg: the snapshot measured what there was, and a wallet added
    since was not there yet. The euro mortgage is converted once into the base."""
    snapshot_day = date(2026, 5, 31)
    mortgage = Holding(
        leg=LEG_LIABILITY,
        currency="EUR",
        created=date(2026, 9, 1),
        observed=((date(2020, 6, 1), 15_000_000),),
    )
    wallet = Holding(leg=LEG_CRYPTO, currency=None, created=date(2026, 9, 1))
    history = _history([(snapshot_day, 500_000)], mortgage, wallet, base=base)
    assert _figure(history, snapshot_day) == 500_000 - _euros(base, 15_000_000)
    assert resolve(history, snapshot_day).unknown_legs == ()


def test_a_snapshot_day_says_whether_a_later_entry_completed_it() -> None:
    """The card's panel says so when a stored figure was completed with what was entered later
    (#1559, the designer's answer of 26 September 2026), so the answer carries it: only a part
    created after the day whose value on it was known makes it so, and a calculated day is never
    one."""
    snapshot_day = date(2026, 5, 31)
    wallet = Holding(leg=LEG_CRYPTO, currency=None, created=date(2026, 9, 1))
    house = Holding(
        leg=LEG_ASSET,
        currency="EUR",
        created=date(2026, 9, 1),
        observed=((date(2020, 6, 1), 20_000_000),),
    )
    assert resolve(_history([(snapshot_day, 500_000)], wallet), snapshot_day).late_entry is False
    assert resolve(_history([(snapshot_day, 500_000)], wallet, house), snapshot_day).late_entry
    assert not resolve(_history([(snapshot_day, 500_000)], house), date(2020, 12, 31)).late_entry


def test_a_gap_between_snapshots_stays_a_gap() -> None:
    """The last snapshot before the day answers, dated with its own day."""
    history = _history([(date(2026, 6, 1), 100_000), (date(2026, 6, 30), 130_000)])
    day = resolve(history, date(2026, 6, 15))
    assert (_figure(history, date(2026, 6, 15)), day.as_of, day.computed) == (
        100_000, date(2026, 6, 1), False
    )


def test_a_stored_day_whose_twin_is_missing_has_no_figure() -> None:
    history = _history([(date(2026, 6, 1), None)])
    assert resolve(history, date(2026, 6, 1)).figure is None


@on_both_bases
def test_before_the_first_snapshot_a_part_counts_from_its_first_known_day(base: str) -> None:
    account = _account(100_000, ((date(2019, 3, 1), 50_000), (date(2021, 1, 15), 50_000)))
    house = Holding(
        leg=LEG_ASSET,
        currency="EUR",
        created=date(2026, 9, 1),
        observed=((date(2020, 6, 1), 20_000_000), (date(2026, 9, 1), 20_000_000)),
    )
    history = _history([(date(2026, 5, 31), 500_000)], account, house, base=base)

    may = resolve(history, date(2020, 5, 31))
    assert _figure(history, date(2020, 5, 31)) == _euros(base, 50_000)
    assert (may.computed, may.unknown_legs) == (True, (LEG_ASSET,))
    december = resolve(history, date(2020, 12, 31))
    assert _figure(history, date(2020, 12, 31)) == _euros(base, 20_050_000)
    assert (december.as_of, december.unknown_legs) == (date(2020, 12, 31), ())


def test_a_day_on_which_nothing_is_known_has_no_figure_not_zero() -> None:
    account = _account(100_000, ((date(2024, 1, 1), 100_000),))
    day = resolve(_history([], account), date(2023, 12, 31))
    assert day.figure is None
    assert (day.computed, day.unknown_legs) == (True, (LEG_ACCOUNT,))


@on_both_bases
def test_a_booking_in_another_currency_ends_the_walk(base: str) -> None:
    """Never taken off the balance raw, and not at today's quote either: what it moved in the
    account's own currency was the bank's rate of its day, which is not on file (#1559). The
    account is known from that booking on, with or without a quote for its currency."""
    account = _account(
        10_000,
        ((date(2024, 1, 1), 5_000), (date(2025, 1, 1), 1_000, "GBP"), (date(2025, 6, 1), 500)),
    )
    assert account.known_from == date(2025, 1, 1)
    assert _figure(_history([], account, base=base), date(2025, 3, 1)) == _euros(base, 9_500)
    for quotes in (QUOTES, {**QUOTES, "GBP": Decimal("0.85")}):
        before = resolve(_history([], account, base=base, quotes=quotes), date(2024, 6, 1))
        assert (before.figure, before.unknown_legs) == (None, (LEG_ACCOUNT,)), quotes


def test_money_the_transfer_pass_moved_into_a_pot_counts_once_before_the_move() -> None:
    """The one-sided pass moved 500 from the bank into a hand-kept pot on 1 March: the bank's walk
    adds the row back before it, so the pot's walk takes it off. 4,000 on every day, not 4,500."""
    move = date(2025, 3, 1)
    bank = Holding(
        leg=LEG_ACCOUNT,
        currency="EUR",
        created=date(2024, 1, 1),
        balance=250_000,
        moves=((date(2024, 1, 2), 300_000, "EUR"), (move, -50_000, "EUR")),
    )
    pot = Holding(
        leg=LEG_ACCOUNT,
        currency="EUR",
        created=date(2024, 1, 1),
        balance=150_000,
        stated_from=date(2024, 6, 1),
        moved_in=((move, 50_000, "EUR"),),
    )
    history = _history([], bank, pot)
    for day in (date(2024, 12, 31), move - timedelta(days=1), move, date(2025, 6, 1)):
        assert _figure(history, day) == 400_000, day
    # What it moved in does not change the day the pot is known from: its stated day.
    assert pot.known_from == date(2024, 6, 1)
    assert resolve(history, date(2024, 5, 31)).unknown_legs == (LEG_ACCOUNT,)


def test_a_part_enters_on_the_first_point_that_counts_it() -> None:
    """Before the snapshots a part counts from its first known day; inside them from the first
    snapshot that holds it, measured or as a late entry. A wallet is never calculated, and an
    inactive part counts on no calculated day."""
    snapshots = (date(2026, 5, 31), date(2026, 6, 30))
    house = Holding(
        leg=LEG_ASSET, currency="EUR", created=date(2026, 9, 1),
        observed=((date(2020, 6, 1), 20_000_000),),
    )
    assert entry_day(snapshots, house) == date(2020, 6, 1)
    later_house = Holding(
        leg=LEG_ASSET, currency="EUR", created=date(2026, 9, 1),
        observed=((date(2026, 6, 10), 20_000_000),),
    )
    assert entry_day(snapshots, later_house) == date(2026, 6, 30)
    wallet = Holding(leg=LEG_CRYPTO, currency=None, created=date(2024, 3, 1))
    assert entry_day(snapshots, wallet) == date(2026, 5, 31)
    booked = ((date(2023, 1, 5), 1_000),)
    closed = replace(_account(0, booked, created=date(2025, 1, 1)), active=False)
    assert entry_day(snapshots, closed) == date(2026, 5, 31)
    assert entry_day(snapshots, _account(0, booked, created=date(2025, 1, 1))) == date(2023, 1, 5)
    assert entry_day((), wallet) == date(2024, 3, 1), "no snapshot holds it yet: the live figure"


def test_the_series_draws_month_ends_and_edges_before_the_first_snapshot_and_never_today() -> None:
    account = _account(100_000, ((date(2019, 3, 1), 50_000),))
    history = _history([(date(2026, 5, 31), 500_000)], account)
    today = date(2026, 9, 25)
    days = series_days(history, from_date=date(2020, 1, 1), to_date=date(2020, 12, 31), today=today)
    assert (days[0], days[-1], len(days)) == (date(2020, 1, 1), date(2020, 12, 31), 13)
    whole = series_days(history, from_date=None, to_date=None, today=today)
    assert whole[0] == date(2019, 3, 1)
    assert whole[-1] == date(2026, 5, 31), "no computed day inside or after the stored series"
    assert today not in whole


# Through the routes: the owner's case.


async def _owners_case(db_session: AsyncSession, client: AsyncClient) -> None:
    """An account that existed when the 2026 snapshot was taken, and a house entered afterwards
    the way the Assets tab enters one: created today, then valued at 200.000 on 1 June 2020."""
    db_session.add(
        Account(
            id="acc_1559",
            iban="NL00HIST0000001559",
            name="Current",
            balance=1_000.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
            is_own_account=True,
            created_at=datetime(2026, 1, 1, 12),
        )
    )
    db_session.add_all(
        [
            Transaction(id="t1559_a", account_id="acc_1559", booking_date=date(2019, 3, 1),
                        amount=500.0, currency="EUR"),
            Transaction(id="t1559_b", account_id="acc_1559", booking_date=date(2021, 1, 15),
                        amount=500.0, currency="EUR"),
            NetWorthSnapshot(snapshot_date=date(2026, 5, 31), total_balance=5_000.0),
        ]
    )
    await db_session.commit()
    await _quote_the_dollar(db_session)
    created = await client.post(
        "/api/v1/assets",
        json={"name": "House", "kind": "property", "current_value": 200_000.0, "currency": "EUR"},
    )
    assert created.status_code == 201, created.text
    valued = await client.post(
        f"/api/v1/assets/{created.json()['id']}/valuations",
        json={"as_of": "2020-06-01", "value": 200_000.0},
    )
    assert valued.status_code == 201, valued.text


@pytest.mark.asyncio
async def test_the_history_chart_carries_the_house_from_its_2020_valuation(
    db_session: AsyncSession, client: AsyncClient, base_currency: BaseCurrency
) -> None:
    await _owners_case(db_session, client)

    year = await client.get(
        "/api/v1/dashboard/net-worth-history",
        params={"from_date": "2020-01-01", "to_date": "2020-12-31"},
    )
    assert year.status_code == 200
    points = {point["date"]: point for point in year.json()}
    assert points, "2020 has points"
    assert points["2020-12-31"]["balance"] == base_currency.of(200_500.0)
    assert points["2020-12-31"]["computed"] is True
    assert points["2020-12-31"]["base_currency"] == base_currency.code
    assert points["2020-05-31"]["balance"] == base_currency.of(500.0), "no house"

    # The snapshot from before the house was entered carries it: the late entry.
    stored = await client.get(
        "/api/v1/dashboard/net-worth-history",
        params={"from_date": "2026-05-31", "to_date": "2026-05-31"},
    )
    (point,) = stored.json()
    assert point["balance"] == 5_000.0 + base_currency.of(200_000.0)
    assert point["computed"] is False


@pytest.mark.asyncio
async def test_the_card_for_2020_is_calculated_and_holds_the_house(
    db_session: AsyncSession, client: AsyncClient, base_currency: BaseCurrency
) -> None:
    await _owners_case(db_session, client)

    response = await client.get(
        "/api/v1/dashboard/summary", params={"from_date": "2020-01-01", "to_date": "2020-12-31"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["net_worth"] == base_currency.of(200_500.0)
    assert body["net_worth_as_of"] == "2020-12-31"
    assert body["net_worth_computed"] is True
    assert body["net_worth_unknown_legs"] == []
    # The house arrived inside 2020, so the change is an entry and not growth.
    assert body["entry_in_period"] is True

    before = (
        await client.get(
            "/api/v1/dashboard/summary", params={"from_date": "2019-01-01", "to_date": "2019-12-31"}
        )
    ).json()
    assert before["net_worth"] == base_currency.of(500.0)
    assert before["net_worth_unknown_legs"] == [LEG_ASSET]


@pytest.mark.asyncio
async def test_the_card_says_when_a_stored_day_holds_a_later_entry(
    db_session: AsyncSession, client: AsyncClient, base_currency: BaseCurrency
) -> None:
    """The house entered today is in the snapshot of 31 May 2026, so the card for May says so; the
    calculated 2020 is not a stored day and does not (the designer's answer of 26 September)."""
    await _owners_case(db_session, client)

    may = (
        await client.get(
            "/api/v1/dashboard/summary", params={"from_date": "2026-05-01", "to_date": "2026-05-31"}
        )
    ).json()
    assert may["net_worth"] == 5_000.0 + base_currency.of(200_000.0)
    assert (may["net_worth_computed"], may["net_worth_late_entry"]) == (False, True)

    year = (
        await client.get(
            "/api/v1/dashboard/summary", params={"from_date": "2020-01-01", "to_date": "2020-12-31"}
        )
    ).json()
    assert (year["net_worth_computed"], year["net_worth_late_entry"]) == (True, False)


@pytest.mark.asyncio
async def test_an_account_linked_later_counts_on_a_snapshot_day_before_it(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """Its bookings reach back past a stored snapshot, so its walked balance belongs in it."""
    await _quote_the_dollar(db_session)
    snapshot_day = today_local() - timedelta(days=40)
    db_session.add(NetWorthSnapshot(snapshot_date=snapshot_day, total_balance=1_000.0))
    db_session.add(
        Account(
            id="acc_linked_late",
            iban="NL00LATE0000001559",
            name="Linked today",
            balance=800.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
            is_own_account=True,
            # Today on Python's clock: SQLite's default stays behind under --travel-to (#1929).
            created_at=now_utc(),
        )
    )
    db_session.add_all(
        [
            Transaction(id="late_a", account_id="acc_linked_late",
                        booking_date=snapshot_day - timedelta(days=10), amount=300.0,
                        currency="EUR"),
            Transaction(id="late_b", account_id="acc_linked_late",
                        booking_date=snapshot_day + timedelta(days=5), amount=500.0,
                        currency="EUR"),
        ]
    )
    await db_session.commit()

    value, as_of = await _net_worth_as_of_in_base(db_session, snapshot_day)
    assert as_of == snapshot_day
    assert value is not None and float(value.amount) == 1_000.0 + base_currency.of(300.0)

    # Its entry into the series is its first booking, not the day it was linked.
    assert await net_worth_history.entries(db_session) == [
        (snapshot_day - timedelta(days=10), LEG_ACCOUNT)
    ]


@pytest.mark.asyncio
async def test_one_day_read_answers_as_the_whole_series_does(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """`net_worth_on` sums the bookings after its day in SQL; `load_history` reads them one by one.
    Both answer every day alike: a pot the transfer pass moved money into, a booking in a currency
    with no rate, and the days before an account's first booking."""
    db_session.add_all(
        [
            Account(id="acc_bank", iban="NL01BANK0000000001", name="Bank", balance=2_500.0,
                    currency="EUR", is_active=True, is_manual=False, is_own_account=True),
            Account(id="acc_pot", iban="", name="Pot", balance=1_500.0, currency="EUR", is_active=True,
                    is_manual=True, balance_as_of=date(2024, 6, 1)),
            Account(id="acc_gbp", iban="GB01BANK0000000002", name="Pounds", balance=100.0,
                    currency="GBP", is_active=True, is_manual=False, is_own_account=True),
        ]
    )
    db_session.add_all(
        [
            Transaction(id="b1", account_id="acc_bank", booking_date=date(2024, 1, 2),
                        amount=3_000.0, currency="EUR"),
            Transaction(id="b2", account_id="acc_bank", booking_date=date(2025, 3, 1),
                        amount=-500.0, currency="EUR", moved_manual_account_id="acc_pot"),
            Transaction(id="g1", account_id="acc_gbp", booking_date=date(2025, 1, 10),
                        amount=100.0, currency="GBP"),
        ]
    )
    await db_session.commit()
    await _quote_the_dollar(db_session)

    history = await net_worth_history.load_history(db_session)
    for day in (date(2023, 12, 31), date(2024, 5, 31), date(2024, 12, 31), date(2025, 1, 10),
                date(2025, 2, 28), date(2025, 3, 1), date(2025, 6, 30)):
        whole = resolve(history, day)
        one = await net_worth_history.net_worth_on(db_session, day)
        assert (one.figure, one.unknown_legs) == (whole.figure, whole.unknown_legs), day
    # Before the pounds were booked the bank and the pot count once each: 3,000 + 1,000.
    assert _value(resolve(history, date(2024, 12, 31))) == base_currency.of(4_000.0)


@pytest.mark.asyncio
async def test_the_2020_card_changes_by_the_house_from_the_last_day_of_2019(
    db_session: AsyncSession, client: AsyncClient, base_currency: BaseCurrency
) -> None:
    """The change runs from 31 December 2019, a calculated day without the house: 500 then, and
    200.500 at the end of 2020. It grew by the house, and the card calls that an entry."""
    await _owners_case(db_session, client)

    response = await client.get(
        "/api/v1/dashboard/summary", params={"from_date": "2020-01-01", "to_date": "2020-12-31"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["net_worth_delta_since"] == "2019-12-31"
    assert body["net_worth_delta_month"] == base_currency.of(200_000.0)
    assert body["entry_in_period"] is True


@pytest.mark.asyncio
async def test_a_value_in_a_currency_without_a_rate_withholds_the_calculated_day(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """A flat valued in pounds in 2020 and no rate for the pound: the day has no figure, although
    the account beside it is known. Never the pounds read as euros, never 0, and never the flat
    left out as a part whose value was not known yet."""
    db_session.add(
        Account(
            id="acc_1559_eur",
            iban="NL00HIST0000001560",
            name="Current",
            balance=500.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
            is_own_account=True,
        )
    )
    db_session.add(
        ManualAsset(
            id="ast_1559_flat",
            name="Flat",
            kind="property",
            current_value=100_000.0,
            currency="GBP",
            is_active=True,
        )
    )
    await db_session.flush()
    db_session.add_all(
        [
            Transaction(id="t1559_eur", account_id="acc_1559_eur", booking_date=date(2019, 3, 1),
                        amount=500.0, currency="EUR"),
            ManualAssetValuation(
                id="val_1559_flat",
                asset_id="ast_1559_flat",
                as_of=date(2020, 6, 1),
                value=100_000.0,
                source="manual",
                created_at=datetime(2026, 9, 20, 12),
            ),
        ]
    )
    await db_session.commit()

    assert await _net_worth_as_of_in_base(db_session, date(2020, 12, 31)) == (None, date(2020, 12, 31))


@pytest.mark.asyncio
async def test_a_gap_day_is_the_snapshot_before_it_with_the_late_entry(
    db_session: AsyncSession, client: AsyncClient, base_currency: BaseCurrency
) -> None:
    """15 June 2026 falls between the snapshots of 31 May and 30 June: it reads 31 May's, dated so,
    and with the house entered after it, as the chart draws that snapshot."""
    await _owners_case(db_session, client)
    db_session.add(NetWorthSnapshot(snapshot_date=date(2026, 6, 30), total_balance=5_000.0))
    await db_session.commit()

    value, as_of = await _net_worth_as_of_in_base(db_session, date(2026, 6, 15))
    assert as_of == date(2026, 5, 31)
    assert value is not None and float(value.amount) == 5_000.0 + base_currency.of(200_000.0)


@pytest.mark.asyncio
async def test_a_hidden_bank_row_is_no_longer_walked_out_of_the_pot(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """Hiding the bank row reversed the pass's move on the pot (`_reverse_manual_balance`): the bank
    still holds the money, the pot no longer does, so no day before it may take it off the pot."""
    db_session.add_all(
        [
            Account(id="acc_bank", iban="NL01BANK0000000001", name="Bank", balance=2_500.0,
                    currency="EUR", is_active=True, is_manual=False, is_own_account=True),
            Account(id="acc_pot", iban="", name="Pot", balance=1_000.0, currency="EUR",
                    is_active=True, is_manual=True, balance_as_of=date(2024, 6, 1)),
        ]
    )
    db_session.add_all(
        [
            Transaction(id="b1", account_id="acc_bank", booking_date=date(2024, 1, 2),
                        amount=3_000.0, currency="EUR"),
            Transaction(id="b2", account_id="acc_bank", booking_date=date(2025, 3, 1),
                        amount=-500.0, currency="EUR", moved_manual_account_id="acc_pot",
                        duplicate_of_id="b2"),
        ]
    )
    await db_session.commit()
    await _quote_the_dollar(db_session)

    history = await net_worth_history.load_history(db_session)
    # The bank walks its hidden row back (it still holds it); the pot stays at its 1,000.
    for day in (date(2024, 12, 31), date(2025, 6, 30)):
        whole = _value(resolve(history, day))
        assert whole == base_currency.of(4_000.0 if day < date(2025, 3, 1) else 3_500.0), day
        assert _value(await net_worth_history.net_worth_on(db_session, day)) == whole, day


@pytest.mark.asyncio
async def test_a_pot_whose_bank_was_linked_since_is_walked_over_its_own_bookings_only(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """Linking the pot's own bank makes its balance the bank's, and the bank's rows carry the
    incoming side of every earlier transfer: the pass's moves are not taken off a second time."""
    db_session.add_all(
        [
            Account(id="acc_bank", iban="NL01BANK0000000001", name="Bank", balance=2_500.0,
                    currency="EUR", is_active=True, is_manual=False, is_own_account=True),
            Account(id="acc_pot", iban="NL02BANK0000000002", name="Pot", balance=1_500.0,
                    currency="EUR", is_active=True, is_manual=True, balance_source="provider",
                    balance_as_of=date(2026, 7, 1)),
        ]
    )
    db_session.add_all(
        [
            Transaction(id="b1", account_id="acc_bank", booking_date=date(2024, 1, 2),
                        amount=3_000.0, currency="EUR"),
            Transaction(id="b2", account_id="acc_bank", booking_date=date(2025, 3, 1),
                        amount=-500.0, currency="EUR", moved_manual_account_id="acc_pot"),
            Transaction(id="p1", account_id="acc_pot", booking_date=date(2024, 1, 2),
                        amount=1_000.0, currency="EUR"),
            Transaction(id="p2", account_id="acc_pot", booking_date=date(2025, 3, 1),
                        amount=500.0, currency="EUR"),
        ]
    )
    await db_session.commit()
    await _quote_the_dollar(db_session)

    history = await net_worth_history.load_history(db_session)
    assert _value(resolve(history, date(2024, 12, 31))) == base_currency.of(4_000.0)
    assert _value(await net_worth_history.net_worth_on(db_session, date(2024, 12, 31))) == (
        base_currency.of(4_000.0)
    )


@on_both_bases
def test_an_asset_is_its_last_valuation_on_or_before_the_day(base: str) -> None:
    """Two valuations, two values: a day between them reads the earlier one, and a debt too."""
    house = Holding(
        leg=LEG_ASSET, currency=base, created=date(2026, 9, 1),
        observed=((date(2020, 6, 1), 20_000_000), (date(2023, 6, 1), 26_000_000)),
    )
    loan = Holding(
        leg=LEG_LIABILITY, currency=base, created=date(2026, 9, 1),
        observed=((date(2020, 6, 1), 15_000_000), (date(2023, 6, 1), 12_000_000)),
    )
    history = _history([], house, loan, base=base)
    assert _figure(history, date(2021, 12, 31)) == 5_000_000
    assert _figure(history, date(2023, 6, 1)) == 14_000_000
    assert resolve(history, date(2020, 5, 31)).figure is None


# The four smaller points of the #1559 review.


def test_a_measured_day_starts_only_an_account_with_no_booking_and_no_stated_day() -> None:
    """A daily row written on its own day starts an account the bank sends no bookings for
    (#1559). It does not start one that has bookings: a reload can drop the bookings before the
    bank's window, and a walk across that gap would read the balance as flat."""
    measured = date(2024, 1, 1)
    booked = replace(_account(10_000, ((date(2025, 6, 1), 1_000),)), measured_from=measured)
    assert booked.known_from == date(2025, 6, 1)
    bare = replace(_account(10_000, ()), measured_from=measured)
    assert bare.known_from == measured
    assert _account(10_000, ()).known_from == _BASE, "with none of these, the day it was created"


@pytest.mark.asyncio
async def test_a_linked_account_without_bookings_counts_from_the_first_day_it_was_measured(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """A savings account whose bank sends no bookings (#1559). Every sync stamps `balance_as_of`
    with today, so it counted on no past day at all. It counts from the first day its balance was
    measured, its first daily row written on that day itself; a row the backfill wrote then for an
    earlier day is a walk, not a measurement."""
    today = today_local()
    measured = today - timedelta(days=200)
    db_session.add(NetWorthSnapshot(snapshot_date=today - timedelta(days=30), total_balance=2_000.0))
    db_session.add(
        Account(
            id="acc_no_bookings",
            iban="NL00NOBK0000001559",
            name="Savings",
            balance=2_000.0,
            currency="EUR",
            is_active=True,
            is_manual=False,
            is_own_account=True,
            balance_source="provider",
            balance_as_of=today,
            created_at=datetime.combine(today - timedelta(days=400), time(12)),
        )
    )
    await db_session.flush()
    written = datetime.combine(measured, time(12))
    db_session.add_all(
        [
            AccountBalanceSnapshot(account_id="acc_no_bookings", snapshot_date=measured,
                                   balance=2_000.0, created_at=written),
            AccountBalanceSnapshot(account_id="acc_no_bookings",
                                   snapshot_date=measured - timedelta(days=10),
                                   balance=2_000.0, created_at=written),
        ]
    )
    await db_session.commit()
    await _quote_the_dollar(db_session)

    day = today - timedelta(days=100)
    one = await net_worth_history.net_worth_on(db_session, day)
    assert _value(one) == base_currency.of(2_000.0)
    assert (one.computed, one.unknown_legs) == (True, ())
    whole = resolve(await net_worth_history.load_history(db_session), day)
    assert _value(whole) == base_currency.of(2_000.0)
    before = await net_worth_history.net_worth_on(db_session, measured - timedelta(days=5))
    assert (_value(before), before.unknown_legs) == (None, (LEG_ACCOUNT,))
    assert await net_worth_history.entries(db_session) == [(measured, LEG_ACCOUNT)]


@pytest.mark.asyncio
async def test_a_hand_kept_account_follows_one_rule_with_rows_or_without(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """Two pots made on the same day and both restated today; one has a row typed by hand since
    (#1559). They followed two rules: the one without rows counted only from its restatement, the
    one with a row only from that row. Both count from the day they were first stated now, and a
    restatement does not move that day. It has no dated row, so a calculated day before it reads
    the restated balance, less what the rows after that day moved."""
    today = today_local()
    made = today - timedelta(days=300)
    typed = today - timedelta(days=50)
    stamp = datetime.combine(made, time(12))
    db_session.add(NetWorthSnapshot(snapshot_date=today - timedelta(days=30), total_balance=2_000.0))
    db_session.add_all(
        [
            Account(id="acc_pot_plain", iban="NL00POTA0000001559", name="Plain pot",
                    balance=1_200.0, currency="EUR", is_active=True, is_manual=True,
                    balance_source="user", balance_as_of=today, created_at=stamp),
            Account(id="acc_pot_row", iban="NL00POTB0000001559", name="Pot with a row",
                    balance=800.0, currency="EUR", is_active=True, is_manual=True,
                    balance_source="user", balance_as_of=today, created_at=stamp),
        ]
    )
    await db_session.flush()
    db_session.add(
        Transaction(id="manual_pot_row_1", account_id="acc_pot_row", booking_date=typed,
                    amount=100.0, currency="EUR")
    )
    await db_session.commit()
    await _quote_the_dollar(db_session)

    day = today - timedelta(days=100)
    one = await net_worth_history.net_worth_on(db_session, day)
    assert _value(one) == base_currency.of(1_200.0 + 700.0)
    assert one.unknown_legs == ()
    whole = resolve(await net_worth_history.load_history(db_session), day)
    assert _value(whole) == base_currency.of(1_200.0 + 700.0)
    assert sorted(await net_worth_history.entries(db_session)) == [
        (made, LEG_ACCOUNT),
        (made, LEG_ACCOUNT),
    ]


@pytest.mark.asyncio
async def test_every_reader_ends_the_walk_at_a_booking_in_another_currency(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The one-day read, the whole series and the entry marker agree (#1559): a euro account with a
    dollar booking on 1 April 2022 is known from that day, walked back over its euro bookings only,
    and not known on a calculated day before it."""
    db_session.add(NetWorthSnapshot(snapshot_date=date(2026, 5, 31), total_balance=1_000.0))
    db_session.add(
        Account(id="acc_usd_row", iban="NL00USDR0000001559", name="Current", balance=1_000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True)
    )
    await db_session.flush()
    db_session.add_all(
        [
            Transaction(id="usd_row_a", account_id="acc_usd_row", booking_date=date(2019, 3, 1),
                        amount=500.0, currency="EUR"),
            Transaction(id="usd_row_b", account_id="acc_usd_row", booking_date=date(2022, 4, 1),
                        amount=-20.0, currency="USD"),
            Transaction(id="usd_row_c", account_id="acc_usd_row", booking_date=date(2023, 1, 1),
                        amount=300.0, currency="EUR"),
        ]
    )
    await db_session.commit()
    await _quote_the_dollar(db_session)

    history = await net_worth_history.load_history(db_session)
    for day in (date(2021, 12, 31), date(2022, 3, 31)):
        for answer in (resolve(history, day), await net_worth_history.net_worth_on(db_session, day)):
            assert (_value(answer), answer.unknown_legs) == (None, (LEG_ACCOUNT,)), day
    for day, value in ((date(2022, 4, 1), 700.0), (date(2023, 6, 30), 1_000.0)):
        for answer in (resolve(history, day), await net_worth_history.net_worth_on(db_session, day)):
            assert _value(answer) == base_currency.of(value), day
    assert await net_worth_history.entries(db_session) == [(date(2022, 4, 1), LEG_ACCOUNT)]


@pytest.mark.asyncio
async def test_a_holding_valued_only_by_hand_counts_from_the_day_of_its_figure(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """No dated value but its own figure, which is true for the day `last_valued` names (#1559).
    That is its one dated value: it counted on no calculated day and in no late entry before."""
    db_session.add(NetWorthSnapshot(snapshot_date=date(2026, 5, 31), total_balance=5_000.0))
    db_session.add(
        Investment(id="inv_by_hand", name="Fund", kind="fund", current_value=10_000.0,
                   currency="EUR", is_active=True, last_valued=datetime(2021, 3, 1, 9),
                   created_at=datetime(2026, 9, 1, 12))
    )
    await db_session.commit()
    await _quote_the_dollar(db_session)

    before = await net_worth_history.net_worth_on(db_session, date(2020, 12, 31))
    assert (_value(before), before.unknown_legs) == (None, (LEG_INVESTMENT,))
    after = await net_worth_history.net_worth_on(db_session, date(2021, 12, 31))
    assert _value(after) == base_currency.of(10_000.0)
    assert (after.computed, after.unknown_legs) == (True, ())
    # The stored day from before it was typed in carries it: the late entry.
    stored = await net_worth_history.net_worth_on(db_session, date(2026, 5, 31))
    assert _value(stored) == 5_000.0 + base_currency.of(10_000.0)
    assert await net_worth_history.entries(db_session) == [(date(2021, 3, 1), LEG_INVESTMENT)]


# The bank's own figures (#1635).


def _running(amount: str, *, status: str = "BOOK", currency: str = "EUR") -> dict[str, object]:
    """A synced row's payload with the balance the bank left after it, as Enable Banking sends
    it."""
    return {
        "status": status,
        "balance_after_transaction": {"amount": amount, "currency": currency},
    }


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ({"balance_after_transaction": {"amount": "12.50", "currency": "EUR"}}, ("12.50", "EUR")),
        ({"balanceAfterTransaction": {"amount": "-3.10"}}, ("-3.10", None)),
        ({"running_balance": "7.25"}, ("7.25", None)),
        ({"runningBalance": 4}, ("4", None)),
        ({"runningBalance": 0.1}, ("0.1", None)),
        (
            {
                "balance_after_transaction": None,
                "runningBalance": {"amount": "1", "currency": "GBP"},
            },
            ("1", "GBP"),
        ),
        ({"balance_after_transaction": {"amount": None, "currency": "EUR"}}, None),
        ({"balance_after_transaction": "n/a"}, None),
        ({"balance_after_transaction": "NaN"}, None),
        ({"status": "BOOK"}, None),
        (None, None),
    ],
)
def test_the_balance_after_a_booking_is_read_as_the_sync_reads_it(raw, expected) -> None:
    """The four spellings `sync_extractors` reads, a bare figure or an amount with its currency,
    and nothing that does not read as a finite number (#1635): the decimal the bank sent, never a
    float's neighbour of it."""
    got = net_worth_history._running_balance(raw)
    if expected is None:
        assert got is None
        return
    assert got == (Decimal(expected[0]), expected[1])


@pytest.mark.asyncio
async def test_a_bank_account_is_walked_from_the_next_balance_the_bank_sent_with_a_booking(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """Today's 1,000 is 100 more than the bank's own 800 after 1 June 2025 and the 100 booked
    since: an available balance with a credit line in it. Each day is walked back from the first
    of the bank's own figures on or after it, 400 after 1 March 2024 or 800 after 1 June 2025, so
    those 100 stay after the newest, and the line runs on from the older one without a step. Only a
    day after the newest is walked back from today. Two older rows carry a balance too, and neither
    anchors: a day with two bookings has no close of its own, and a pending row is not booked. The
    one-day read agrees with the series on every day."""
    db_session.add(
        Account(id="acc_run", iban="NL00RUNS0000001635", name="Current", balance=1_000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                balance_source="provider")
    )
    db_session.add_all(
        [
            Transaction(id="run_0", account_id="acc_run", booking_date=date(2023, 11, 10),
                        amount=500.0, currency="EUR"),
            Transaction(id="run_p", account_id="acc_run", booking_date=date(2024, 1, 20),
                        amount=-20.0, currency="EUR",
                        raw_payload=_running("480.00", status="PDNG")),
            Transaction(id="run_1", account_id="acc_run", booking_date=date(2024, 2, 15),
                        amount=50.0, currency="EUR", raw_payload=_running("550.00")),
            Transaction(id="run_2", account_id="acc_run", booking_date=date(2024, 2, 15),
                        amount=-50.0, currency="EUR", raw_payload=_running("500.00")),
            Transaction(id="run_3", account_id="acc_run", booking_date=date(2024, 3, 1),
                        amount=-100.0, currency="EUR", raw_payload=_running("400.00")),
            Transaction(id="run_4", account_id="acc_run", booking_date=date(2025, 6, 1),
                        amount=400.0, currency="EUR", raw_payload=_running("800.00")),
            Transaction(id="run_5", account_id="acc_run", booking_date=date(2025, 8, 1),
                        amount=100.0, currency="EUR"),
        ]
    )
    await db_session.commit()
    await _quote_the_dollar(db_session)

    history = await net_worth_history.load_history(db_session)
    (holding,) = history.holdings
    assert holding.anchors == ((date(2024, 3, 1), 40_000), (date(2025, 6, 1), 80_000))
    for day, expected in (
        (date(2023, 12, 31), 500.0),  # 400 less the +50, -50, -100; the pending -20 is not booked
        (date(2024, 3, 1), 400.0),  # the bank's own figure
        (date(2024, 3, 2), 400.0),  # no step after it: 800 less the 400 booked up to 1 June 2025
        (date(2025, 1, 1), 400.0),  # between two of the bank's figures, the later one
        (date(2025, 6, 1), 800.0),  # the bank's own figure, not today's 1,000 less the 100 since
        (date(2025, 7, 1), 900.0),  # after the newest, today's walk: 1,000 less the 100 since
    ):
        assert _value(resolve(history, day)) == base_currency.of(expected), day
        one = await net_worth_history.net_worth_on(db_session, day)
        assert _value(one) == base_currency.of(expected), day


@pytest.mark.asyncio
async def test_a_balance_the_sync_took_from_the_newest_booking_is_anchored_too(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """With no balance from the bank the sync takes the running balance of the newest booking
    (`balance_source` `transactions`): the bank states that figure as well, so its running
    balances anchor the walk as on any linked account (#1635). The bank's 900 holds a booking of
    100 that Balance never received, so today's walk gives 600 on 31 December 2023; the bank's 400
    after 1 March 2024, plus the 100 taken off up to it, gives 500."""
    db_session.add(
        Account(id="acc_run_feed", iban="NL00RUNF0000001635", name="Current", balance=900.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                balance_source="transactions")
    )
    db_session.add_all(
        [
            Transaction(id="runf_0", account_id="acc_run_feed", booking_date=date(2023, 11, 10),
                        amount=500.0, currency="EUR"),
            Transaction(id="runf_1", account_id="acc_run_feed", booking_date=date(2024, 3, 1),
                        amount=-100.0, currency="EUR", raw_payload=_running("400.00")),
            Transaction(id="runf_2", account_id="acc_run_feed", booking_date=date(2025, 6, 1),
                        amount=400.0, currency="EUR", raw_payload=_running("900.00")),
        ]
    )
    await db_session.commit()
    await _quote_the_dollar(db_session)

    history = await net_worth_history.load_history(db_session)
    (holding,) = history.holdings
    assert [day for day, _stated in holding.anchors] == [date(2024, 3, 1), date(2025, 6, 1)]
    day = date(2023, 12, 31)
    assert _value(resolve(history, day)) == base_currency.of(500.0)
    one = await net_worth_history.net_worth_on(db_session, day)
    assert _value(one) == base_currency.of(500.0)


@pytest.mark.asyncio
async def test_a_balance_the_sign_rule_refuses_or_in_another_currency_anchors_nothing(
    db_session: AsyncSession,
) -> None:
    """A card's positive balance today has no established sign (#410), so every day it is walked
    over is withheld, and a balance the bank sent with a booking does not lift that: a figure
    withheld now stays withheld on every day. A positive balance after a booking on a card is
    refused the same way, and a balance in another currency than the account's is not its own
    (#1559): those accounts keep today's walk (#1635)."""
    db_session.add_all(
        [
            Account(id="acc_card_up", iban="NL00CARD0000001635", name="Card", balance=50.0,
                    currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                    balance_source="provider", manual_account_kind="card"),
            Account(id="acc_card_down", iban="NL00CARD0000001636", name="Card", balance=-50.0,
                    currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                    balance_source="provider", manual_account_kind="card"),
            Account(id="acc_run_gbp", iban="NL00RUNG0000001635", name="Current", balance=300.0,
                    currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                    balance_source="provider"),
        ]
    )
    db_session.add_all(
        [
            Transaction(id="card_up", account_id="acc_card_up", booking_date=date(2024, 3, 1),
                        amount=-100.0, currency="EUR", raw_payload=_running("-100.00")),
            Transaction(id="card_down", account_id="acc_card_down",
                        booking_date=date(2024, 3, 1), amount=-100.0, currency="EUR",
                        raw_payload=_running("100.00")),
            Transaction(id="run_gbp", account_id="acc_run_gbp", booking_date=date(2024, 3, 1),
                        amount=-100.0, currency="EUR",
                        raw_payload=_running("200.00", currency="GBP")),
        ]
    )
    await db_session.commit()

    history = await net_worth_history.load_history(db_session)
    assert [holding.anchors for holding in history.holdings] == [(), (), ()]
    for day in (date(2024, 3, 1), date(2025, 1, 1)):
        assert _value(resolve(history, day)) is None, day
        assert _value(await net_worth_history.net_worth_on(db_session, day)) is None, day


@pytest.mark.asyncio
async def test_a_booking_in_another_currency_after_the_anchor_still_ends_the_walk(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The one-day read sums what was booked after the anchor apart from what came before it, so a
    dollar booking after the anchor leaves every day before that booking unknown there too, as it
    does in the series (#1559, #1635). Summed only up to the anchor, 30 June 2023 would read 500."""
    db_session.add(
        Account(id="acc_run_usd", iban="NL00RUNU0000001635", name="Current", balance=1_000.0,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                balance_source="provider")
    )
    db_session.add_all(
        [
            Transaction(id="runu_0", account_id="acc_run_usd", booking_date=date(2023, 1, 2),
                        amount=500.0, currency="EUR"),
            Transaction(id="runu_1", account_id="acc_run_usd", booking_date=date(2024, 3, 1),
                        amount=-100.0, currency="EUR", raw_payload=_running("400.00")),
            Transaction(id="runu_2", account_id="acc_run_usd", booking_date=date(2025, 1, 10),
                        amount=-20.0, currency="USD"),
        ]
    )
    await db_session.commit()
    await _quote_the_dollar(db_session)

    history = await net_worth_history.load_history(db_session)
    (holding,) = history.holdings
    assert [day for day, _stated in holding.anchors] == [date(2024, 3, 1)]
    for day in (date(2023, 6, 30), date(2024, 3, 1), date(2025, 1, 9)):
        one = await net_worth_history.net_worth_on(db_session, day)
        for answer in (resolve(history, day), one):
            assert (_value(answer), answer.unknown_legs) == (None, (LEG_ACCOUNT,)), day
    day = date(2025, 1, 10)
    one = await net_worth_history.net_worth_on(db_session, day)
    for answer in (resolve(history, day), one):
        assert _value(answer) == base_currency.of(1_000.0)


@pytest.mark.asyncio
async def test_a_bank_balance_that_stands_still_while_bookings_move_it_is_not_walked(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The bank reports 0.50 on every day while six days of bookings come in: walking them back
    would put 60 on every earlier day that the bank never showed, so it counts 0.50 on every day it
    is known. Walked as before: an account whose daily rows move on its booking days, one whose
    rows move the day after (a booking posted after that day's last sync), one whose rows move the
    day before (a card payment held at the till), one whose standing rows were filled in
    afterwards rather than written on their day, and one with four booking days to judge by."""
    span = [date(2026, 6, 19) + timedelta(days=n) for n in range(20)]  # 19 June to 8 July
    booked = [date(2026, 6, 23) + timedelta(days=2 * n) for n in range(6)]  # every other day
    first = date(2024, 4, 2)
    # Per account: its balance now, what each booking moved it by, the days it was booked on, how
    # many days after a booking the bank moved its balance (None: never), and the day its daily
    # rows were written when that was not their own day.
    shapes = (
        ("acc_still", 0.5, -10.0, booked, None, None),
        ("acc_moving", 1_000.0, 10.0, booked, 0, None),
        ("acc_late", 400.0, 5.0, booked, 1, None),
        ("acc_held", 100.0, -4.0, booked, -1, None),
        ("acc_filled", 200.0, 5.0, booked, None, date(2026, 9, 1)),
        ("acc_young", 50.0, -1.0, booked[:4], None, None),
    )
    db_session.add_all(
        Account(id=account_id, iban=f"NL0{n}STIL000000163{n}", name=account_id, balance=balance,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
                balance_source="provider")
        for n, (account_id, balance, *_shape) in enumerate(shapes)
    )
    await db_session.flush()

    def not_yet(days: list[date], shift: int | None, day: date) -> int:
        """How many of these bookings the bank had not moved its balance by at the end of `day`."""
        if shift is None:
            return 0
        return sum(booked_on + timedelta(days=shift) > day for booked_on in days)

    for account_id, balance, each, days, shift, written in shapes:
        # The first booking only dates the account: no day it is known on is walked over it.
        db_session.add(Transaction(id=f"{account_id}_first", account_id=account_id,
                                   booking_date=first, amount=100.0, currency="EUR"))
        for day in days:
            db_session.add(Transaction(id=f"{account_id}_{day:%m%d}", account_id=account_id,
                                       booking_date=day, amount=each, currency="EUR"))
        for day in span:
            stamp = written or day
            db_session.add(
                AccountBalanceSnapshot(
                    account_id=account_id,
                    snapshot_date=day,
                    balance=balance - each * not_yet(days, shift, day),
                    created_at=datetime(stamp.year, stamp.month, stamp.day, 12),
                )
            )
    await db_session.commit()
    await _quote_the_dollar(db_session)

    history = await net_worth_history.load_history(db_session)
    assert sorted(holding.walked for holding in history.holdings) == [False] + [True] * 5
    # 0.50, and the others walked back over the bookings since: 940 + 370 + 124 + 170 + 54.
    for day in (first, date(2025, 1, 1)):
        assert _value(resolve(history, day)) == base_currency.of(1_658.5), day
        one = await net_worth_history.net_worth_on(db_session, day)
        assert _value(one) == base_currency.of(1_658.5), day
    assert _value(resolve(history, first - timedelta(days=1))) is None
