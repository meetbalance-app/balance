"""A recurring group keeps its money as its figures alone, and the detector's memo is per database
(#1849, plan #1811).

WHAT WAS WRONG. A group carried each of its five figures twice, as `Money` (`figures`) and as the
float the callers not converted yet read, with `eur_or_nan` to turn a withheld one into NaN; a bill's
price (`projected_bill_amount`) and each payment of the series a report draws were floats. The
memo of the detector's answers was keyed on the day, the window and the scope alone: a process
that read two databases answered the second from the first (the Dutch demo's bills on the
American demo's screens, in euros).

WHAT HOLDS NOW. The group's money is `figures` (the old names read it); a bill's price is
`projected_bill`, `Money` of the base, the card's rule, equal to the float price to the cent on
both bases (`_PRICES_BEFORE`, the float code's own, recorded); a payment is its debit in its own
currency, and a report converts a month's total per currency once; the memo is per database and
base.
"""
from __future__ import annotations

import dataclasses
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import time_machine
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from app.core.money import Money, to_minor
from app.models.app_setting import AppSetting
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import recurring_expenses
from app.services.recurring_expenses import RecurringExpenseGroup, detect_recurring_expenses
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency
from tests.schema_template import create_schema

_TODAY = date(2026, 9, 15)
#: IBAN -> (payee, the debits oldest first as (amount, currency)), one a month up to a few days ago.
_BILLS = {
    "NL01ENER0000000001": ("Energie", [("100.00", "EUR")] * 5 + [("130.00", "EUR")]),
    "NL02WATR0000000002": ("Water", [("40.00", "EUR")] * 5 + [("38.00", "EUR")]),
    "US03STRM0000000003": ("Streaming", [("10.01", "USD")] * 6),
}


def _seed(db: AsyncSession) -> None:
    for iban, (payee, debits) in _BILLS.items():
        for n, (amount, currency) in enumerate(debits):
            db.add(Transaction(
                id=f"{iban[2:6]}_{n}", account_id=None,
                booking_date=_TODAY - timedelta(days=5 + 30 * (len(debits) - 1 - n)),
                amount=-float(amount), currency=currency, counterparty_name=payee,
                counterparty_iban=iban, category_id="cat_fixed_costs",
                categorization_source="dictionary", is_internal_transfer=False,
                is_manual_override=False,
            ))


def _float_names() -> set[str]:
    return {
        field.name for field in dataclasses.fields(RecurringExpenseGroup) if "float" in str(field.type)
    }


def test_a_group_holds_its_money_only_as_its_figures() -> None:
    assert _float_names() <= {"confidence"}
    names = {field.name for field in dataclasses.fields(RecurringExpenseGroup)}
    assert not names & {"average_amount", "last_amount", "monthly_equivalent", "annual_cost"}
    assert not hasattr(recurring_expenses, "eur_or_nan")
    assert not hasattr(recurring_expenses, "_as_float")
    assert not hasattr(recurring_expenses, "projected_bill_amount")


def test_the_cadence_reads_the_median_interval_in_days() -> None:
    assert recurring_expenses._classify_cadence(median_interval_days=30) == "monthly"
    assert recurring_expenses._next_on_the_calendar(
        date(2026, 9, 1), "weekly", median_interval_days=7.0
    ) == date(2026, 9, 8)


#: The float price before this change (`projected_bill_amount`, gone since) in whole cents per base, as
#: (without a profile, with one): the last amount when it rose or when the reader keeps a profile.
_PRICES_BEFORE = {
    "EUR": {"Energie": (13000, 13000), "Water": (4000, 3800), "Streaming": (801, 801)},
    "USD": {"Energie": (16250, 16250), "Water": (5000, 4750), "Streaming": (1001, 1001)},
}


@time_machine.travel("2026-09-15 12:00:00", tick=False)
async def test_a_bill_is_priced_in_the_base_as_the_card_prices_it(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    db_session.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    _seed(db_session)
    await db_session.commit()

    groups = await detect_recurring_expenses(db_session, reference=_TODAY)

    found: dict[str, tuple[int, int]] = {}
    for group in groups:
        prices = [
            recurring_expenses.projected_bill(group, has_profile=profile) for profile in (False, True)
        ]
        for price, profile in zip(prices, (False, True), strict=True):
            assert isinstance(price, Money) and price.currency == base_currency, profile
        found[group.label] = (to_minor(prices[0]), to_minor(prices[1]))
    assert found == _PRICES_BEFORE[base_currency.code]


@time_machine.travel("2026-09-15 12:00:00", tick=False)
async def test_a_payment_is_its_debit_in_its_own_currency(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """10.01 dollars stay 10.01 dollars: a report converts the month's dollars once."""
    db_session.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    _seed(db_session)
    await db_session.commit()

    groups = {g.label: g for g in await detect_recurring_expenses(db_session, reference=_TODAY)}

    for label, debits in _BILLS.values():
        payments = groups[label].payments
        assert [paid for _day, paid in payments] == [
            Money(Decimal(amount), currency) for amount, currency in debits
        ], label


#: Three monthly bills in dollars on a euro base at the ECB's 1.0816 (S11 skeptic): September's
#: 37.18 dollars are 34.375 euros, which the one rule rounds to 34.38. Each payment converted on its
#: own to 28 digits and the three added lay a hair below the half, on 34.37.
_DOLLAR_BILLS = {
    "US11CLDA0000000011": ("Cloud A", "12.39"),
    "US12CLDB0000000012": ("Cloud B", "12.39"),
    "US13CLDC0000000013": ("Cloud C", "12.40"),
}


@time_machine.travel("2026-09-15 12:00:00", tick=False)
async def test_a_months_payments_are_each_currencys_total_converted_once(
    db_session: AsyncSession,
) -> None:
    from app.services import report_planner

    db_session.add(ExchangeRate(currency="USD", rate=1 / 1.0816, quote="1.0816", source="ecb"))
    for iban, (payee, amount) in _DOLLAR_BILLS.items():
        for n in range(6):
            db_session.add(Transaction(
                id=f"{iban[2:8]}_{n}", account_id=None,
                booking_date=_TODAY - timedelta(days=5 + 30 * n),
                amount=-float(amount), currency="USD", counterparty_name=payee,
                counterparty_iban=iban, category_id="cat_fixed_costs",
                categorization_source="dictionary", is_internal_transfer=False,
                is_manual_override=False,
            ))
    await db_session.commit()

    september = [
        row["amount"]
        for key in ("fixed_costs", "subscriptions")
        for row in await report_planner._dataset_for_widget(
            db=db_session, datasource_key=key, from_date=date(2026, 9, 1), to_date=_TODAY,
            dimensions=["month"], metrics=["amount"], merged_filters={},
        )
        if row["month"] == "2026-09"
    ]

    assert september == [34.38]


@time_machine.travel("2026-09-15 12:00:00", tick=False)
async def test_a_bill_without_a_rate_withholds_every_month_it_covers(
    db_session: AsyncSession,
) -> None:
    """A rent of 10,000 pesos a month since March, with no quote for the peso, beside an energy bill
    in euros since January (S11 skeptic): March to September each show a dash and the column has
    no total, where March alone did and April to September showed the euros without the rent; and
    every payment is counted, the rent's seven with them, where it counted one."""
    from app.services import report_planner

    bills = (
        ("AR21ALQU0000000021", "Alquiler", "10000.00", "ARS", range(3, 10)),
        ("NL22ENER0000000022", "Energie", "100.00", "EUR", range(1, 10)),
    )
    for iban, payee, amount, currency, months in bills:
        for month in months:
            day = date(2026, month, 10)
            db_session.add(Transaction(
                id=f"{iban[4:8]}_{month}", account_id=None, booking_date=day, value_date=day,
                amount=-float(amount), currency=currency, counterparty_name=payee,
                counterparty_iban=iban, category_id="cat_fixed_costs",
                categorization_source="dictionary", is_internal_transfer=False,
                is_manual_override=False,
            ))
    await db_session.commit()

    rows = [
        row
        for key in ("fixed_costs", "subscriptions")
        for row in await report_planner._dataset_for_widget(
            db=db_session, datasource_key=key, from_date=date(2026, 1, 1), to_date=_TODAY,
            dimensions=["month"], metrics=["amount", "occurrences"], merged_filters={},
        )
    ]

    assert len(rows) == 9, "the two bills in one block, a row a month"
    by_month = {row["month"]: row for row in rows}
    assert sorted(by_month) == [f"2026-{m:02d}" for m in range(1, 10)]
    assert [by_month[f"2026-{m:02d}"]["amount"] for m in range(1, 10)] == [100.0, 100.0] + [None] * 7
    assert report_planner._metric_totals(rows, ["amount"]).get("amount") is None
    assert sum(row["occurrences"] for row in rows) == 16


async def _database(
    path: Path | None, base: str, payee: str, amount: float
) -> async_sessionmaker:
    """A ledger of its own: a file at `path`, or one in memory (the same address for every one)."""
    engine = (
        create_async_engine(f"sqlite+aiosqlite:///{path}")
        if path is not None
        else create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool)
    )
    async with engine.begin() as connection:
        await connection.run_sync(create_schema)
    maker = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    async with maker() as session:
        session.add(AppSetting(key="BASE_CURRENCY", value=base))
        for n in range(6):
            session.add(Transaction(
                id=f"bill_{n}", account_id=None, booking_date=_TODAY - timedelta(days=5 + 30 * n),
                amount=-amount, currency=base, counterparty_name=payee,
                counterparty_iban=f"NL00{payee.upper()[:4]}0000000001",
                categorization_source="dictionary", is_internal_transfer=False,
                is_manual_override=False,
            ))
        await session.commit()
    return maker


async def test_two_ledgers_at_one_address_and_one_base_each_get_their_own_bills() -> None:
    """The memo tells two engines apart by the engine itself: two ledgers in memory share the
    address `sqlite+aiosqlite://` and the base, and each still answers with its own bill."""
    first = await _database(None, "EUR", "Huur", 950.0)
    second = await _database(None, "EUR", "Rent", 1200.0)
    try:
        answers = []
        for maker in (first, second):
            async with maker() as session:
                answers.append(await detect_recurring_expenses(session, reference=_TODAY))
    finally:
        for maker in (first, second):
            await maker.kw["bind"].dispose()
        recurring_expenses.invalidate_recurring_cache()

    (huur,), (rent,) = answers
    assert (huur.label, huur.figures.average) == ("Huur", Money(Decimal("950.00"), "EUR"))
    assert (rent.label, rent.figures.average) == ("Rent", Money(Decimal("1200.00"), "EUR"))


async def test_two_databases_in_one_process_each_get_their_own_bills(tmp_path: Path) -> None:
    """The Dutch household and the American one, read one after the other on the same day."""
    dutch = await _database(tmp_path / "nl.db", "EUR", "Huur", 950.0)
    american = await _database(tmp_path / "us.db", "USD", "Rent", 1200.0)
    try:
        answers = []
        for maker in (dutch, american):
            async with maker() as session:
                answers.append(await detect_recurring_expenses(session, reference=_TODAY))
    finally:
        for maker in (dutch, american):
            await maker.kw["bind"].dispose()
        recurring_expenses.invalidate_recurring_cache()

    (huur,), (rent,) = answers
    assert (huur.label, huur.figures.average) == ("Huur", Money(Decimal("950.00"), "EUR"))
    assert (rent.label, rent.figures.average) == ("Rent", Money(Decimal("1200.00"), "USD"))
