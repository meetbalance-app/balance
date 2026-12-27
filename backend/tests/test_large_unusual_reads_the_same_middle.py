"""The unusual-expense insight takes the same median and MAD without sorting fractions (#2696).

`insights._large_unusual` built its baseline from `statistics.median` over `Fraction`s of every
expense of 120 days, twice (the median, then the MAD around it): on an invented 5-year ledger about a
third of the insight's own time. It now sorts the whole minor units and takes the middle exactly
(`_middle`), and the distances doubled, which are whole numbers because the median is a whole number
or a half. A row already in the base is read as it is, where `fx.to_base` divided it by one.

THE PROBE: any list of sizes, odd and even, with repeats and zeros, gives the median and the MAD
`statistics.median` gave, as fractions, equal; and a row in the base reads as `fx.to_base` read it.
"""

from __future__ import annotations

from fractions import Fraction
from statistics import median

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import from_minor
from app.services import fx
from app.services.insights import _middle, _rows_in_base
from tests.conftest import BaseCurrency

SIZES = st.lists(st.integers(min_value=0, max_value=10**9), min_size=1, max_size=80)


@settings(max_examples=400, deadline=None)
@given(sizes=SIZES)
def test_the_middle_is_the_median_of_the_fractions(sizes: list[int]) -> None:
    vals = [Fraction(v) for v in sizes]
    med = median(vals)
    assert _middle(sorted(sizes)) == med
    twice = int(2 * med)
    assert 2 * med == twice, "a median of whole numbers is a whole number or a half"
    before = median([abs(v - med) for v in vals]) or (med / 2)
    after = _middle(sorted(abs(2 * v - twice) for v in sizes)) / 2 or (med / 2)
    assert after == before
    assert isinstance(after, Fraction)


def test_the_middle_of_two_is_their_half() -> None:
    assert _middle([3, 4]) == Fraction(7, 2)
    assert _middle([5]) == Fraction(5)


@pytest.mark.asyncio
async def test_a_row_in_the_base_reads_as_to_base_read_it(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    read = await _rows_in_base(db_session)
    base = base_currency.code
    quotes, coins = await fx.load_quotes(db_session), await fx.load_coin_prices(db_session)
    for minor in (-123456, -1, 0, 7, 99999999):
        for written in (base, base.lower()):
            assert read(minor, written) == fx.to_base(from_minor(minor, base), base, quotes, coins)
    assert read(None, base) is None
    assert read(5, None) is None
    assert read(5, "XYZW") is None
