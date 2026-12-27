"""`reconciliation` on the money twins: the exact verdicts agree with the float ones (#1849, #1811).

The internal-transfer reconciliation (#47) reads the matcher's output and names the legs flagged
internal that stand alone: the orphans, and their residual. Its money was float (ADR-0003): each leg
converted to EUR on its own, two one-sided legs that reference each other reconciled when their
converted values offset within the band (3 % of the larger, with half a cent as its floor), and the
residual was the float sum of the orphans' euros. It reads the twins now (ADR-0045): each leg in
whole minor units of its own currency, converted once into the installation's base
(`fx.get_base_currency`); the offset is compared in whole minor units of the base; and the residual
is each currency's total of the orphans converted once (`fx.sum_to_base`).

THE BAND STAYS RELATIVE, AND NAMED. It is about a rate difference — a bank's spread on a transfer
between two currencies, or a fee — not about float noise: 3 % of the larger converted leg
(`FX_TOL_PCT`), compared exactly. The floor of half a cent stood for float noise; in whole minor
units it admits only an offset of zero, which the band admits anyway, so it goes.

On the tables below every verdict is the float one. Where the float answer depended on the values
rather than on the difference, the exact answer is the rule itself, and the tests name the cases:
  * an offset of exactly 3 % of the larger leg: inside the band by its `<=`, where the float put
    about half of such pairs outside by the noise of `0.03 * x`;
  * the base: the figures are in the installation's base (#1849); a euro orphan's residual is in
    dollars with USD as the base. An installation whose base is EUR sees no change.

Each table test runs with EUR and with USD as the base (`base_currency`).
"""
from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.core.timezone import today_local
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import exact_figures, fx, reconciliation
from tests.conftest import USD_RATE, BaseCurrency

TODAY = today_local()
#: Past the grace (14 days) and inside the window (90 days): a leg that stands alone is an orphan.
OLD = TODAY - timedelta(days=30)

#: The rates the table converts at: a dollar at the quote 1.25, a yen at 160, a dinar at 0.3312.
_RATES = {"USD": USD_RATE, "JPY": 1 / 160.0, "KWD": 1 / 0.3312}

#: (amount out of A, its currency, amount into B, its currency), as text.
Pair = tuple[str, str, str, str]


def _same_currency_pairs() -> Iterator[Pair]:
    """Euros out and in: offset by nothing, a cent, and 1, 2.5, 2.9, 3.1 and 5 % of the larger."""
    for text in ("19.99", "100.00", "250.00", "1234.56", "9999.99"):
        out = Decimal(text)
        for into in (out, out - Decimal("0.01"), *(
            (out * (1 - Decimal(share))).quantize(Decimal("0.01"))
            for share in ("0.01", "0.025", "0.029", "0.031", "0.05")
        )):
            if into > 0:
                yield text, "EUR", str(into), "EUR"


def _two_currency_pairs() -> Iterator[Pair]:
    """Euros out, another currency in: the same value, a spread inside the band, one outside it."""
    yield "100.00", "EUR", "125.00", "USD"   # 100.00 EUR: no offset
    yield "100.00", "EUR", "122.00", "USD"   # 97.60 EUR: 2.4 %
    yield "100.00", "EUR", "121.00", "USD"   # 96.80 EUR: 3.2 %
    yield "100.00", "EUR", "16000", "JPY"    # 100.00 EUR
    yield "100.00", "EUR", "15600", "JPY"    # 97.50 EUR: 2.5 %
    yield "100.00", "EUR", "15000", "JPY"    # 93.75 EUR: 6.25 %
    yield "100.00", "EUR", "33.120", "KWD"   # 100.00 EUR
    yield "100.00", "EUR", "32.300", "KWD"   # 97.52 EUR: 2.48 %
    yield "100.00", "EUR", "31.000", "KWD"   # 93.60 EUR: 6.4 %


async def _seed(db: AsyncSession, pairs: list[Pair]) -> None:
    """Each pair on two accounts of its own: a one-sided leg out of A naming B and one into B naming
    A, both flagged internal and unpaired, as the one-sided pass leaves them. The rates beside."""
    db.add_all(ExchangeRate(currency=code, rate=rate, source="ecb") for code, rate in _RATES.items())
    for n, (out, out_currency, into, in_currency) in enumerate(pairs):
        a, b = f"NL00RCNA{n:010d}", f"NL00RCNB{n:010d}"
        db.add_all([
            Account(id=f"a{n:04d}", iban=a, name=f"Out {n:04d}", balance=0.0, currency=out_currency,
                    is_active=True, is_manual=False, is_own_account=True),
            Account(id=f"b{n:04d}", iban=b, name=f"In {n:04d}", balance=0.0, currency=in_currency,
                    is_active=True, is_manual=False, is_own_account=True),
        ])
        for tid, account, amount, currency, names in (
            (f"d{n:04d}", f"a{n:04d}", f"-{out}", out_currency, b),
            (f"c{n:04d}", f"b{n:04d}", into, in_currency, a),
        ):
            db.add(Transaction(
                id=tid, account_id=account, booking_date=OLD, value_date=OLD, amount=float(amount),
                currency=currency, counterparty_iban=names, is_internal_transfer=True,
                matched_transfer_id=None, is_manual_override=False,
            ))
    await db.flush()


async def _verdicts(db: AsyncSession, count: int) -> list[bool]:
    """Per pair, whether its two legs reconcile (neither is an orphan)."""
    result = await reconciliation.reconciliation_in_base(
        db, **(await exact_figures.conversion(db))._asdict(), today=TODAY
    )
    assert result.unconvertible_count == 0
    orphans = {orphan.txn_id for orphan in result.orphans}
    return [f"d{n:04d}" not in orphans and f"c{n:04d}" not in orphans for n in range(count)]


# ── The float rule as it stood before #1849 ─────────────────────────────────────────────────────


def _to_eur(text: str, currency: str) -> float:
    return float(text) * _RATES.get(currency, 1.0)


def _float_reconciles(pair: Pair) -> bool:
    """Each leg to EUR on its own; the offset within 3 % of the larger, or within half a cent."""
    out, out_currency, into, in_currency = pair
    a, b = _to_eur(f"-{out}", out_currency), _to_eur(into, in_currency)
    return abs(a + b) <= max(0.005, 0.03 * max(abs(a), abs(b)))


# ── The tests ───────────────────────────────────────────────────────────────────────────────────


async def test_every_pair_on_the_table_reconciles_as_before(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    pairs = [*_same_currency_pairs(), *_two_currency_pairs()]
    await _seed(db_session, pairs)

    verdicts = await _verdicts(db_session, len(pairs))

    assert verdicts == [_float_reconciles(pair) for pair in pairs]
    # Both verdicts occur: the 0, the cent and the 1, 2.5 and 2.9 % offsets reconcile (5 x 5),
    # and the three two-currency pairs at no offset and the three inside the band.
    assert len(pairs) == 44
    assert sum(verdicts) == 25 + 6


async def test_an_offset_of_exactly_three_percent_is_inside_the_band(db_session: AsyncSession) -> None:
    """A leg of 10.00 out and 9.70 in is offset by 0.30, exactly 3 % of the larger: inside the
    band by its `<=`, compared in whole minor units. The float compared `0.3000000000000007` with
    `0.3` and put it outside, as it did about half of such pairs. In euros, the base here: in
    another base each leg is rounded to its cent first, and the offset is no longer exactly 3 %."""
    pairs: list[Pair] = [
        (str(out), "EUR", str(out * Decimal("0.97")), "EUR")
        for out in (Decimal(n) for n in (1, 2, 4, 5, 8, 10, 11, 13, 100, 200, 300, 1000))
    ]
    await _seed(db_session, pairs)

    assert await _verdicts(db_session, len(pairs)) == [True] * len(pairs)
    # What the float made of them: counted, because it is why the rule changed.
    assert sum(not _float_reconciles(pair) for pair in pairs) == 8


async def test_the_residual_is_each_currencys_total_converted_once(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """Three orphans of one yen each. Each orphan's own figure in the base is its yen converted
    once: 0.00625 euro, so 0.01 (0.0078125 dollar, so 0.01). The residual is the yen's total, 3,
    converted once: 0.01875 euro, so 0.02 (0.0234375 dollar, so 0.02), and not the 0.03 the
    orphans' rounded figures add up to (ADR-0045: per currency total, never per row). The float
    residual was the sum of the unrounded figures, 0.01875 euro: the same cent."""
    db_session.add_all(
        ExchangeRate(currency=code, rate=rate, source="ecb") for code, rate in _RATES.items()
    )
    db_session.add_all([
        Account(id="chk", iban="NL00RCNC0000018490", name="Checking", balance=0.0, currency="JPY",
                is_active=True, is_manual=False, is_own_account=True),
        Account(id="sav", iban="NL00RCNS0000018490", name="Savings", balance=0.0, currency="JPY",
                is_active=True, is_manual=False, is_own_account=True),
    ])
    for n in range(3):
        db_session.add(Transaction(
            id=f"o{n}", account_id="chk", booking_date=OLD - timedelta(days=n), value_date=OLD,
            amount=-1.0, currency="JPY", counterparty_iban="NL00RCNS0000018490",
            is_internal_transfer=True, is_manual_override=False,
        ))
    await db_session.flush()
    quotes = await fx.load_quotes(db_session)

    exact = await reconciliation.reconciliation_in_base(
        db_session, base=base_currency.code, quotes=quotes, today=TODAY
    )

    total = fx.to_base(Money(Decimal(3), "JPY"), base_currency.code, quotes)
    each = fx.to_base(Money(Decimal(-1), "JPY"), base_currency.code, quotes)
    assert total is not None and each is not None
    assert exact.residual == total == Money(Decimal("0.02"), base_currency.code)
    assert [orphan.amount_base for orphan in exact.orphans] == [each] * 3
    assert each == Money(Decimal("-0.01"), base_currency.code)
    assert all(orphan.amount == Money(Decimal(-1), "JPY") for orphan in exact.orphans)
    assert round(abs(sum(-1.0 * _RATES["JPY"] for _ in range(3))), 2) == 0.02


async def test_the_float_view_is_the_exact_figure_in_the_base(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """A euro orphan of 75.00: `residual_eur`, the base's old name, is 75.00 with EUR as the base
    and 93.75 with USD (1.25 dollars to the euro), the exact figure as a float. The float code
    always answered in euros."""
    db_session.add(ExchangeRate(currency="USD", rate=USD_RATE, source="ecb"))
    db_session.add_all([
        Account(id="chk", iban="NL00RCNC0000018491", name="Checking", balance=0.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True),
        Account(id="sav", iban="NL00RCNS0000018491", name="Savings", balance=0.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True),
        Transaction(id="o1", account_id="chk", booking_date=OLD, value_date=OLD, amount=-75.0,
                    currency="EUR", counterparty_iban="NL00RCNS0000018491",
                    is_internal_transfer=True, is_manual_override=False),
    ])
    await db_session.flush()

    result = await reconciliation.reconciliation_in_base(
        db_session, **(await exact_figures.conversion(db_session))._asdict(), today=TODAY
    )

    assert float(result.residual.amount) == base_currency.of(75.0)
    assert [
        (float(o.amount.amount), float(o.amount_base.amount), o.currency) for o in result.orphans
    ] == [(-75.0, -base_currency.of(75.0), "EUR")]
