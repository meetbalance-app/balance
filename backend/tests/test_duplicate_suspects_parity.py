"""`duplicate_suspects` on the money twins: the screen's pairs as the float rules made them (#1849, #1811).

`duplicate_suspects` assembles the pairs the duplicates screen offers. Two of its own steps still
read the `Float` column after `same_booking` and `duplicate_pairs` moved onto the twins: the
stretches `probable_pairs` compares inside, split where two neighbours were not `same_amount`
(within half a cent), and the day-apart pairs (#1830), decided by the float duplicate band with
its allowance for binary noise (#1344). Both read the rows' `amount_minor` twins now (ADR-0045): a
stretch is one whole number of minor units, and the band is `within_duplicate_band_minor`, two
hundredths of the pair's one currency. So the screen, the merge guard and the pairs all decide in
whole minor units of one currency.

The table is seeded as rows, so every twin is the one #1847's triggers write, and each pair is
decided by the module and by its two float steps as they stood before (frozen here). On the cent
grid, and off it by 0.004 and 0.006, every decision is the same. The tests below name the ones that
are not, each where the float answer depended on the values rather than on the difference:
  * exactly half a cent apart, on the same twin: the float stretch split the two rows or kept them
    together by the binary noise of the subtraction, so `probable_match_similarity`, which compares the twins
    already, was asked of some such pairs and not of others;
  * two cents apart a day apart on an amount of 10,000.00 or more, where the subtraction's noise
    outgrew the allowance and the float band left the pair out (as `duplicate_pairs` measured);
  * a row without a twin (an amount past what one holds): no amount, so within no band.

Each test runs with EUR and with USD as the base (`base_currency`) where it seeds rows: a
transaction's twin is in its own currency, so no decision moves with the base.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.duplicate_suspects import (
    Candidate,
    _candidates,
    _pairs_within,
    a_day_apart_without_iban,
    probable_pairs,
)
from app.services.same_booking import Booking, same_currency

#: Any day: the rules compare two rows' days, never a day with today.
DAY = today_local()

#: Amounts on the cent grid (each with both signs): small, around the band, and large.
_ON_THE_GRID = ("0.01", "0.30", "2.50", "19.99", "49.97", "49.99", "100.00", "1234.56", "9999.99")
#: How far the second amount of a pair lies from the first, either way: whole cents around the
#: band's edge, and amounts off the grid by less than half a cent.
_STEPS = ("0", "0.01", "0.02", "0.03", "1.00", "0.004", "0.006", "0.026")
#: Off the grid by half a cent, and two cents and a bit: where the float band's edge and the twins'
#: whole cents part.
_HALF_A_CENT = ("0.005", "0.015", "0.025")
_TWO_CENTS_AND_A_BIT = ("0.024",)

Pair = tuple[str, str, str]


def _pairs(steps: Iterable[str], currencies: tuple[str, ...] = ("EUR", "USD")) -> list[Pair]:
    """(left, right, currency), as text: every grid amount, both signs, every step either way."""
    pairs: list[Pair] = []
    for text in _ON_THE_GRID:
        for left in (Decimal(text), -Decimal(text)):
            rights = {left + Decimal(step) * sign for step in steps for sign in (1, -1)}
            pairs += [(str(left), str(right), currency)
                      for right in sorted(rights) for currency in currencies]
    return pairs


def _twin(text: str, currency: str) -> int:
    """What the trigger stores for an amount written as `text`: its minor units, half away from zero."""
    places = {"JPY": 0, "KWD": 3}.get(currency, 2)
    return int(Decimal(text).scaleb(places).quantize(Decimal(1), rounding=ROUND_HALF_UP))


async def _seed(db: AsyncSession, pairs: list[Pair], *, a_day_apart: bool) -> list[Candidate]:
    """Each pair as two rows on one account, neither arriving with the other: an imported row and
    a synced one. Same day with a counterparty IBAN of the pair's own (the import's rule), or a day
    apart with no IBAN and a description of the pair's own (#1830). Only the amounts and the
    currencies tell a pair's rows apart, and no row is the same booking as another pair's."""
    db.add(Account(id="acc_suspects", iban="NL00SUSP0000018490", name="Current", balance=0.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db.flush()
    for n, (left, right, currency) in enumerate(pairs):
        for tid, text, day in ((f"imp_p{n:05d}", left, DAY - timedelta(days=a_day_apart)),
                               (f"p{n:05d}", right, DAY)):
            db.add(Transaction(
                id=tid, account_id="acc_suspects", booking_date=day, value_date=day,
                amount=float(text), currency=currency, counterparty_name="Bakery",
                counterparty_iban=None if a_day_apart else f"NL{n % 97:02d}TEST{n:010d}",
                description=f"Order {n}", is_internal_transfer=False, is_manual_override=False,
                created_at=datetime(2026, 1, 1, 9, 0),
            ))
    await db.flush()
    return await _candidates(db)


def _numbers(found: set[tuple[str, str]]) -> set[int]:
    """The pairs, by their number in the table."""
    numbers = set()
    for first, second in found:
        assert first == f"imp_{second}", (first, second)  # only a pair's own two rows match
        numbers.add(int(second[1:]))
    return numbers


# ── The two float steps as they stood before (#1849) ─────────────────────────────────────────────


def _float_probable_pairs(rows: Iterable[Candidate]) -> set[tuple[str, str]]:
    """`probable_pairs` with its stretches split on the float amount, within half a cent."""
    books: dict[str, list[Candidate]] = defaultdict(list)
    for row in rows:
        books[row.account_id].append(row)
    found: set[tuple[str, str]] = set()
    for book in books.values():
        book.sort(key=lambda row: (row.booking.amount, row.booking.booking_date, row.booking.key))
        stretch: list[Candidate] = []
        for row in book:
            if stretch and not abs(stretch[-1].booking.amount - row.booking.amount) < 0.005:
                found |= _pairs_within(stretch)
                stretch = []
            stretch.append(row)
        found |= _pairs_within(stretch)
    return found


def _float_a_day_apart(rows: Iterable[Candidate]) -> set[tuple[str, str]]:
    """`a_day_apart_without_iban` with the float duplicate band and its allowance (#1344)."""
    groups: dict[tuple[str, str, str], list[Candidate]] = defaultdict(list)
    for row in rows:
        booking = row.booking
        if booking.counterparty_iban is None and booking.counterparty_name and booking.description is not None:
            groups[(row.account_id, booking.counterparty_name, booking.description)].append(row)
    found: set[tuple[str, str]] = set()
    for group in groups.values():
        group.sort(key=lambda row: (row.booking.booking_date, row.booking.key))
        for index, a in enumerate(group):
            for b in group[index + 1 :]:
                gap = (b.booking.booking_date - a.booking.booking_date).days
                if gap > 1:
                    break
                if (
                    gap == 1
                    and same_currency(a.booking.currency, b.booking.currency)
                    and abs(a.booking.amount - b.booking.amount) <= 0.02 + 1e-9
                ):
                    first, second = sorted((a.booking.key, b.booking.key))
                    found.add((first, second))
    return found


# ── The tests ───────────────────────────────────────────────────────────────────────────────────


async def test_the_screens_pairs_on_the_grid_and_off_it_are_the_float_ones(
    db_session: AsyncSession, base_currency: str
) -> None:
    pairs = _pairs(_STEPS)
    # Yen have no decimals: a yen apart is another amount, and the band holds no whole yen.
    pairs += [(yen, str(Decimal(yen) + step), "JPY") for yen in ("1", "480", "-12000") for step in (0, 1, -1)]
    # Twenty fils is the band; a fils apart is another amount.
    pairs += [("12.345", right, "KWD") for right in ("12.345", "12.346", "12.349", "12.365", "12.366")]

    same_day = await _seed(db_session, pairs, a_day_apart=False)
    probable = _numbers(probable_pairs(same_day))
    assert probable == _numbers(_float_probable_pairs(same_day))
    # The same amount: the pairs 0 apart (36) and 0.004 apart (either way, both on one twin: 72),
    # three yen pairs and one fils pair. Every other step is another amount.
    assert len(pairs) == 9 * 2 * 15 * 2 + 9 + 5
    assert len(probable) == 36 + 72 + 3 + 1


async def test_a_day_apart_on_the_grid_and_off_it_every_pair_is_the_floats(
    db_session: AsyncSession, base_currency: str
) -> None:
    pairs = _pairs(_STEPS)
    pairs += [(yen, str(Decimal(yen) + step), "JPY") for yen in ("1", "480", "-12000") for step in (0, 1, -1)]
    pairs += [("12.345", right, "KWD") for right in ("12.345", "12.346", "12.349", "12.365", "12.366")]
    # Two cents apart at 10,000.00: the float difference is 0.020000000000436557, still inside the
    # allowance.
    pairs += [("10000.00", "10000.02", "EUR"), ("-10000.00", "-10000.02", "USD"), ("10000.00", "10000.03", "EUR")]

    day_apart = await _seed(db_session, pairs, a_day_apart=True)
    exact = _numbers(a_day_apart_without_iban(day_apart))
    assert exact == _numbers(_float_a_day_apart(day_apart))
    # Inside the band: 0, 0.004, 0.006, 0.01 and 0.02 either way (9 of 15 rights), the three yen
    # pairs 0 apart, the fils pairs 0, 1, 4 and 20 apart (21 is out), two of the three at 10,000.
    within = {n for n, (left, right, c) in enumerate(pairs)
              if abs(_twin(right, c) - _twin(left, c)) <= {"KWD": 20, "JPY": 0}.get(c, 2)}
    assert exact == within
    assert len(pairs) == 9 * 2 * 15 * 2 + 9 + 5 + 3
    assert len(exact) == 9 * 2 * 9 * 2 + 3 + 4 + 2


async def test_half_a_cent_apart_on_one_twin_is_one_stretch(
    db_session: AsyncSession, base_currency: str
) -> None:
    """10.005 is 10.01 to the cent and 9.995 is 10.00, so 10.00 and 9.995 are one amount. The float
    stretch kept such a pair together or split it by the subtraction's noise (`< 0.005` on a
    difference that is 0.005 give or take a bit), and `probable_match_similarity` was asked of the pairs it
    kept only. One stretch per twin asks it of all of them."""
    pairs = _pairs(_HALF_A_CENT)
    same_day = await _seed(db_session, pairs, a_day_apart=False)

    exact = _numbers(probable_pairs(same_day))
    floats = _numbers(_float_probable_pairs(same_day))
    one_twin = {n for n, (left, right, c) in enumerate(pairs) if _twin(left, c) == _twin(right, c)}
    assert exact == one_twin
    # What the float stretch made of the same pairs: fewer, short by the 12 its noise split.
    assert floats < exact
    assert (len(pairs), len(exact), len(exact - floats)) == (9 * 2 * 6 * 2, 36, 12)


async def test_off_the_grid_near_the_bands_edge_a_day_apart_is_decided_by_the_twins(
    db_session: AsyncSession, base_currency: str
) -> None:
    """Off the grid the float band answered on a difference near its edge, and its allowance is a
    billionth: 10.024 is 0.024 from 10.00 and out, though to the cent it is 10.02, two cents
    away. The twins are a whole number of cents apart, and two is inside."""
    pairs = _pairs((*_HALF_A_CENT, *_TWO_CENTS_AND_A_BIT))
    day_apart = await _seed(db_session, pairs, a_day_apart=True)

    exact = _numbers(a_day_apart_without_iban(day_apart))
    floats = _numbers(_float_a_day_apart(day_apart))
    inside = {n for n, (left, right, c) in enumerate(pairs) if abs(_twin(left, c) - _twin(right, c)) <= 2}
    assert exact == inside
    # Per step: (pairs, inside the band, inside now and out by the float, the other way round).
    # 0.025 is two cents apart where the half rounds toward the other amount (9.975 is 9.98).
    counts: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0, 0])
    for n, (left, right, _) in enumerate(pairs):
        tally = counts[str(abs(Decimal(right) - Decimal(left)))]
        tally[0] += 1
        tally[1] += n in exact
        tally[2] += n in exact - floats
        tally[3] += n in floats - exact
    assert counts == {"0.005": [72, 72, 0, 0], "0.015": [72, 72, 0, 0],
                      "0.024": [72, 72, 72, 0], "0.025": [72, 32, 32, 0]}


async def test_two_cents_apart_a_day_apart_on_millions_is_offered(
    db_session: AsyncSession, base_currency: str
) -> None:
    """8,569,300.71 - 8,569,300.69 is 0.020000001415610313 in binary, past the allowance of 1e-9,
    so the float band left a pair two cents apart out on millions (about 4 % of such pairs from
    10,000.00 to 10,000,000.00, as `test_duplicate_pairs_parity.py` measured). The twins are 2
    apart, inside; 3 apart is out. Twenty fils on millions of dinar likewise."""
    pairs = [("8569300.69", "8569300.71", "EUR"), ("-8569300.69", "-8569300.71", "USD"),
             ("8569300.69", "8569300.72", "EUR"), ("8569300.690", "8569300.710", "KWD")]
    day_apart = await _seed(db_session, pairs, a_day_apart=True)

    assert _numbers(a_day_apart_without_iban(day_apart)) == {0, 1, 3}
    assert _numbers(_float_a_day_apart(day_apart)) == set()


def _candidate(key: str, amount: float, minor: int | None, currency: str, *, day_offset: int = 0) -> Candidate:
    return Candidate(
        booking=Booking(key=key, booking_date=DAY + timedelta(days=day_offset), amount=amount,
                        currency=currency, counterparty_name="Bakery", counterparty_iban=None,
                        description="Order", amount_minor=minor),
        account_id="acc", import_run_id=None, created_at=None,
    )


def test_a_row_without_a_twin_is_no_amount() -> None:
    """A row whose twin is None (no trigger could write one, and its currency is no ISO 4217 code
    to read one from the float) is no amount: it stands in a stretch of its own, after the others,
    and within no band, where the float band compared its two floats."""
    rows = [_candidate("imp_x", 1.5, None, "euro", day_offset=-1), _candidate("y", 1.5, None, "euro"),
            _candidate("imp_a", -1.5, -150, "EUR", day_offset=-1), _candidate("b", -1.5, -150, "EUR")]
    assert [row.booking.amount_minor for row in rows] == [None, None, -150, -150]

    assert probable_pairs(rows) == {("b", "imp_a")}
    assert a_day_apart_without_iban(rows) == {("b", "imp_a")}
    assert _float_a_day_apart(rows) == {("b", "imp_a"), ("imp_x", "y")}
