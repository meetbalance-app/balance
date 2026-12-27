"""Dashboard reports, exports and currency exposure endpoints."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from decimal import Decimal
from fractions import Fraction

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import extract, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql import ColumnElement

from app.api.deps import get_overlay_db as get_db
from app.api.v1.endpoints._dashboard_helpers import (
    _cashflow_excluded_category_ids,
    _categories_per_part,
    _eb_account_ids,
    _external_cashflow_filter,
    _own_ibans,
)
from app.core.money import Money
from app.core.month_bounds import elapsed_year_end
from app.core.timezone import today_local
from app.models.category import Category
from app.models.transaction import Transaction
from app.schemas.dashboard import AnnualCategory, AnnualMonth, AnnualReport, CurrencyExposure

router = APIRouter()

#: The base, the ECB quotes and the coin prices, as `money_agg`'s exact functions take them.
Conversion = tuple[str, Mapping[str, Decimal], Mapping[str, Decimal] | None]


@router.get(
    "/currency-exposure",
    response_model=list[CurrencyExposure],
    summary="Currency exposure",
    description=(
        "Returns the portfolio per currency converted to the base currency (`base_currency`) "
        "based on cached exchange rates."
    ),
)
async def get_currency_exposure(
    db: AsyncSession = Depends(get_db),
) -> list[CurrencyExposure]:
    """Portfolio per currency, converted to the installation's base currency (F7), exact (#1849):
    each currency's minor-unit total converted once."""
    from app.models.account import Account
    from app.services import account_balances, card_balance, exact_figures, fx

    conversion = await exact_figures.conversion(db)
    base = conversion.base
    # Currency EXPOSURE is a position question, so a card belongs in it — a debt in dollars is
    # dollar exposure. What it must not do is contribute a figure nobody established (#410): the
    # sum is folded per account through `card_balance.measured_money`, and one it withholds
    # withholds its currency's figure in the base. The accounts are the ones net worth counts, so
    # a hidden one holds no exposure (#1621).
    rows = await db.execute(
        select(
            Account.currency,
            Account.balance,
            Account.balance_minor,
            Account.manual_account_kind,
            Account.is_manual,
            Account.balance_source,
        ).where(Account.counts_in_totals())
    )
    native_by_currency: dict[str, list[Money | None]] = {}
    measured_by_currency: dict[str, list[Money | None]] = {}
    for currency, balance, minor, kind, is_manual, source in rows.all():
        code = (currency or base).upper()
        # TWO SUMS, ON PURPOSE. `balance` means "the figures standing on these accounts"; the base
        # column is the one a reader compares and adds, so THAT is where an unestablished card sign
        # is withheld. A balance whose twin is missing is read from its float once; one that is no
        # figure at all (an infinity) and a code that is no currency withhold both columns.
        try:
            native = exact_figures.stored(minor, balance, code)
            measured = card_balance.measured_money(
                minor, code, kind, is_manual=bool(is_manual), source=source
            )
        except ValueError:
            native = measured = None
        native_by_currency.setdefault(code, []).append(native)
        measured_by_currency.setdefault(code, []).append(measured)
    exposure: list[CurrencyExposure] = []
    for code, natives in native_by_currency.items():
        balance, measured = (
            None if None in figures else exact_figures.add(figures, code)
            for figures in (natives, measured_by_currency[code])
        )
        # THE ROW STAYS, ITS BASE VALUE DOES NOT. This card exists to say WHICH currencies are
        # held, so dropping the row would hide the very thing the reader came for — but its figure
        # in the base is withheld rather than estimated 1:1, and `rate_is_fallback` beside it says
        # why: the base's own row needs no quote, every other row its own and the base's.
        in_base = None if measured is None else fx.to_base(measured, *conversion)
        per_euro = fx.base_ratio(code, fx.ECB_PIVOT, conversion.quotes, conversion.coin_prices)
        exposure.append(
            CurrencyExposure(
                base_currency=base,
                currency=code,
                balance=balance,
                balance_base=in_base,
                rate=Decimal(1) if per_euro is None else _rate(per_euro),
                rate_is_fallback=not account_balances.converts_to_base(code, *conversion),
            )
        )
    # An unconvertible row sorts last: it has no size to compare.
    exposure.sort(
        key=lambda e: (e.balance_base is not None, e.balance_base.amount if e.balance_base else 0),
        reverse=True,
    )
    return exposure


def _rate(per_euro: Fraction) -> Decimal:
    """Euros per unit as the decimal `RateNumber` sends: exact where it has an end (a quote of
    1.25 is 0.8), else to twenty-eight significant digits, more than a JSON number carries."""
    return Decimal(per_euro.numerator) / Decimal(per_euro.denominator)


@router.get(
    "/annual",
    response_model=AnnualReport,
    summary="Annual overview",
    description="Returns income/expenses per month and per category for the specified year.",
)
async def get_annual_report(
    year: int = Query(..., ge=2000, le=2100),
    db: AsyncSession = Depends(get_db),
) -> AnnualReport:
    """Annual overview: income/expenses per month + per category (F9)."""
    return await _build_annual_report(db, year)


async def _conversion(db: AsyncSession) -> Conversion:
    """The base, the quotes and the coin prices, read once (`exact_figures.conversion`)."""
    from app.services import exact_figures

    return await exact_figures.conversion(db)


async def _unconvertible(
    db: AsyncSession, conditions: list[ColumnElement[bool]], conversion: Conversion
) -> set[str]:
    """The currencies of the rows in `conditions` without a quote. A zero in one is zero, with
    nothing to convert: a JPY expense must not make the same year's income unmeasurable, so rows
    of zero are passed over, and the income and expense sums each take only their own side."""
    from app.services import account_balances

    codes = (
        await db.execute(
            select(Transaction.currency).where(*conditions, Transaction.amount != 0).distinct()
        )
    ).scalars()
    base = conversion[0]
    return {
        code
        for code in ((raw or base).upper() for raw in codes)
        if not account_balances.converts_to_base(code, *conversion)
    }


async def _build_annual_report(db: AsyncSession, year: int) -> AnnualReport:
    from app.services import exact_figures, money_agg

    eb_ids = await _eb_account_ids(db)
    own_ibans = await _own_ibans(db)
    excluded_cat_ids = await _cashflow_excluded_category_ids(db)
    cashflow_filters = _external_cashflow_filter(eb_ids, own_ibans, excluded_cat_ids)

    year_start = date(year, 1, 1)
    # NOT 31 DECEMBER: summing the whole calendar year put a booking dated ahead in this year's
    # totals, enough to turn its net from a surplus into a deficit. The rule lives in `month_bounds`
    # because the sweep that found it found twenty-two sites of the same shape (#904).
    year_end = elapsed_year_end(year, today_local())

    # Income/expenses per month in the installation's base, EXACT (#1849). THE YEAR IS FOLDED ONCE
    # (#1999): each currency's year total converted once, as its categories, the next year's
    # previous year and the KPI fold it, and spread over the twelve months, so they add up to it.
    conversion = await _conversion(db)
    year_rows = [
        Transaction.booking_date >= year_start,
        Transaction.booking_date <= year_end,
        *cashflow_filters,
    ]
    month_label = extract("month", Transaction.booking_date)
    income_by = await money_agg.grouped_in_base(
        db, month_label, Transaction.amount, [*year_rows, Transaction.amount > 0], *conversion,
        spread=True,
    )
    expenses_by = await money_agg.grouped_in_base(
        db,
        month_label,
        func.abs(Transaction.amount),
        [*year_rows, Transaction.amount < 0],
        *conversion,
        spread=True,
    )
    unconvertible = await _unconvertible(db, year_rows, conversion)

    # The totals are the twelve rows added; a month a missing quote withholds withholds the year.
    base = conversion[0]
    zero = exact_figures.add((), base)
    months: list[AnnualMonth] = []
    month_incomes: list[Money | None] = []
    month_expenses: list[Money | None] = []
    for mo in range(1, 13):
        inc = income_by.get(str(mo), zero)
        exp = expenses_by.get(str(mo), zero)
        month_incomes.append(inc)
        month_expenses.append(exp)
        months.append(
            AnnualMonth(month=mo, income=inc, expenses=exp, net=exact_figures.difference(inc, exp))
        )
    total_income = exact_figures.add(month_incomes, base)
    total_expenses = exact_figures.add(month_expenses, base)

    # Spending per category — FX-converted and split-aware (a split expense is attributed
    # to its parts' categories, not the whole amount to the parent). A category left out of the
    # totals is left out per part (#1707), by the sum and not on the parent row. The categories are
    # lines of one total, so it is spread over them and they add up to it (V8).
    cat_totals = await money_agg.category_totals_in_base(
        db,
        [
            Transaction.booking_date >= year_start,
            Transaction.booking_date <= year_end,
            Transaction.amount < 0,
            *_categories_per_part(cashflow_filters),
        ],
        *conversion,
        absolute=True,
        excluded_category_ids=excluded_cat_ids,
        spread=True,
    )
    cat_ids = [cid for cid in cat_totals if cid is not None]
    name_map: dict[str, str] = {}
    if cat_ids:
        name_map = dict((
                await db.execute(select(Category.id, Category.name).where(Category.id.in_(cat_ids)))
            ).all())
    def _name(cid: str | None) -> str:
        return (name_map.get(cid) if cid else None) or "Uncategorized"

    # A TIE IS BROKEN ON THE ID (#514): two subscriptions at one price is not an exotic case. On
    # the id and not the name, because `/dashboard/categories` breaks ties that way and the client
    # translates curated names (`categoryNames.<id>`), so "alphabetical" would differ between the
    # two surfaces. A total a missing quote withholds ranks after every measured one.
    categories = [
        AnnualCategory(category_id=cid, name=_name(cid), total=total)
        for cid, total in sorted(
            cat_totals.items(),
            key=lambda kv: (kv[1] is None, -(kv[1].amount if kv[1] else 0), kv[0] or ""),
        )
    ]

    # THE SAME SPAN OF THE YEAR BEFORE (#2825, RPT-2): while this year is still running its totals
    # stop at today, so the year before stops at the same day (28 February for a 29th) and the
    # comparison is never part of a year against a whole one.
    prev_through = None
    if year_end.year == year and year_end < date(year, 12, 31):
        prev_through = (
            date(year - 1, 2, 28)
            if (year_end.month, year_end.day) == (2, 29)
            else year_end.replace(year=year - 1)
        )
    prev_inc, prev_exp, prev_has_rows, prev_unconvertible = await _build_annual_totals(
        db, year - 1, list(cashflow_filters), conversion, through=prev_through
    )
    prev_net = exact_figures.difference(prev_inc, prev_exp)
    # R33: the window the year's totals were measured over — the months that hold rows. A ledger
    # that started in March is a March-to-December year, and the document says so.
    measured_months = sorted(
        int(mo)
        for mo in (await db.execute(select(month_label).where(*year_rows).distinct())).scalars()
    )

    return AnnualReport(
        base_currency=base,
        year=year,
        total_income=total_income,
        total_expenses=total_expenses,
        total_net=exact_figures.difference(total_income, total_expenses),
        months=months,
        categories=categories,
        # THREE STATES, AND ZERO IS ONE OF THE MEASURED ONES (#734): no rows → the figures are
        # absent and `prev_year_has_data` says so; rows → each figure is its sum, a real zero
        # included, and None where a currency has no quote, with the currency named below.
        prev_year_has_data=prev_has_rows,
        prev_year_income=prev_inc if prev_has_rows else None,
        prev_year_expenses=prev_exp if prev_has_rows else None,
        prev_year_net=prev_net if prev_has_rows else None,
        measured_from=measured_months[0] if measured_months else None,
        measured_to=measured_months[-1] if measured_months else None,
        unconvertible_currencies=sorted(unconvertible | prev_unconvertible),
    )


async def _build_annual_totals(
    db: AsyncSession,
    year: int,
    cashflow_filters: list[ColumnElement[bool]],
    conversion: Conversion,
    *,
    through: date | None = None,
) -> tuple[Money | None, Money | None, bool, set[str]]:
    """Returns (income, expenses, has_rows, unconvertible) in the base for a year: each currency's
    year total converted once (#1849); None where a currency has no quote.

    `has_rows` and the currencies a rate was missing for are what tell "absent" from "unmeasured"
    (#734): a year with no rows has no figures; a year with rows in a currency without a rate has
    figures that are withheld, and the document has to say which of the two it is looking at.
    `through` ends the year earlier: the same span as a year still running (#2825, RPT-2).
    """
    from app.services import money_agg

    year_start = date(year, 1, 1)
    # Same bound as the report above, and it has to be: this builds the TOTALS the document
    # prints, so a different end date here would make the totals disagree with their own months.
    year_end = elapsed_year_end(year, today_local())
    if through is not None:
        year_end = min(year_end, through)
    rows = [Transaction.booking_date >= year_start, Transaction.booking_date <= year_end, *cashflow_filters]
    has_rows = bool(await db.scalar(select(func.count()).select_from(Transaction).where(*rows)))
    inc = await money_agg.sum_amount_in_base(db, [*rows, Transaction.amount > 0], *conversion)
    exp = await money_agg.sum_amount_in_base(
        db, [*rows, Transaction.amount < 0], *conversion, absolute=True
    )
    return inc, exp, has_rows, await _unconvertible(db, rows, conversion)


@router.get(
    "/export/csv",
    summary="Export transactions as CSV",
    description="Download all transactions (or a date-filtered subset) as a CSV file.",
    responses={400: {"description": "Date range too large"}},
)
async def export_transactions_csv(
    from_date: date | None = Query(default=None),
    to_date: date | None = Query(default=None),
    account_id: str | None = Query(default=None),
    exclude_internal: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Export filtered transactions to CSV (M7)."""
    import csv
    import io

    from app.models.account import Account as _Account
    from app.services import fx
    from app.services.export_amounts import REPORTS_CSV_HEADER, amount_text
    from app.services.spreadsheet_text import as_text

    q = (
        select(Transaction, _Account.name.label("account_name"), _Account.iban.label("account_iban"))
        .join(_Account, _Account.id == Transaction.account_id)
        .order_by(Transaction.booking_date.desc(), Transaction.id)
    )
    q = q.where(Transaction.duplicate_of_id.is_(None))
    if from_date:
        q = q.where(Transaction.booking_date >= from_date)
    if to_date:
        q = q.where(Transaction.booking_date <= to_date)
    if account_id:
        q = q.where(Transaction.account_id == account_id)
    if exclude_internal:
        q = q.where(Transaction.is_internal_transfer.is_(False))

    q = q.limit(50_000)

    rows = (await db.execute(q)).all()

    # THE AMOUNT AS EXACT TEXT (#1850, ADR-0045 decision 3), from its minor-unit twin; every text
    # cell through `as_text` (#1961), so a bank's `=…` stays text in a spreadsheet.
    base = await fx.get_base_currency(db)
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(REPORTS_CSV_HEADER)
    for txn, acct_name, acct_iban in rows:
        writer.writerow([
            getattr(txn, "transaction_date", None) or txn.booking_date,
            txn.booking_date,
            amount_text(txn, "amount", txn.currency or base),
            txn.currency,
            as_text(txn.description),
            as_text(txn.counterparty_name),
            as_text(txn.counterparty_iban),
            as_text(txn.category_id),
            as_text(acct_name),
            as_text(acct_iban),
            "yes" if txn.is_internal_transfer else "no",
        ])

    csv_bytes = output.getvalue().encode("utf-8-sig")
    filename = f"transactions-{from_date or 'all'}-{to_date or 'all'}.csv"
    return Response(
        content=csv_bytes,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
