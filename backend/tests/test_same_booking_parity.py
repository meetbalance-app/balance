"""`same_booking` on the money twins: the exact decisions agree with the float ones (#1849, #1811).

`same_booking` is the one answer to "is this the same booking" that the import, the sync and the
duplicates screen ask (#1455), and it picks the booking that replaces a pending row (#1606). Its
amount checks were float tolerances (ADR-0003): the same amount within half a cent, the duplicate
band with its allowance for binary noise (#1344), and the amount as a two-decimal string for the
pairing's lookup key. They compare the rows' `amount_minor` twins now (ADR-0045): whole minor units
of each row's currency, as integers. The tolerances that are not money stay: the drift share (a
fifth of the pending amount), the windows (days) and the name similarity.

The table below is seeded as rows, so every twin is the one #1847's triggers write, and each pair is
decided twice: by the float rule as it stood before #1849 (frozen here) and by the module. On the
table (amounts on the cent grid a whole number of cents apart, and amounts 0.004 and 0.006 off
the grid) every decision is the same. Where the float answer depended on the values rather than on
the difference, the exact answer is the rule itself, and the tests below name those cases:
  * exactly half a cent off the grid: the twin is the amount to the cent, a half away from zero,
    and the float said "the same" or not by the binary noise of the subtraction (28 of 72 pairs
    the other way);
  * a drift of exactly a fifth of the pending amount: inside the share by its `<=`, where the float
    put about a third of such pairs outside (measured on 400,000 pairs: 136,331);
  * a currency of three decimals: the same amount is the same fils, where half a cent was five.

Each test runs with EUR and with USD as the base (`base_currency`): a transaction's twin is in its
own currency, so no decision moves with the base.
"""
from __future__ import annotations

from collections.abc import Iterator
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.same_booking import (
    Booking,
    pair_arrivals,
    probable_match_similarity,
    replacement_drift,
    same_amount_minor,
    same_currency,
)

#: Any day: the rules compare two rows' days, never a day with today.
DAY = today_local()
IBAN = "NL91ABNA0417164300"

#: Amounts on the cent grid (each with both signs): small, around the band, and large.
_ON_THE_GRID = ("0.01", "0.30", "2.50", "19.99", "49.97", "49.99", "100.00", "1234.56", "9999.99")
#: How far the second amount of a pair lies from the first, either way.
_WHOLE_CENTS = ("0", "0.01", "0.02", "0.03", "1.00")
_OFF_THE_GRID = ("0.004", "0.006")
_HALF_A_CENT = "0.005"

Pair = tuple[str, str, str, str]


def _pairs(steps: tuple[str, ...], currencies: tuple[str, ...] = ("EUR", "USD")) -> Iterator[Pair]:
    """(left, right, left currency, right currency), as text: every grid amount, both signs, every
    step either way, in each currency."""
    for text in _ON_THE_GRID:
        for left in (Decimal(text), -Decimal(text)):
            for step in steps:
                for right in {left + Decimal(step), left - Decimal(step)}:
                    for currency in currencies:
                        yield str(left), str(right), currency, currency


def _twin(text: str, currency: str) -> int:
    """What the trigger stores for an amount written as `text`: its minor units, half away from zero."""
    places = {"JPY": 0, "KWD": 3}.get(currency, 2)
    return int(Decimal(text).scaleb(places).quantize(Decimal(1), rounding=ROUND_HALF_UP))


async def _seed(db: AsyncSession, pairs: list[Pair]) -> list[tuple[Booking, Booking]]:
    """Each pair as two rows on one account, one day, one counterparty: only the amounts and the
    currencies tell them apart. Read back as `Booking`s, each with the twin the trigger wrote."""
    db.add(Account(id="acc_parity", iban="NL00PRTY0000018490", name="Current", balance=0.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db.flush()
    for n, (left, right, left_currency, right_currency) in enumerate(pairs):
        for side, text, currency in (("a", left, left_currency), ("b", right, right_currency)):
            db.add(Transaction(
                id=f"imp_p{n:05d}{side}", account_id="acc_parity", booking_date=DAY, value_date=DAY,
                amount=float(text), currency=currency, counterparty_name="Bakery",
                counterparty_iban=IBAN, description=f"Order {n}", is_internal_transfer=False,
                is_manual_override=False,
            ))
    await db.flush()
    rows = await db.execute(
        select(Transaction.id, Transaction.booking_date, Transaction.amount, Transaction.amount_minor,
               Transaction.currency, Transaction.counterparty_name, Transaction.counterparty_iban,
               Transaction.description).where(Transaction.account_id == "acc_parity")
    )
    by_id = {row.id: Booking.of(row) for row in rows.all()}
    return [(by_id[f"imp_p{n:05d}a"], by_id[f"imp_p{n:05d}b"]) for n in range(len(pairs))]


# ── The float rules as they stood before #1849 ──────────────────────────────────────────────────


def _float_same_amount(a: Booking, b: Booking) -> bool:
    """`probable_match_similarity`'s amount check as it was: one currency, within half a cent."""
    return same_currency(a.currency, b.currency) and abs(a.amount - b.amount) < 0.005


def _float_paired(a: Booking, b: Booking) -> bool:
    """`pair_arrivals` of one arrival and one candidate: one bucket (the currency and the amount as
    a two-decimal string), then the amount check."""
    def bucket(booking: Booking) -> tuple[str, str]:
        return ((booking.currency or "EUR").strip().upper(), f"{booking.amount:.2f}")

    return bucket(a) == bucket(b) and _float_same_amount(a, b)


def _float_replaces(booking: Booking, pending: Booking) -> bool:
    """`_settle_pending`'s amount checks: one currency, one direction, the duplicate band with its
    allowance (#1344) or a drift of at most a fifth of the pending amount."""
    drift = abs(booking.amount - pending.amount)
    return (
        same_currency(booking.currency, pending.currency)
        and booking.amount * pending.amount > 0
        and (drift <= 0.02 + 1e-9 or drift <= 0.2 * abs(pending.amount))
    )


def _exact_same(a: Booking, b: Booking) -> bool:
    return probable_match_similarity(a, b) is not None


def _exact_paired(a: Booking, b: Booking) -> bool:
    return bool(pair_arrivals([a], [b]))


# ── The tests ───────────────────────────────────────────────────────────────────────────────────


async def test_on_the_grid_and_off_it_by_less_than_half_a_cent_every_decision_is_the_floats(
    db_session: AsyncSession, base_currency: str
) -> None:
    pairs = [*_pairs(_WHOLE_CENTS), *_pairs(_OFF_THE_GRID)]
    # Two currencies, the same figure: never the same money, on either side.
    pairs += [(text, text, "EUR", "USD") for text in _ON_THE_GRID]
    # Yen have no decimals; a yen apart is another amount.
    pairs += [(yen, str(Decimal(yen) + step), "JPY", "JPY")
              for yen in ("1", "250", "12000", "-480") for step in (0, 1, -1)]
    bookings = await _seed(db_session, pairs)
    # The float noise of 0.1 + 0.2 against the 0.30 a statement writes.
    noise = Booking(key="noise", booking_date=DAY, amount=0.1 + 0.2, currency="EUR",
                    counterparty_name="Bakery", counterparty_iban=IBAN, description=None)
    bookings.append((noise, Booking.of(_RowLike("grid", 0.30, 30, "EUR"))))

    same = paired = 0
    for (a, b), pair in zip(bookings, [*pairs, ("0.1+0.2", "0.30", "EUR", "EUR")], strict=True):
        assert _exact_same(a, b) == _float_same_amount(a, b), pair
        assert _exact_paired(a, b) == _float_paired(a, b), pair
        assert _exact_same(b, a) == _exact_same(a, b), pair
        same += _exact_same(a, b)
        paired += _exact_paired(a, b)

    # Both answers occur, so the loop cannot pass by deciding one way throughout: the same amount
    # is the pairs 0 apart (36), 0.004 apart (72), the yen 0 apart (4) and the noise (1).
    assert len(bookings) == 490
    assert same == paired == 36 + 72 + 4 + 1


async def test_half_a_cent_off_the_grid_is_decided_by_the_twin(
    db_session: AsyncSession, base_currency: str
) -> None:
    """The twin is the amount to the cent, a half away from zero, so 10.005 is 10.01 and 9.995 is
    10.00. The float answer was the binary noise of the subtraction, not the difference."""
    pairs = list(_pairs((_HALF_A_CENT,)))
    bookings = await _seed(db_session, pairs)

    float_otherwise = 0
    for (a, b), (left, right, currency, _) in zip(bookings, pairs, strict=True):
        twins_equal = _twin(left, currency) == _twin(right, currency)
        assert a.amount_minor == _twin(left, currency) and b.amount_minor == _twin(right, currency)
        assert _exact_same(a, b) == twins_equal, (left, right)
        assert _exact_paired(a, b) == twins_equal, (left, right)
        float_otherwise += _float_same_amount(a, b) != twins_equal

    assert len(pairs) == 72
    # What the float made of the same pairs: counted, because it is why the rule changed.
    assert float_otherwise == 28


async def test_a_currency_of_three_decimals_is_the_same_to_the_fils(db_session: AsyncSession) -> None:
    """Half a cent is five fils: the float called KWD 12.345 and 12.349 the same amount."""
    pairs = [("12.345", right, "KWD", "KWD") for right in ("12.345", "12.346", "12.349", "12.355")]
    bookings = await _seed(db_session, pairs)

    assert [_exact_same(a, b) for a, b in bookings] == [True, False, False, False]
    assert [_float_same_amount(a, b) for a, b in bookings] == [True, True, True, False]


async def test_a_pending_row_is_replaced_as_the_float_rule_replaced_it(
    db_session: AsyncSession, base_currency: str
) -> None:
    """Pending amounts on the grid, bookings that drift by whole cents around the band and by a
    tenth, nearly a fifth, a little over a fifth and a half of the pending amount, both ways, and a
    booking in the other direction: the same answer, and the drift is the exact difference."""
    pairs: list[Pair] = []
    for text in _ON_THE_GRID:
        for pending in (Decimal(text), -Decimal(text)):
            bookings = {pending + Decimal(step) * sign for step in _WHOLE_CENTS for sign in (1, -1)}
            for share in ("0.10", "0.19", "0.21", "0.50"):
                for sign in (1, -1):
                    moved = pending * (1 + sign * Decimal(share))
                    bookings.add(moved.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
            bookings.add(-pending)
            # A drift of exactly a fifth is the next test's.
            pairs += [(str(pending), str(booking), "EUR", "EUR") for booking in sorted(bookings)
                      if abs(booking - pending) * 5 != abs(pending)]
    pairs += [(text, text, "EUR", "USD") for text in _ON_THE_GRID]
    seeded = await _seed(db_session, pairs)

    replaced = 0
    for (pending, booking), pair in zip(seeded, pairs, strict=True):
        drift = replacement_drift(booking, pending)
        assert (drift is not None) == _float_replaces(booking, pending), pair
        if drift is not None:
            assert drift == abs(_twin(pair[1], "EUR") - _twin(pair[0], "EUR")), pair
            replaced += 1
    assert len(pairs) == 303
    assert replaced == 198


async def test_a_drift_of_exactly_a_fifth_is_inside_the_share(db_session: AsyncSession) -> None:
    """A tip of exactly 20 % on 0.35 is 0.07. On floats 0.42 - 0.35 is a hair more than 0.2 * 0.35,
    so the booking did not replace its pending row; the share's `<=` says it does."""
    pairs = [("0.35", "0.42", "EUR", "EUR"), ("50.00", "60.00", "USD", "USD"),
             ("-0.45", "-0.36", "EUR", "EUR")]
    seeded = await _seed(db_session, pairs)

    assert [replacement_drift(booking, pending) for pending, booking in seeded] == [7, 1000, 9]
    assert [_float_replaces(booking, pending) for pending, booking in seeded] == [False, True, False]


def test_the_same_amount_is_one_integer_and_none_is_no_amount() -> None:
    assert same_amount_minor(1050, 1050)
    assert not same_amount_minor(1050, 1051)
    assert not same_amount_minor(None, None)
    assert not same_amount_minor(None, 0)


def test_a_line_not_written_yet_carries_the_twin_its_float_will_get() -> None:
    """A statement line's `Booking` has no stored twin: it gets the one the trigger will write."""
    def line(amount: float, currency: str | None) -> int | None:
        return Booking(key="l", booking_date=DAY, amount=amount, currency=currency,
                       counterparty_name=None, counterparty_iban=None, description=None).amount_minor

    assert line(12.34, "EUR") == 1234
    assert line(0.1 + 0.2, "EUR") == 30
    assert line(-2.675, "USD") == -268
    assert line(10.005, "EUR") == 1001
    assert line(5000.0, "JPY") == 5000
    assert line(12.345, "KWD") == 12345
    assert line(12.34, None) == 1234
    assert line(float("inf"), "EUR") is None
    assert line(12.34, "euro") is None


class _RowLike:
    """A result row as `Booking.of` reads one, for a booking built without the database."""

    def __init__(self, key: str, amount: float, minor: int | None, currency: str) -> None:
        self.id = key
        self.booking_date = DAY
        self.amount = amount
        self.amount_minor = minor
        self.currency = currency
        self.counterparty_name = "Bakery"
        self.counterparty_iban = IBAN
        self.description = None
