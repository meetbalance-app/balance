"""Easter Sunday, which places the two ECB closing days that move — issue #1652.

`fx._easter_sunday` dates Good Friday and Easter Monday, the two TARGET closing days whose date
changes every year, and through them whether a stored rate has missed a publication (#1626). The
stale-rate tests reach it in 2026 and 2027 only, and the counted mutation run of 26 September 2026
left 17 of its mutants alive: a changed term that still gives the right Easter in those two years
and a wrong one in others.

Two tests, each catching what the other cannot. Every Gregorian year from 1583 to 4099 has its
Easter on a Sunday from 22 March to 25 April, the frame any computus must stay in: that catches a
changed weekday term, the April correction pushed the wrong way or a day too far, and a divisor in
that correction that first sends Easter past 25 April in 3192. A table of the dates the Easter
tables give catches the rest: the terms that still land on a Sunday inside the frame, only not on
the right one.

Two of the 17 change nothing the function returns, so no test here reads them:
  * `- 15` for `+ 15` in `h`: the two are the same remainder modulo 30;
  * `(b + 9) // 25` for `(b + 8) // 25` in `f`: they differ only when `b` is 25n + 16, and then
    `g`, the one place `f` is read, is 8n + 5 either way.
"""
from __future__ import annotations

from datetime import date

import pytest

from app.services import fx


@pytest.mark.parametrize(
    ("year", "easter"),
    [
        (1734, date(1734, 4, 25)),  # 25 April, the latest there is; the 1700s, where f first counts
        (1818, date(1818, 3, 22)),  # 22 March, the earliest there is
        (1886, date(1886, 4, 25)),  # 25 April, which the April correction leaves alone
        (1943, date(1943, 4, 25)),
        (1954, date(1954, 4, 18)),  # the April correction: 25 April becomes 18 April
        (1981, date(1981, 4, 19)),  # and 26 April becomes 19 April
        (2000, date(2000, 4, 23)),
        (2001, date(2001, 4, 15)),
        (2008, date(2008, 3, 23)),
        (2011, date(2011, 4, 24)),
        (2019, date(2019, 4, 21)),
        (2021, date(2021, 4, 4)),
        (2024, date(2024, 3, 31)),
        (2025, date(2025, 4, 20)),
        (2038, date(2038, 4, 25)),  # the next 25 April
        (2049, date(2049, 4, 18)),  # the April correction, twice this century
        (2076, date(2076, 4, 19)),
        (2100, date(2100, 3, 28)),  # a century year that is no leap year
        (2285, date(2285, 3, 22)),  # the next 22 March
    ],
)
def test_easter_sunday_is_the_date_the_tables_give(year: int, easter: date) -> None:
    assert fx._easter_sunday(year) == easter


def test_every_gregorian_easter_is_a_sunday_from_22_march_to_25_april() -> None:
    """From 1583, the first whole Gregorian year, to 4099."""
    outside = []
    for year in range(1583, 4100):
        easter = fx._easter_sunday(year)
        if easter.weekday() != 6 or not date(year, 3, 22) <= easter <= date(year, 4, 25):
            outside.append(year)

    assert outside == []
