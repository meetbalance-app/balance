"""Property-based invariants for the other money walks (#1701, ADR-0008).

`test_property_money.py` holds `fx`, `money_agg` and `transfer_matcher` to their invariants. This
file does the same for the four modules the dashboard's balance and cashflow figures stand on:

* `account_balances`, the one walk the dashboard's account split and the net-worth trace reconcile
  to (#262): the total is the sum of every counted account's measured figure, the savings half and
  the other half add up to it, and an account the totals leave out (inactive, hidden) changes
  nothing. Its running balance walks back from the stored balance, so what a page of bookings
  starts from plus those bookings is where the account ends, whatever order the rows come in;
* `cashflow`: net is income minus expenses, the category lines add up to each total, every trace
  reconciles, an internal transfer pair and a hidden account's booking count as zero, and a
  currency without a rate withholds only the side it is on;
* `card_balance` and `buffer`: what their module docstrings promise, as properties.

Rows are generated: amounts, dates, currencies (one of them without a rate), hidden and inactive
accounts, duplicates and transfer pairs. Amounts are compared within ``MONEY_EPSILON``, never with
``==`` and never rounded (ADR-0003) — except `account_balances`' total, halves and running balance,
which #1849 made exact (ADR-0045): those are `Money`, held with ``==`` (the total and halves to the
one rounding per currency total).
A counterexample is a possible bug in the module under test and is reported as one; it is never
absorbed by loosening the property.

The cashflow scope is the dashboard's own (`_external_cashflow_filter` over the linked, counted
accounts), so "counts as zero" is measured on the figure the reader sees.
"""
from __future__ import annotations

import asyncio
import math
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from decimal import Decimal
from fractions import Fraction

from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401 — importing registers every table on Base.metadata
from app.api.v1.endpoints._dashboard_helpers import (
    _cashflow_excluded_category_ids,
    _eb_account_ids,
    _external_cashflow_filter,
    _own_ibans,
)
from app.core.constants import MONEY_EPSILON
from app.core.money import Money, from_minor, minor_exponent, to_minor
from app.core.timezone import today_local
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.category import Category
from app.models.import_run import ImportRun
from app.models.transaction import Transaction
from app.schemas.figure_trace import codes_withheld_by
from app.services import account_balances, buffer, card_balance, cashflow, fx, money_agg
from app.services.exact_figures import Conversion
from app.services.financial_health import from_unconverted
from tests.schema_template import create_schema

# ── Strategies ────────────────────────────────────────────────────────────────
# Whole cents in ±1e7, as bank data carries them: well inside the range where float64 holds a
# cent exactly, so a sum of a dozen of them drifts by nanocents, far inside MONEY_EPSILON.
CENTS = st.integers(min_value=-10**9, max_value=10**9).map(lambda cents: cents / 100.0)
POSITIVE_CENTS = st.integers(min_value=1, max_value=10**9).map(lambda cents: cents / 100.0)
_RATES = {"EUR": 1.0, "USD": 0.9, "GBP": 1.17, "JPY": 0.006}
# Those rates are the inverse of no ECB quote, so the exact side converts at them as the euros per
# unit they hold (a price), which is what the float fold multiplied by.
_AT_THE_RATES = Conversion(
    "EUR", {"EUR": Decimal(1)}, {code: Decimal(repr(rate)) for code, rate in _RATES.items() if code != "EUR"}
)
# The quotes the exact walk converts at (#1849): units per euro, as the ECB writes them.
_QUOTES = {"USD": Decimal("1.1"), "GBP": Decimal("0.85"), "JPY": Decimal("160")}


def _on_grid(amount: float, currency: str | None) -> float:
    """`amount` on its currency's grid, as bank data and #1847's migration hold it: whole yen, since
    the yen has no decimals (#1849: the sums read whole minor units)."""
    return float(round(amount)) if currency and minor_exponent(currency.upper()) == 0 else amount
_NO_RATE = "XYZ"
# Mostly euro, a stray lower-case code, and now and then a currency with no rate on file.
_CURRENCY = st.sampled_from(("EUR", "EUR", "EUR", "USD", "usd", "GBP", "JPY", _NO_RATE))
_RATED_CURRENCY = st.sampled_from(("EUR", "EUR", "USD", "usd", "GBP", "JPY"))
_KINDS = (None, "savings", "checking", "card", "broker", "debt", "payment_service")
# The sources a total may add up (`card_balance`'s promise, spelled out here so the property does
# not borrow the vocabulary it checks), and ones it must refuse.
_COUNTABLE = (None, "provider", "transactions", "user", "transfers")
_SOURCE = st.sampled_from((*_COUNTABLE, "provider", "absent"))
# The database-backed properties take two fifths of the loaded profile's examples, as
# `test_property_money.py` does: 40 on the default and `ci` profiles, 400 on `nightly`
# (conftest.py), where the night draws what the gate's draw has not.
_TWO_FIFTHS = settings.default.max_examples * 2 // 5


def _same_money(actual: float | None, expected: float | None) -> bool:
    """Both withheld the same way (both None, or both NaN), or both within MONEY_EPSILON."""
    if actual is None or expected is None:
        return actual is None and expected is None
    if math.isnan(actual) or math.isnan(expected):
        return math.isnan(actual) and math.isnan(expected)
    return abs(actual - expected) <= MONEY_EPSILON


# ── Real-code DB harness ──────────────────────────────────────────────────────
# A throwaway in-memory database per example, holding only the tables these modules read:
# creating all sixty took 0.20 s an example, these four 0.03 s (measured 28 September 2026). The
# fifth, the settings, holds the base currency `money_agg` reads (#1849), and the minor-unit twins'
# triggers are created only beside it: they read the base too.
_TABLES = [
    Account.__table__, AppSetting.__table__, Category.__table__, ImportRun.__table__,
    Transaction.__table__,
]


def _run_on_fresh_db(body: Callable[[AsyncSession], Awaitable[None]]) -> None:
    async def _main() -> None:
        engine = create_async_engine(
            "sqlite+aiosqlite:///:memory:",
            poolclass=StaticPool,  # one shared connection so the in-memory DB persists
            connect_args={"check_same_thread": False},
        )
        try:
            async with engine.begin() as conn:
                await conn.run_sync(create_schema, _TABLES)
            maker = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
            async with maker() as session:
                await body(session)
        finally:
            await engine.dispose()

    asyncio.run(_main())


# ── Accounts ──────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class _Acct:
    balance: float
    currency: str
    kind: str | None
    is_manual: bool
    source: str | None
    is_active: bool
    hidden: bool

    @property
    def counts(self) -> bool:
        """`Account.counts_in_totals`: active, and not hidden by the reader (#1621)."""
        return self.is_active and not self.hidden

    @property
    def code(self) -> str:
        return self.currency.upper()


_ACCOUNT = st.builds(
    _Acct,
    balance=CENTS,
    currency=_CURRENCY,
    kind=st.sampled_from(_KINDS),
    is_manual=st.booleans(),
    source=_SOURCE,
    is_active=st.sampled_from((True, True, True, False)),
    hidden=st.sampled_from((False, False, False, True)),
).map(lambda a: replace(a, balance=_on_grid(a.balance, a.currency)))


def _account_rows(specs: list[_Acct]) -> list[Account]:
    return [
        Account(
            id=f"acc{i}", iban=f"NL00WALK{i:010d}", name=f"Account {i}", balance=spec.balance,
            currency=spec.currency, manual_account_kind=spec.kind, is_manual=spec.is_manual,
            balance_source=spec.source, is_active=spec.is_active, hidden_by_user=spec.hidden,
            is_own_account=True,
        )
        for i, spec in enumerate(specs)
    ]


# ── account_balances: the total, its two halves, and what does not count ───────
def _one_rounding(totals: dict[str, int], base: str) -> Money:
    """Each currency's total (minor units) in ``base``, rounded once, a half away from zero, then
    added: ADR-0045's rule, worked out here with fractions rather than with the money core."""
    quotes = {"EUR": Fraction(1), **{code: Fraction(q) for code, q in _QUOTES.items()}}
    minor = 0
    for code, total in totals.items():
        exact = (
            Fraction(total, 10 ** minor_exponent(code)) * quotes[base] / quotes[code]
            * 10 ** minor_exponent(base)
        )
        whole = math.floor(abs(exact) + Fraction(1, 2))
        minor += whole if exact >= 0 else -whole
    return from_minor(minor, base)


@given(accounts=st.lists(_ACCOUNT, max_size=6), base=st.sampled_from(("EUR", "USD")))
@settings(deadline=None, max_examples=_TWO_FIFTHS)
def test_the_account_total_is_every_counted_accounts_figure_and_its_halves_add_up(
    accounts: list[_Acct], base: str
) -> None:
    """The total is the sum of each counted account's own figure, split savings / the rest.

    Each account's figure is `card_balance.measured_money` of its `balance_minor` twin, as the
    module's docstring defines it; each half is its currencies' totals, each converted into the base
    and rounded once (#1849, ADR-0045), and the total is the two halves added — exactly, so any
    order the rows are read in must land on it. An inactive or hidden account is in no half. A
    figure withheld (a card whose sign nobody established, a balance nobody measured, a currency
    without a quote) withholds its half and the total with it.
    """
    counted = [(f"acc{i}", a) for i, a in enumerate(accounts) if a.counts]

    async def _body(session: AsyncSession) -> None:
        session.add_all(_account_rows(accounts))
        await session.commit()
        twins = dict((await session.execute(select(Account.id, Account.balance_minor))).tuples().all())
        totals: dict[bool, dict[str, int]] = {True: {}, False: {}}
        withheld: set[bool] = set()
        for aid, a in counted:
            half = a.kind == "savings"
            figure = card_balance.measured_money(
                twins[aid], a.code, a.kind, is_manual=a.is_manual, source=a.source
            )
            if figure is None or (a.code != "EUR" and a.code not in _QUOTES):
                withheld.add(half)
            else:
                totals[half][a.code] = totals[half].get(a.code, 0) + twins[aid]
        savings, rest = (
            None if half in withheld else _one_rounding(totals[half], base)
            for half in (True, False)
        )

        got = await account_balances.account_balances_in_base(session, base, _QUOTES)

        assert got.savings == savings, (got.savings, savings)
        assert got.non_savings == rest, (got.non_savings, rest)
        assert got.total == (None if savings is None or rest is None else savings + rest)
        assert got.count == len(counted)
        assert got.unverified_cards == sum(
            card_balance.is_unverified_minor(
                twins[aid], a.kind, is_manual=a.is_manual, source=a.source
            )
            for aid, a in counted
        )
        assert got.unconvertible == {
            a.code for _aid, a in counted if a.code != "EUR" and a.code not in _QUOTES
        }

    _run_on_fresh_db(_body)


# ── account_balances: the running balance walk ────────────────────────────────
@dataclass(frozen=True)
class _Row:
    day: int
    amount: float
    foreign: bool
    duplicate: str  # "no", "merged", "hidden", "hidden_import", "undone"
    internal: bool

    @property
    def moves(self) -> bool:
        """`duplicate_pairs.moved_its_balance` on a linked account (#1345, #1574)."""
        return self.duplicate in ("no", "hidden", "hidden_import")


_WALK_ROW = st.builds(
    _Row,
    day=st.integers(min_value=0, max_value=20),
    amount=CENTS,
    foreign=st.sampled_from((False, False, False, False, False, True)),
    duplicate=st.sampled_from(("no", "no", "no", "merged", "hidden", "hidden_import", "undone")),
    # A transfer leg moves its own account like any other booking: the walk must not skip it.
    internal=st.booleans(),
)
_WALK_START = today_local() - timedelta(days=30)
_UNDONE_RUN, _KEPT_RUN = "run_undone", "run_kept"


def _cents(amount: float, code: str) -> Money:
    """A drawn amount (whole cents as a float) as the exact figure its twin holds."""
    return Money(Decimal(repr(amount)), code)


def _sum_cents(amounts: Iterable[float], code: str) -> Money:
    return sum((_cents(amount, code) for amount in amounts), from_minor(0, code))


def _twin(balance: float) -> int | None:
    """The `balance_minor` twin #1847's trigger writes for a euro balance: its shortest decimal to
    the cent, a half away from zero; none for an infinity."""
    figure = from_unconverted(balance, "EUR")
    return None if figure is None else to_minor(figure)


def _walk_rows(account_id: str, prefix: str, rows: list[_Row], code: str) -> list[Transaction]:
    out = []
    for i, row in enumerate(rows):
        tid = f"{prefix}{i:02d}"
        survivor = {
            "no": None,
            # Merged into another row, which a lone row points past (the survivor's absence
            # changes nothing: the predicate reads only this row).
            "merged": f"{prefix}{(i + 1) % len(rows):02d}" if len(rows) > 1 else f"{prefix}99",
            "hidden": tid,
            "hidden_import": tid,
            "undone": tid,
        }[row.duplicate]
        run = {"hidden_import": _KEPT_RUN, "undone": _UNDONE_RUN}.get(row.duplicate)
        day = _WALK_START + timedelta(days=row.day)
        out.append(
            Transaction(
                id=tid, account_id=account_id, booking_date=day, value_date=day,
                amount=row.amount, currency="GBP" if row.foreign else code,
                counterparty_name=f"Party {tid}", is_internal_transfer=row.internal,
                is_manual_override=False, duplicate_of_id=survivor, import_run_id=run,
            )
        )
    return out


@given(
    balance=CENTS,
    code=st.sampled_from(("EUR", "USD")),
    kind=st.sampled_from((None, "savings", "checking", "card")),
    source=st.sampled_from((None, "provider", "transactions", "absent")),
    is_manual=st.sampled_from((False, False, False, True)),
    is_active=st.sampled_from((True, True, True, False)),
    rows=st.lists(_WALK_ROW, min_size=1, max_size=10),
    elsewhere=st.lists(_WALK_ROW, max_size=3),
    data=st.data(),
)
@settings(deadline=None, max_examples=_TWO_FIFTHS)
def test_the_running_balance_starts_where_the_bookings_lead_to_its_balance(
    balance: float,
    code: str,
    kind: str | None,
    source: str | None,
    is_manual: bool,
    is_active: bool,
    rows: list[_Row],
    elsewhere: list[_Row],
    data: st.DataObject,
) -> None:
    """Start of a page plus every booking from there on is the account's balance, in any order.

    Every booking on the page reads the stored balance (`card_balance.measured_money` of it) less every
    newer booking that moved the account: a merged duplicate never moved it, a row the reader hid
    as its own survivor on a linked account did, unless an undone import hid it. A booking in
    another currency withholds every older row, never its own or a newer one. Rows on another
    account are no part of it, and neither the order the rows were written in nor the order the
    page names them in changes a figure. A hand-kept or inactive account has no walk.
    """
    walk = _walk_rows("acc_walk", "w", rows, code)
    moving = sorted(
        ((t.booking_date, t.id, r) for t, r in zip(walk, rows, strict=True) if r.moves),
        key=lambda item: (item[0], item[1]),
        reverse=True,
    )  # newest first, the order a date sort lists them in
    start = data.draw(st.integers(min_value=0, max_value=max(len(moving) - 1, 0)))
    stop = data.draw(st.integers(min_value=min(start + 1, len(moving)), max_value=len(moving)))
    page = moving[start:stop]
    bookings = data.draw(st.permutations([(day, tid) for day, tid, _ in page]))
    written = data.draw(st.permutations(walk))
    start = card_balance.measured_money(
        to_minor(_cents(balance, code)), code, kind, is_manual=False, source=source
    )
    expected: dict[str, Money | None] = {}
    for k, (_, tid, _) in enumerate(moving):
        newer = [r for _, _, r in moving[:k]]
        expected[tid] = (
            None
            if start is None or any(r.foreign for r in newer)
            else start - _sum_cents((r.amount for r in newer), code)
        )

    async def _body(session: AsyncSession) -> None:
        session.add_all(
            [
                Account(id="acc_walk", iban="NL00WALK0000000001", name="Walk", balance=balance,
                        currency=code, manual_account_kind=kind, is_manual=is_manual,
                        balance_source=source, is_active=is_active, is_own_account=True),
                Account(id="acc_else", iban="NL00WALK0000000002", name="Else", balance=0.0,
                        currency=code, is_active=True, is_manual=False, is_own_account=True),
                ImportRun(id=_UNDONE_RUN, created_at=datetime(2026, 1, 1), source_format="csv",
                          undone_at=datetime(2026, 1, 2)),
                ImportRun(id=_KEPT_RUN, created_at=datetime(2026, 1, 1), source_format="csv"),
            ]
        )
        await session.flush()
        # Reversed, so the simplest draw (no reordering) writes the newest id first: a tie on one
        # day that the query left to the storage order then reads back in the wrong order.
        session.add_all([*written[::-1], *_walk_rows("acc_else", "e", elsewhere, code)])
        await session.commit()

        got = await account_balances.running_balances_exact(session, "acc_walk", bookings)
        if is_manual or not is_active:
            assert got is None
            return
        assert got is not None and got.currency == code
        assert set(got.after) == {tid for _, tid, _ in page}
        for tid, value in got.after.items():
            assert value == expected[tid], (tid, value, expected[tid])

        # The issue's sentence, on the page: its start plus every booking from there to the
        # newest is the balance, wherever no foreign booking or withheld balance stands between.
        if page:
            _, oldest_id, oldest = page[-1]
            span = [r for _, _, r in moving[:stop]]
            first = got.after[oldest_id]
            if start is not None and first is not None and not any(r.foreign for r in span):
                opening = first - _cents(oldest.amount, code)
                assert opening + _sum_cents((r.amount for r in span), code) == start

        again = await account_balances.running_balances_exact(session, "acc_walk", bookings[::-1])
        assert again is not None and again.after == got.after

    _run_on_fresh_db(_body)


@given(
    balance=POSITIVE_CENTS,
    withheld_by=st.sampled_from(("card", "debt", "absent")),
    rows=st.lists(_WALK_ROW, min_size=1, max_size=6),
)
@settings(deadline=None, max_examples=_TWO_FIFTHS)
def test_a_walk_over_a_withheld_balance_is_withheld_on_every_row(
    balance: float, withheld_by: str, rows: list[_Row]
) -> None:
    """The figure the totals withhold is withheld on every row of its walk: a positive balance on
    a synced card or loan (a sign nobody established), or a balance nobody measured."""
    kind = withheld_by if withheld_by != "absent" else None
    source = "absent" if withheld_by == "absent" else "provider"

    async def _body(session: AsyncSession) -> None:
        session.add(
            Account(id="acc_walk", iban="NL00WALK0000000001", name="Walk", balance=balance,
                    currency="EUR", manual_account_kind=kind, is_manual=False,
                    balance_source=source, is_active=True, is_own_account=True)
        )
        await session.flush()
        walk = _walk_rows("acc_walk", "w", rows, "EUR")
        session.add_all(walk)
        await session.commit()

        got = await account_balances.running_balances_exact(
            session, "acc_walk", [(t.booking_date, t.id) for t in walk]
        )
        assert got is not None
        assert all(value is None for value in got.after.values()), got.after

    _run_on_fresh_db(_body)


# ── cashflow ──────────────────────────────────────────────────────────────────
# Two euro accounts and a dollar account the dashboard counts, one the reader hid and one kept by
# hand (which the dashboard's cashflow scope leaves out: it reads linked accounts only).
_CF_ACCOUNTS = {
    "A": ("EUR", False, False),
    "B": ("EUR", False, False),
    "U": ("USD", False, False),
    "H": ("EUR", False, True),
    "M": ("EUR", True, False),
}
_PERIOD_START = today_local() - timedelta(days=60)
_PERIOD_END = _PERIOD_START + timedelta(days=27)
_EXCLUDED_CATEGORY = "moved"


def _iban(letter: str) -> str:
    return f"NL00CASH{ord(letter):010d}"


@dataclass(frozen=True)
class _Booking:
    account: str
    amount: float
    day: int  # from the period's first day; a few fall outside it
    currency: str | None  # None: the account's own
    category: str | None
    to_stranger: bool  # an external counterparty IBAN, or none at all
    left_out: bool  # excluded_from_reports (#604)


def _bookings(currency: st.SearchStrategy[str], accounts: tuple[str, ...]) -> st.SearchStrategy:
    return st.builds(
        _Booking,
        account=st.sampled_from(accounts),
        amount=CENTS,
        day=st.integers(min_value=-3, max_value=30),
        currency=st.one_of(st.none(), currency),
        category=st.sampled_from((None, "food", "rent", _EXCLUDED_CATEGORY)),
        to_stranger=st.booleans(),
        left_out=st.sampled_from((False, False, False, True)),
    ).map(lambda b: replace(b, amount=_on_grid(b.amount, b.currency)))


_BOOKING = _bookings(_CURRENCY, tuple(_CF_ACCOUNTS))


@dataclass(frozen=True)
class _Pair:
    accounts: list[str]  # [debit side, credit side]
    amount: float
    day: int
    matched: bool  # the matcher's flag and link, or only the other own IBAN on each leg
    names_other: bool  # a matched leg still names the other account's IBAN


_PAIR = st.builds(
    _Pair,
    accounts=st.lists(st.sampled_from(tuple(_CF_ACCOUNTS)), min_size=2, max_size=2, unique=True),
    amount=POSITIVE_CENTS,
    day=st.integers(min_value=0, max_value=27),
    matched=st.booleans(),
    names_other=st.booleans(),
)


def _cashflow_setup() -> list[object]:
    return [
        *(
            Account(id=key, iban=_iban(key), name=f"Account {key}", balance=0.0, currency=cur,
                    is_manual=manual, hidden_by_user=hidden, is_active=True, is_own_account=True)
            for key, (cur, manual, hidden) in _CF_ACCOUNTS.items()
        ),
        Category(id="food", name="Food"),
        Category(id="rent", name="Rent"),
        Category(id=_EXCLUDED_CATEGORY, name="Moved", is_excluded_from_cashflow=True),
    ]


def _booking_rows(prefix: str, bookings: list[_Booking]) -> list[Transaction]:
    return [
        Transaction(
            id=f"{prefix}{i:02d}", account_id=b.account,
            booking_date=_PERIOD_START + timedelta(days=b.day), amount=b.amount,
            currency=b.currency or _CF_ACCOUNTS[b.account][0], category_id=b.category,
            counterparty_iban=f"NL00STRA{i:010d}" if b.to_stranger else None,
            counterparty_name=f"Stranger {i}", is_internal_transfer=False,
            is_manual_override=False, excluded_from_reports=b.left_out,
        )
        for i, b in enumerate(bookings)
    ]


def _pair_rows(i: int, pair: _Pair) -> list[Transaction]:
    day = _PERIOD_START + timedelta(days=pair.day)
    debit, credit = pair.accounts
    ids = {debit: f"p{i:02d}d", credit: f"p{i:02d}c"}

    def leg(account: str, other: str, amount: float) -> Transaction:
        return Transaction(
            id=ids[account], account_id=account, booking_date=day, value_date=day,
            amount=amount, currency=_CF_ACCOUNTS[account][0],
            counterparty_iban=_iban(other) if (pair.names_other or not pair.matched) else None,
            counterparty_name=f"Account {other}", is_internal_transfer=pair.matched,
            matched_transfer_id=ids[other] if pair.matched else None, is_manual_override=False,
        )

    return [leg(debit, credit, -pair.amount), leg(credit, debit, pair.amount)]


async def _dashboard_cashflow(session: AsyncSession) -> tuple[cashflow.CashflowInBase, list]:
    """The dashboard's cashflow figures for the period, over the dashboard's own scope."""
    filters = _external_cashflow_filter(
        await _eb_account_ids(session),
        await _own_ibans(session),
        await _cashflow_excluded_category_ids(session),
    )
    conditions = [
        Transaction.booking_date >= _PERIOD_START,
        Transaction.booking_date <= _PERIOD_END,
        *filters,
    ]
    # The lines below and the totals convert alike, at the rates.
    conversion = _AT_THE_RATES
    return (
        await cashflow.compute_cashflow_in_base(
            session,
            base_conditions=conditions,
            base=conversion.base,
            quotes=conversion.quotes,
            coin_prices=conversion.coin_prices,
        ),
        conditions,
    )


@given(bookings=st.lists(_BOOKING, max_size=10), pairs=st.lists(_PAIR, max_size=3))
@settings(deadline=None, max_examples=_TWO_FIFTHS)
def test_cashflow_net_is_income_minus_expenses_and_the_category_lines_add_up(
    bookings: list[_Booking], pairs: list[_Pair]
) -> None:
    """Net is income minus expenses; every trace reconciles to its figure; each total is the sum
    of its category lines (`money_agg.category_totals_in_base` over the same scope, as the donut
    reads it). A withheld operand withholds the net, and then a line is withheld too.

    EACH LINE IS A FIGURE OF ITS OWN since #1849, its currencies' totals converted and rounded once,
    and so is the total (ADR-0045, decision 4). In the base alone the lines add up to the total;
    each converted currency can leave every line and the total half a cent from its unrounded
    value, so there they add up within that: two dollar lines of 0.05 at 0.9 are 0.05 each, and
    their total 0.09."""
    converted = {
        (b.currency or _CF_ACCOUNTS[b.account][0]).upper() for b in bookings
    } | {_CF_ACCOUNTS[account][0] for pair in pairs for account in pair.accounts}
    converted.discard("EUR")

    async def _body(session: AsyncSession) -> None:
        session.add_all(_cashflow_setup())
        await session.flush()
        session.add_all(_booking_rows("x", bookings))
        for i, pair in enumerate(pairs):
            session.add_all(_pair_rows(i, pair))
        await session.commit()
        got, conditions = await _dashboard_cashflow(session)

        for figure, trace in (
            (got.income, got.income_trace),
            (got.expenses, got.expense_trace),
            (got.cashflow, got.cashflow_trace),
        ):
            assert trace.reconciles()
            if figure is None:
                assert trace.result is None
            else:
                assert trace.result is not None and Decimal(repr(trace.result)) == figure.amount
        if got.income is None or got.expenses is None:
            assert got.cashflow is None
        else:
            assert got.cashflow == got.income - got.expenses

        excluded = await _cashflow_excluded_category_ids(session)
        for sign, absolute, total in ((1, False, got.income), (-1, True, got.expenses)):
            direction = Transaction.amount > 0 if sign > 0 else Transaction.amount < 0
            lines = await money_agg.category_totals_in_base(
                session, [*conditions, direction], *_AT_THE_RATES,
                absolute=absolute, excluded_category_ids=excluded,
            )
            summed = (
                math.nan
                if None in lines.values()
                else math.fsum(float(line.amount) for line in lines.values() if line is not None)
            )
            if total is None:
                assert math.isnan(summed), (lines, total)
            elif converted:
                slack = 0.005 * (len(lines) + 1) * len(converted)
                assert abs(summed - float(total.amount)) <= slack + 1e-9, (lines, total)
            else:
                assert _same_money(summed, float(total.amount)), (lines, total)

    _run_on_fresh_db(_body)


@given(
    bookings=st.lists(_BOOKING, max_size=8),
    pairs=st.lists(_PAIR, min_size=1, max_size=3),
    hidden=st.lists(_bookings(_CURRENCY, ("H",)), max_size=3),
)
@settings(deadline=None, max_examples=_TWO_FIFTHS)
def test_cashflow_an_internal_transfer_pair_counts_as_zero(
    bookings: list[_Booking], pairs: list[_Pair], hidden: list[_Booking]
) -> None:
    """Adding a transfer pair between two own accounts moves no cashflow figure, on either side:
    not income, not expenses, not the net. Whether the matcher flagged and linked the legs or
    each leg only names the other account's IBAN, and whichever accounts they are on (a hidden
    or a hand-kept one included). A booking on a hidden account counts as zero too (#1621), even
    in a currency without a rate."""

    async def _body(session: AsyncSession) -> None:
        session.add_all(_cashflow_setup())
        await session.flush()
        session.add_all(_booking_rows("x", bookings))
        await session.commit()
        before, _ = await _dashboard_cashflow(session)

        for i, pair in enumerate(pairs):
            session.add_all(_pair_rows(i, pair))
        session.add_all(_booking_rows("h", hidden))
        await session.commit()
        after, _ = await _dashboard_cashflow(session)

        for name in ("income", "expenses", "cashflow"):
            assert getattr(after, name) == getattr(before, name), (
                name, getattr(before, name), getattr(after, name),
            )

    _run_on_fresh_db(_body)


@given(
    bookings=st.lists(_bookings(_RATED_CURRENCY, ("A", "B", "U", "H", "M")), max_size=8),
    amount=CENTS.filter(lambda a: abs(a) >= 0.01),
)
@settings(deadline=None, max_examples=_TWO_FIFTHS)
def test_cashflow_a_currency_without_a_rate_withholds_only_its_own_side(
    bookings: list[_Booking], amount: float
) -> None:
    """One counted booking in a currency with no rate withholds the side it is on and the net,
    names that currency, and leaves the other side's figure exactly where it was."""

    async def _body(session: AsyncSession) -> None:
        session.add_all(_cashflow_setup())
        await session.flush()
        session.add_all(_booking_rows("x", bookings))
        await session.commit()
        before, _ = await _dashboard_cashflow(session)

        session.add(
            Transaction(
                id="unrated", account_id="A", booking_date=_PERIOD_START, amount=amount,
                currency=_NO_RATE, counterparty_name="Stranger", is_internal_transfer=False,
                is_manual_override=False,
            )
        )
        await session.commit()
        after, _ = await _dashboard_cashflow(session)

        side, other = ("income", "expenses") if amount > 0 else ("expenses", "income")
        assert before.cashflow is not None
        assert getattr(after, side) is None and after.cashflow is None
        assert getattr(after, other) == getattr(before, other)
        assert codes_withheld_by(after.cashflow_trace) == {_NO_RATE}

    _run_on_fresh_db(_body)


# ── card_balance: the writer and the reader of a stored balance ────────────────
_INDICATOR = st.sampled_from(("DBIT", "dbit", " DBIT ", "CRDT", "crdt", "Crdt\n", None, "", "OTHR"))
_ANY_BALANCE = st.one_of(
    CENTS,
    st.floats(min_value=-0.01, max_value=0.01, allow_nan=False),  # a settled card's residue
    st.sampled_from((math.inf, -math.inf)),
)


@given(amount=CENTS, indicator=_INDICATOR)
def test_a_present_indicator_decides_the_sign_and_an_absent_one_keeps_the_amount(
    amount: float, indicator: str | None
) -> None:
    """Rule 1 of #410: DBIT stores the amount negative, CRDT positive, whatever sign the wire
    sent and however the code is cased or padded; without an indicator the amount is kept as it
    came. The magnitude is always the wire's."""
    stored = card_balance.balance_from_wire(amount, indicator)
    code = (indicator or "").strip().upper()

    assert abs(abs(stored) - abs(amount)) <= MONEY_EPSILON
    if code == "DBIT":
        assert stored <= 0.0
    elif code == "CRDT":
        assert stored >= 0.0
    else:
        assert abs(stored - amount) <= MONEY_EPSILON


@given(
    balance=_ANY_BALANCE,
    kind=st.sampled_from(_KINDS),
    is_manual=st.booleans(),
    source=st.sampled_from((*_COUNTABLE, "absent", "stale", "estimated")),
)
def test_a_balance_is_withheld_exactly_where_the_module_refuses_it(
    balance: float, kind: str | None, is_manual: bool, source: str | None
) -> None:
    """The refusals `card_balance` promises, and nothing else withheld:

    - a balance from a source outside the countable set is a placeholder (#412);
    - an infinite balance is no measurement on any account;
    - on a synced card or loan, a positive balance beyond a rounding residue is a sign the wire
      never established (rule 3), while a negative one or a residue counts (rule 2);
    - a hand-kept account is never withheld for its sign, and no other kind is either.

    The exact face (`measured_money`) reads the twin the trigger writes (none for an infinity): it is
    None exactly where those refusals hold of the twin, and the twin itself elsewhere.
    """
    refused = card_balance.is_unverified(balance, kind, is_manual=is_manual, source=source)
    twin = _twin(balance)
    figure = card_balance.measured_money(twin, "EUR", kind, is_manual=is_manual, source=source)

    if source not in _COUNTABLE or not math.isfinite(balance):
        assert refused
        assert figure is None
    elif kind in ("card", "debt") and not is_manual:
        assert refused == (balance > MONEY_EPSILON)
        assert twin is not None and (figure is None) == (twin > 0)
    else:
        assert not refused
        assert twin is not None and figure == from_minor(twin, "EUR")


@given(
    amount=CENTS,
    indicator=st.sampled_from(("DBIT", "CRDT", None)),
    kind=st.sampled_from(("card", "debt")),
    source=st.sampled_from(_COUNTABLE),
)
def test_a_synced_debt_never_reaches_a_total_as_money_held(
    amount: float, indicator: str | None, kind: str, source: str | None
) -> None:
    """What the writer stores, the reader never adds the wrong way round: on a synced card or loan
    the figure a total may use is withheld or at most a rounding residue above zero, so € 250 owed
    never folds in as € 250 held. A DBIT balance is always a figure."""
    stored = card_balance.balance_from_wire_money(_cents(amount, "EUR"), indicator)
    figure = card_balance.measured_money(to_minor(stored), "EUR", kind, is_manual=False, source=source)

    assert figure is None or to_minor(figure) <= 0
    if indicator == "DBIT":
        assert figure is not None


# ── buffer: the spendable accounts, or no figure ──────────────────────────────
@given(accounts=st.lists(_ACCOUNT, max_size=6))
@settings(deadline=None, max_examples=_TWO_FIFTHS)
def test_the_buffer_is_the_counted_payment_accounts_or_withheld(accounts: list[_Acct]) -> None:
    """The buffer sums the counted accounts that are not savings, a card, broker cash or a loan,
    an untyped account included, each converted to EUR. An unmeasured balance among them withholds
    it first (#412), then a currency without a rate (named in the trace), and an account outside
    them (hidden, inactive, or of an excluded kind) changes nothing. Its trace reconciles.

    Since #1849 each currency's total is converted and rounded once (ADR-0045, decision 4), so the
    buffer lies within half a cent per converted currency of the unrounded float sum, and on it
    where every account is in euros."""
    spendable = [
        a for a in accounts if a.counts and a.kind not in ("savings", "card", "broker", "debt")
    ]
    unmeasured = [a for a in spendable if a.source not in _COUNTABLE]
    missing = {a.code for a in spendable if a.code != "EUR" and a.code not in _RATES}

    async def _body(session: AsyncSession) -> None:
        session.add_all(_account_rows(accounts))
        await session.commit()
        value, trace = await buffer.compute_buffer_in_base(session, *_AT_THE_RATES)

        assert trace.reconciles()
        if unmeasured:
            assert value is None and trace.result is None
        elif missing:
            assert value is None and trace.result is None
            assert codes_withheld_by(trace) == missing
        else:
            expected = math.fsum(fx.to_eur(a.balance, a.currency, _RATES) for a in spendable)
            converted = {a.code for a in spendable} - {"EUR"}
            assert value is not None
            assert abs(float(value.amount) - expected) <= 0.005 * len(converted) + 1e-6, (value, expected)
            assert trace.result is not None and Decimal(repr(trace.result)) == value.amount

    _run_on_fresh_db(_body)
