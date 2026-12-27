"""#1904 — a receipt's date such as 10/09/2026 is read in the installation's order, not day first.

WHAT WAS WRONG. `receipt_parser.extract_date_candidates` read two numbers and a year day first
only. On an American installation a receipt dated `10/09/2026` became 10 September instead of
9 October, and `09/25/2026` was no date at all. #1831 fixed this for CSV through
`region.date_order`; receipts did not follow it.

WHAT HOLDS NOW, as the issue decided: a date that reads both ways takes the installation's order
(`region.date_order`; day first in a country that writes the year first, which says nothing of it,
as every receipt was read before). A date that does not exist in that order is read day first, the
old reading, and never in a third way: on a day-first installation the parser reads exactly what it
read before. Unlike a CSV's date column, a receipt is free text, so its other numbers never vote on
the order: an article number such as 05-40-12 once turned a Dutch receipt's 10-09-2026 into
9 October, and 12-25-26 became a Christmas date that `max()` then chose. A dotted date (25.09.2026,
the German and Nordic way) is read too, under the same rule; a dotted number in a longer chain,
such as a French phone number, is no date.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import date

import pytest

from app.core.config import apply_db_overrides
from app.services.receipt_parser import extract_date_candidates, parse_receipt_text

Choose = Callable[[str], None]


@pytest.fixture
def installation_in() -> Iterator[Choose]:
    def choose(code: str) -> None:
        apply_db_overrides({"INSTALLATION_COUNTRY": code})

    yield choose
    apply_db_overrides({})


def test_an_american_installation_reads_10_09_as_9_october(installation_in: Choose) -> None:
    installation_in("US")
    assert extract_date_candidates("Date: 10/09/2026") == [date(2026, 10, 9)]
    assert parse_receipt_text("TOTAL $12.50\n10/09/2026").date == date(2026, 10, 9)


def test_a_dutch_installation_reads_10_09_as_10_september(installation_in: Choose) -> None:
    installation_in("NL")
    assert extract_date_candidates("Datum: 10/09/2026") == [date(2026, 9, 10)]
    assert parse_receipt_text("TOTAAL € 12,50\n10-09-2026").date == date(2026, 9, 10)


def test_an_american_installation_reads_09_25_as_25_september(installation_in: Choose) -> None:
    installation_in("US")
    assert extract_date_candidates("Date: 09/25/2026") == [date(2026, 9, 25)]
    assert extract_date_candidates("09/25/26") == [date(2026, 9, 25)]


def test_a_date_that_does_not_exist_in_the_order_is_read_day_first_as_before(
    installation_in: Choose,
) -> None:
    # A European receipt on an American installation keeps the date the old reading gave it.
    installation_in("US")
    assert extract_date_candidates("Datum: 25/09/2026") == [date(2026, 9, 25)]
    # A Dutch installation reads day first, as before: 09/25/2026 is no date there, and the parser
    # invents no reading neither the installation's order nor the old one gives.
    installation_in("NL")
    assert extract_date_candidates("Date: 09/25/2026") == []


def test_a_two_way_date_takes_the_installations_order_whatever_else_the_receipt_shows(
    installation_in: Choose,
) -> None:
    # The issue's rule: day and month both 12 or less, so the installation decides — a 25/09
    # elsewhere on the receipt does not.
    installation_in("US")
    assert extract_date_candidates("Sold 25/09/2026\nPrinted 10/09/2026") == [
        date(2026, 9, 25),
        date(2026, 10, 9),
    ]


def test_a_number_shaped_like_a_date_does_not_move_the_real_one(installation_in: Choose) -> None:
    # An article number is no date in either order (40 is no day and no month), and once read the
    # whole receipt month first; 12-25-26 is no date day first, and once became 25 December 2026,
    # which `max()` then chose over the receipt's own date.
    installation_in("NL")
    assert parse_receipt_text("TOTAAL 12,50\nDatum 10-09-2026\nArt.nr 05-40-12").date == date(
        2026, 9, 10
    )
    assert parse_receipt_text("TOTAAL 12,50\nDatum 10-09-2026\nArt 12-25-26").date == date(
        2026, 9, 10
    )


def test_a_dotted_date_is_read(installation_in: Choose) -> None:
    # The German and Nordic way of writing a date; the landing promises a receipt's date in German.
    installation_in("DE")
    assert extract_date_candidates("Datum: 25.09.2026 14:31") == [date(2026, 9, 25)]
    assert extract_date_candidates("25.09.26") == [date(2026, 9, 25)]
    assert extract_date_candidates("Datum 10.09.2026.") == [date(2026, 9, 10)]
    # A dotted number in a longer chain is no date: a French phone number, a grouped amount.
    assert extract_date_candidates("Tel. 01.42.68.53.00") == []
    assert extract_date_candidates("TOTAL 1.234.567,89") == []


def test_a_year_first_country_reads_a_two_way_date_day_first_as_before(
    installation_in: Choose,
) -> None:
    # Japan writes the year first: the country says nothing, and a receipt has no one to ask.
    installation_in("JP")
    assert extract_date_candidates("10/09/2026") == [date(2026, 9, 10)]
    assert extract_date_candidates("2026-10-09") == [date(2026, 10, 9)]
