"""`duplicate_pairs` on the money twins: the band decides as the float band did (#1849, #1811).

`duplicate_pairs.same_movement` is the duplicates rule the screen, the import's count and the repair
of a statement imported twice share. Its amount check was the duplicate band on the `Float` column,
two cents with an allowance for binary noise (#1344). It compares the rows' `amount_minor` twins now
(ADR-0045): the band is two hundredths of the pair's one currency, a whole number of its minor units
(`duplicate_band_minor`: 2 cents, 20 fils, 0 yen), so the edge needs no allowance. The float
`within_duplicate_band` had no caller left and is gone (#1849); it is frozen here as it ran, and
`within_duplicate_band_minor` is held to it.

The table is seeded as rows, so every twin is the one #1847's triggers write, and each pair is
decided by the float band as it stood before #1849 (frozen here, in SQL as it ran) and by the module.
On the table (amounts up to 9,999.99 on the cent grid, and amounts 0.004, 0.005 and 0.006 off it)
every decision is the same. One case is not, and the last test names it: two cents apart on an
amount of millions, where the subtraction's binary noise outgrew the allowance and the float band
left the pair out (measured on 200,000 random pairs two cents apart in each range: none below
10,000.00; 7,752, about 4 %, from 10,000.00 to 10,000,000.00).

Each test runs with EUR and with USD as the base (`base_currency`): a transaction's twin is in its
own currency, so no decision moves with the base.
"""
from __future__ import annotations

from decimal import Decimal

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.transaction import Transaction
from app.services.duplicate_pairs import (
    duplicate_band_minor,
    same_movement,
    same_movement_halves,
    within_duplicate_band_minor,
)

#: Any day: the rules compare two rows' days, never a day with today.
DAY = today_local()

#: Amounts on the cent grid (each with both signs): small, around the band, and large.
_ON_THE_GRID = ("0.01", "0.30", "2.50", "19.99", "49.97", "49.99", "100.00", "1234.56", "9999.99")
#: How far the second amount of a pair lies from the first, either way: whole cents around the
#: band's edge, and the half-cent steps.
_STEPS = ("0", "0.01", "0.02", "0.03", "1.00", "0.004", "0.005", "0.006")

Pair = tuple[str, str, str, str]


def within_duplicate_band(a: float, b: float) -> bool:
    """The float band as `duplicate_pairs` held it until #1849: two cents and an allowance (#1344)."""
    return abs(a - b) <= 2 / 100 + 1e-9


def _table() -> list[Pair]:
    pairs: list[Pair] = []
    for text in _ON_THE_GRID:
        for left in (Decimal(text), -Decimal(text)):
            rights = {left + Decimal(step) * sign for step in _STEPS for sign in (1, -1)}
            pairs += [(str(left), str(right), currency, currency)
                      for right in sorted(rights) for currency in ("EUR", "USD")]
    # Two currencies, the same figure: never the same money.
    pairs += [(text, text, "EUR", "USD") for text in _ON_THE_GRID]
    # Yen have no decimals and the band holds no whole yen; the band holds twenty fils.
    pairs += [("480", "480", "JPY", "JPY"), ("480", "481", "JPY", "JPY")]
    pairs += [("12.345", "12.365", "KWD", "KWD"), ("12.345", "12.366", "KWD", "KWD")]
    return pairs


async def _seed(db: AsyncSession, pairs: list[Pair]) -> None:
    """Each pair as two rows on one account, one day, one IBAN and one description of its own, so
    only the amounts and the currencies decide, and no row is the same movement as another pair's."""
    db.add(Account(id="acc_band", iban="NL00BAND0000018490", name="Current", balance=0.0,
                   currency="EUR", is_active=True, is_manual=False, is_own_account=True))
    await db.flush()
    for n, (left, right, left_currency, right_currency) in enumerate(pairs):
        for side, text, currency in (("a", left, left_currency), ("b", right, right_currency)):
            db.add(Transaction(
                id=f"p{n:05d}{side}", account_id="acc_band", booking_date=DAY, value_date=DAY,
                amount=float(text), currency=currency, counterparty_name="Bakery",
                counterparty_iban="NL91ABNA0417164300", description=f"Order {n}",
                is_internal_transfer=False, is_manual_override=False,
            ))
    await db.flush()


def _float_band(t1, t2):
    """The amount and currency checks of `same_movement` before #1849, as the SQL ran them."""
    return and_(
        func.abs(t1.c.amount - t2.c.amount) <= 0.02 + 1e-9,
        func.upper(func.coalesce(t1.c.currency, "EUR")) == func.upper(func.coalesce(t2.c.currency, "EUR")),
    )


async def _decided(db: AsyncSession, rule) -> set[str]:
    """The pairs, by number, a rule accepts among the table's two rows of each pair."""
    t1 = Transaction.__table__.alias("t1")
    t2 = Transaction.__table__.alias("t2")
    rows = await db.execute(
        select(t1.c.id).where(
            and_(t1.c.description == t2.c.description, t1.c.id < t2.c.id, rule(t1, t2))
        )
    )
    return {str(row_id)[:-1] for (row_id,) in rows.all()}


async def test_same_movement_accepts_the_pairs_the_float_band_accepted(
    db_session: AsyncSession, base_currency: str
) -> None:
    pairs = _table()
    await _seed(db_session, pairs)

    exact = await _decided(db_session, same_movement)
    floats = await _decided(db_session, _float_band)

    assert exact == floats
    # The halves are the same rule, split for the planner (#847).
    iban_half = await _decided(db_session, lambda t1, t2: same_movement_halves(t1, t2)[0])
    name_half = await _decided(db_session, lambda t1, t2: same_movement_halves(t1, t2)[1])
    assert iban_half | name_half == exact
    # Both answers occur: 9 amounts, both signs, two currencies, 15 rights each, of which 11 are
    # inside the band (all but 0.03 and 1.00 either way); one yen pair and one fils pair inside.
    assert len(pairs) == 9 * 2 * 15 * 2 + 9 + 2 + 2
    assert len(exact) == 9 * 2 * 11 * 2 + 1 + 1


async def test_the_exact_band_answers_as_the_float_band_on_every_pair(
    db_session: AsyncSession, base_currency: str
) -> None:
    pairs = _table()
    await _seed(db_session, pairs)
    rows = await db_session.execute(select(Transaction.id, Transaction.amount, Transaction.amount_minor,
                                           Transaction.currency))
    by_id = {row.id: row for row in rows.all()}

    for n, pair in enumerate(pairs):
        a, b = by_id[f"p{n:05d}a"], by_id[f"p{n:05d}b"]
        if a.currency != b.currency:
            continue
        assert within_duplicate_band_minor(a.amount_minor, b.amount_minor, a.currency) == (
            within_duplicate_band(a.amount, b.amount)
        ), pair


def test_the_band_is_two_hundredths_of_the_currency() -> None:
    assert [duplicate_band_minor(code) for code in ("EUR", "USD", "eur ", "JPY", "KWD", "XYZ", None)] == [
        2, 2, 2, 0, 20, 2, 2
    ]
    assert within_duplicate_band_minor(-4997, -4999, "EUR")
    assert not within_duplicate_band_minor(-4997, -5000, "EUR")
    assert not within_duplicate_band_minor(None, None, "EUR")
    assert not within_duplicate_band_minor(480, 481, "JPY")


async def test_two_cents_apart_on_millions_is_inside_the_band(db_session: AsyncSession) -> None:
    """8,569,300.69 and 8,569,300.71: the float difference is 0.020000001415610313, past the
    allowance of 1e-9, so the float band left a pair two cents apart out. The twins differ by 2."""
    await _seed(db_session, [("8569300.69", "8569300.71", "EUR", "EUR")])

    assert await _decided(db_session, same_movement) == {"p00000"}
    assert await _decided(db_session, _float_band) == set()
