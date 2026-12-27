"""Trips abroad, recognised without AI from card payments (the Insights page, the designer's brief
of 25 September 2026, §5).

EIGHT OR MORE PAYMENTS OUTSIDE THE HOME COUNTRY WITHIN 21 DAYS ARE A TRIP. The country is the one a
bank writes on a card payment abroad ("… | CITY, Land: ESP"), read by the question screen's own
parser against the installation's country (`questions._location`, `questions.home_country_codes`). The question
screen's trip rule stays as it is: five payments no more than three days apart offers a LABEL,
where this names a month on the page, and the two answer different questions.

A bank that writes no country gives no trip. The brief allows that, and nothing here guesses from a
currency or a city. A trip is counted per country, so a tour through two countries is two stays,
each of which may fall under eight.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.transaction import Transaction
from app.services.questions import _location, home_country_codes

TRIP_MIN_PAYMENTS = 8
TRIP_WINDOW_DAYS = 21

#: ISO alpha-3 → alpha-2, because the browser names a country from alpha-2: the countries a Dutch
#: card is most often used in and every euro country, the list the question screen's `countryName`
#: carries. A code outside it leaves `country2` null and is shown as the bank wrote it.
ALPHA3_TO_ALPHA2: dict[str, str] = {
    "ARE": "AE", "AUS": "AU", "AUT": "AT", "BEL": "BE", "BGR": "BG", "CAN": "CA", "CHE": "CH",
    "CYP": "CY", "CZE": "CZ", "DEU": "DE", "DNK": "DK", "ESP": "ES", "EST": "EE", "FIN": "FI",
    "FRA": "FR", "GBR": "GB", "GRC": "GR", "HRV": "HR", "HUN": "HU", "IRL": "IE", "ISL": "IS",
    "ITA": "IT", "JPN": "JP", "LTU": "LT", "LUX": "LU", "LVA": "LV", "MAR": "MA", "MEX": "MX",
    "MLT": "MT", "NOR": "NO", "POL": "PL", "PRT": "PT", "ROU": "RO", "SVK": "SK", "SVN": "SI",
    "SWE": "SE", "THA": "TH", "TUR": "TR", "USA": "US",
}


def _trip(country: str, payments: list[tuple[date, str | None]]) -> dict[str, Any]:
    start, end = payments[0][0], payments[-1][0]
    return {
        "country3": country,
        # A bank that writes two letters has written the alpha-2 already.
        "country2": ALPHA3_TO_ALPHA2.get(country) or (country if len(country) == 2 else None),
        "start": start.isoformat(),
        "end": end.isoformat(),
        "days": (end - start).days + 1,
        "payments": len(payments),
        "category_ids": sorted({category_id for _, category_id in payments if category_id}),
    }


def detect_trips(payments: Iterable[tuple[date, str | None, str | None]]) -> list[dict[str, Any]]:
    """Every trip among ``payments`` — (booking day, counterparty name, category id) of money
    out — oldest first.

    Per country, a window of 21 days (a payment's day and the twenty after it) that holds at least
    eight payments is a trip, and the windows of one country that share a payment are one trip,
    from its first payment to its last."""
    by_country: dict[str, list[tuple[date, str | None]]] = defaultdict(list)
    for booked, name, category_id in payments:
        where = _location(name)
        if where is None or where[1] in home_country_codes():
            continue
        by_country[where[1]].append((booked, category_id))
    trips: list[dict[str, Any]] = []
    for country, rows in by_country.items():
        rows.sort(key=lambda row: row[0])
        merged: tuple[int, int] | None = None  # first and last index of the trip being built
        last = 0
        for first in range(len(rows)):
            last = max(last, first)
            while (
                last + 1 < len(rows)
                and (rows[last + 1][0] - rows[first][0]).days < TRIP_WINDOW_DAYS
            ):
                last += 1
            if last - first + 1 < TRIP_MIN_PAYMENTS:
                continue
            if merged is not None and first <= merged[1]:
                merged = (merged[0], last)
                continue
            if merged is not None:
                trips.append(_trip(country, rows[merged[0] : merged[1] + 1]))
            merged = (first, last)
        if merged is not None:
            trips.append(_trip(country, rows[merged[0] : merged[1] + 1]))
    trips.sort(key=lambda trip: (trip["start"], trip["country3"]))
    return trips


async def trips_between(db: AsyncSession, first: date, last: date) -> list[dict[str, Any]]:
    """The trips among the card payments abroad booked from ``first`` through ``last``: money out,
    not a duplicate, not an internal transfer, not on an account the reader hid (#1621). A row the
    reader already tagged still counts — a trip they labelled is still a trip."""
    rows = (
        await db.execute(
            select(
                Transaction.booking_date, Transaction.counterparty_name, Transaction.category_id
            ).where(
                Transaction.duplicate_of_id.is_(None),
                Transaction.is_internal_transfer.is_(False),
                Account.booking_counts_in_totals(),
                Transaction.amount < 0,
                Transaction.counterparty_name.like("%Land:%"),
                Transaction.booking_date >= first,
                Transaction.booking_date <= last,
            )
        )
    ).all()
    return detect_trips((booked, name, category_id) for booked, name, category_id in rows)
