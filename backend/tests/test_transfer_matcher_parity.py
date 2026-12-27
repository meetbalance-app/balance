"""`transfer_matcher` on the money twins: the exact decisions agree with the float ones (#1849, #1811).

The matcher pairs the two legs of a move between own accounts, links a card's settlement and a
payment service's funding, and moves a hand-kept pot by a one-sided transfer. Its amount tests were
float tolerances (ADR-0003): two legs within half a cent, gathered from three cent buckets, and the
pot rounded to the cent after each move. They read the rows' `amount_minor` twins now (ADR-0045):
whole minor units of each row's own currency, compared as integers, the bucket being the integer
itself. A pot moves by `Money` in its own currency: a row in another currency is converted once, at
its own day's rate, a half away from zero, and the float column is written from the exact figure.
The tolerances that are not money stay: the windows (days) and the name rules.

Each table below is seeded as rows, so every twin is the one #1847's triggers write, and each case
is decided twice: by the float rule as it stood before #1849 (frozen here) and by the module. On the
tables (amounts on the grid a whole number of cents apart, amounts 0.004 off the grid, yen, two
currencies) every decision is the same. Where the float answer depended on the values rather than on
the difference, the exact answer is the rule itself, and the tests below name those cases:
  * exactly half a cent off the grid, or two amounts off the grid on either side of a half cent:
    each twin is its amount to the cent, a half away from zero;
  * a currency of three decimals: the same amount is the same fils, where half a cent was five;
  * a hand mark that blocks a one-sided transfer blocks it in its own currency only: the same
    figure in another currency is not the same money (#1343);
  * a pot moved by a converted amount of exactly half a cent: a half away from zero, where the
    float rounded the binary noise of the sum;
  * a pot in yen or in dinars: moved on its own grid, where the float rounded every pot to two
    decimals;
  * a pending row's move handed to its booking: the difference of two moves each rounded once, so
    the pot stays on the grid, where the float left the unrounded difference in it.

THERE IS NO RATE TOLERANCE HERE TO KEEP. The matcher pairs two legs in one currency only (#1343), so
two legs in two currencies are never a pair, at any rate, before or after; the one tolerance about a
rate difference is the reconciliation's (`test_reconciliation_parity.py`).

The tests that convert run with EUR and with USD as the base (`base_currency`): a twin is in its own
row's currency and a pot moves in its own, so no decision and no pot moves with the base.
"""
from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services.transfer_matcher import (
    PAYMENT_SERVICE_WINDOW_DAYS,
    hand_over_move,
    match_internal_transfers,
    reverse_manual_balance,
    would_lift_a_loan_into_credit,
)
from tests.conftest import USD_RATE

TODAY = today_local()
#: Pairs a week apart: the pair window is two days either way, so each debit meets its own credit.
SPACING = timedelta(days=7)

IBAN_A = "NL00PRTA0000018491"
IBAN_B = "NL00PRTB0000018492"
IBAN_POT = "NL00PRTP0000018493"

#: Amounts on the cent grid: small, around the old buckets' edges, and large.
_ON_THE_GRID = ("0.01", "0.30", "2.50", "19.99", "49.97", "49.99", "100.00", "1234.56", "9999.99")
#: How far the credit lies from the debit, either way.
_WHOLE_CENTS = ("0", "0.01", "0.02", "1.00")
_OFF_THE_GRID = ("0.004",)
_HALF_A_CENT = "0.005"

#: (debit's amount out, credit's amount in, debit currency, credit currency), as text.
Pair = tuple[str, str, str, str]


def _pairs(steps: tuple[str, ...], currencies: tuple[str, ...] = ("EUR", "USD")) -> Iterator[Pair]:
    for text in _ON_THE_GRID:
        out = Decimal(text)
        for step in steps:
            for credit in sorted({out + Decimal(step), out - Decimal(step)}):
                if credit > 0:
                    for currency in currencies:
                        yield str(out), str(credit), currency, currency


def _twin(text: str, currency: str) -> int:
    """What the trigger stores for an amount written as `text`: its minor units, half away from zero."""
    places = {"JPY": 0, "KWD": 3}.get(currency, 2)
    return int(Decimal(text).scaleb(places).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _account(aid: str, iban: str, name: str, *, manual: bool = False, currency: str = "EUR",
             balance: float = 0.0, kind: str | None = None) -> Account:
    return Account(id=aid, iban=iban, name=name, balance=balance, currency=currency, is_active=True,
                   is_manual=manual, is_own_account=True, manual_account_kind=kind,
                   balance_as_of=TODAY - timedelta(days=4000) if manual else None)


def _row(tid: str, account_id: str, amount: str, currency: str, day, iban: str | None,
         name: str | None, **extra) -> Transaction:
    return Transaction(id=tid, account_id=account_id, booking_date=day, value_date=day,
                       amount=float(amount), currency=currency, counterparty_iban=iban,
                       counterparty_name=name, is_internal_transfer=False,
                       is_manual_override=False, **extra)


async def _seed_pairs(db: AsyncSession, pairs: list[Pair]) -> None:
    """Each pair as a debit on A naming B and a credit on B naming A, a week from the next pair."""
    db.add_all([_account("acc_a", IBAN_A, "Checking"), _account("acc_b", IBAN_B, "Savings")])
    await db.flush()
    for n, (out, into, debit_currency, credit_currency) in enumerate(pairs):
        day = TODAY - SPACING * (n + 1)
        db.add(_row(f"d{n:05d}", "acc_a", f"-{out}", debit_currency, day, IBAN_B, "Savings"))
        db.add(_row(f"c{n:05d}", "acc_b", into, credit_currency, day, IBAN_A, "Checking"))
    await db.flush()


async def _paired(db: AsyncSession, count: int) -> list[bool]:
    """Runs the matcher; per pair, whether the debit is linked to its own credit."""
    await match_internal_transfers(db)
    rows = await db.execute(select(Transaction.id, Transaction.matched_transfer_id))
    linked = dict(rows.tuples().all())
    return [linked[f"d{n:05d}"] == f"c{n:05d}" for n in range(count)]


# ── The float rules as they stood before #1849 ──────────────────────────────────────────────────


def _float_pairs(pair: Pair) -> bool:
    """The pair path's amount test: one currency, the credit within half a cent of the debit."""
    out, into, debit_currency, credit_currency = pair
    return debit_currency == credit_currency and abs(float(into) - abs(-float(out))) < 0.005


def _float_pot(balance: float, amount: float, row_rate: float | None, pot_rate: float | None) -> float:
    """The one-sided pass's move: the row as it is in the pot's own currency (no rates), else
    converted through the euro (`fx.convert`: times the row's rate, over the pot's), and the pot
    rounded to the cent (`round(balance - moved, 2)`) whatever its currency."""
    moved = amount if row_rate is None or pot_rate is None else amount * row_rate / pot_rate
    return round(balance - moved, 2)


# ── The pair path ───────────────────────────────────────────────────────────────────────────────


async def test_on_the_grid_and_off_it_by_less_than_half_a_cent_every_pair_is_the_floats(
    db_session: AsyncSession,
) -> None:
    pairs = [*_pairs(_WHOLE_CENTS), *_pairs(_OFF_THE_GRID)]
    # Yen have no decimals: a yen apart is another amount.
    pairs += [(yen, str(Decimal(yen) + step), "JPY", "JPY")
              for yen in ("1", "250", "12000") for step in (0, 1, -1)]
    # Two currencies, the same figure and figures a rate apart: never a pair, at any rate.
    pairs += [("100.00", into, "EUR", "USD") for into in ("100.00", "108.00", "125.00")]
    await _seed_pairs(db_session, pairs)

    decided = await _paired(db_session, len(pairs))

    assert decided == [_float_pairs(pair) for pair in pairs]
    # Both answers occur: the pairs 0 apart (18), 0.004 apart (18 below and 18 above the grid
    # amount, each a pair) and the yen 0 apart (3).
    assert len(pairs) == 166
    assert sum(decided) == 18 + 36 + 3


async def test_half_a_cent_off_the_grid_is_decided_by_the_twins(db_session: AsyncSession) -> None:
    """A credit half a cent from the debit: its twin is its amount to the cent, a half away from
    zero, so 10.005 is 10.01 and a different amount from 10.00. The float answer was the binary
    noise of the subtraction."""
    pairs = list(_pairs((_HALF_A_CENT,)))
    await _seed_pairs(db_session, pairs)

    decided = await _paired(db_session, len(pairs))

    float_otherwise = 0
    for pair, linked in zip(pairs, decided, strict=True):
        out, into, currency, _ = pair
        assert linked == (_twin(out, currency) == _twin(into, currency)), pair
        float_otherwise += _float_pairs(pair) != linked
    assert len(pairs) == 36
    # Half of them pair now (the twin of the half-cent amount is the grid amount on one side); the
    # float decided 14 of the 36 the other way: counted, because it is why the rule changed.
    assert sum(decided) == 18
    assert float_otherwise == 14


async def test_two_amounts_off_the_grid_either_side_of_a_half_cent_are_two_amounts(
    db_session: AsyncSession,
) -> None:
    """10.006 is 10.01 and 10.004 is 10.00: two cents' twins, no pair, where the float paired the
    legs 0.002 apart. On the grid, which every stored amount is (#1811), the case cannot arise."""
    pairs: list[Pair] = [("10.006", "10.004", "EUR", "EUR"), ("10.008", "10.004", "EUR", "EUR"),
                         ("10.002", "10.006", "EUR", "EUR"), ("10.000", "10.004", "EUR", "EUR")]
    await _seed_pairs(db_session, pairs)

    assert await _paired(db_session, len(pairs)) == [False, False, False, True]
    assert [_float_pairs(pair) for pair in pairs] == [True, True, True, True]


async def test_a_currency_of_three_decimals_pairs_to_the_fils(db_session: AsyncSession) -> None:
    """Half a cent is five fils: the float paired KWD 12.345 with anything up to 12.349, and with
    12.350 by the noise of the subtraction (0.004999…)."""
    pairs: list[Pair] = [("12.345", into, "KWD", "KWD")
                         for into in ("12.345", "12.346", "12.349", "12.350")]
    await _seed_pairs(db_session, pairs)

    assert await _paired(db_session, len(pairs)) == [True, False, False, False]
    assert [_float_pairs(pair) for pair in pairs] == [True, True, True, True]


async def test_a_cards_settlement_pairs_on_the_cards_row_to_the_cent(db_session: AsyncSession) -> None:
    """The collection to the issuer pairs with the card's own row of it (#1553): the same amount,
    then a cent apart, then 0.004 off the grid, a month apart each."""
    issuer = "NL99ICSB0000018499"
    db_session.add_all([
        _account("chk", IBAN_A, "Checking"),
        Account(id="card", iban="card-1849", name="ICS Visa", balance=-250.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True, manual_account_kind="card",
                settlement_iban=issuer),
    ])
    await db_session.flush()
    cases = (("250.00", "250.00"), ("250.00", "250.01"), ("250.00", "250.004"))
    for n, (out, into) in enumerate(cases):
        day = TODAY - timedelta(days=30 * (n + 1))
        db_session.add(_row(f"d{n:05d}", "chk", f"-{out}", "EUR", day, issuer, "ICS"))
        db_session.add(_row(f"c{n:05d}", "card", into, "EUR", day, None, "GEINCASSEERD"))
    await db_session.flush()

    assert await _paired(db_session, len(cases)) == [True, False, True]
    assert [_float_pairs((out, into, "EUR", "EUR")) for out, into in cases] == [True, False, True]


async def test_two_accounts_without_an_iban_pair_to_the_minor_unit(db_session: AsyncSession) -> None:
    """The pass for synced accounts that carry no IBAN (#1795): the same rule on the twins."""
    db_session.add_all([
        Account(id=aid, iban=uid, name=name, balance=0.0, currency="USD", is_active=True,
                is_manual=False, is_own_account=True, manual_account_kind=kind)
        for aid, uid, name, kind in (("chk", "sfin-chk", "Checking", "checking"),
                                     ("sav", "sfin-sav", "Savings", "savings"))
    ])
    await db_session.flush()
    cases = (("500.00", "500.00", "USD"), ("500.00", "500.01", "USD"), ("500.00", "500.004", "USD"),
             ("12.345", "12.347", "KWD"))
    for n, (out, into, currency) in enumerate(cases):
        day = TODAY - SPACING * (n + 1)
        db_session.add(_row(f"d{n:05d}", "chk", f"-{out}", currency, day, None,
                            "Online Transfer to SAV"))
        db_session.add(_row(f"c{n:05d}", "sav", into, currency, day, None,
                            "Online Transfer from CHK"))
    await db_session.flush()

    assert await _paired(db_session, len(cases)) == [True, False, True, False]
    assert [_float_pairs((o, i, c, c)) for o, i, c in cases] == [True, False, True, True]


async def test_a_payment_service_is_funded_to_the_minor_unit(db_session: AsyncSession) -> None:
    """A bank row funds the PayPal row of the same amount (#1395): on the twins, a direction and a
    currency each. The bank row is linked one way, to the service's row."""
    db_session.add_all([
        _account("bank", IBAN_A, "Checking"),
        Account(id="paypal", iban="paypal-1849", name="PayPal", balance=0.0, currency="EUR",
                is_active=True, is_manual=False, is_own_account=True,
                manual_account_kind="payment_service"),
    ])
    await db_session.flush()
    cases = (("30.00", "30.00", "EUR"), ("30.00", "30.01", "EUR"), ("30.00", "30.004", "EUR"),
             ("7.125", "7.129", "KWD"))
    for n, (spent, funded, currency) in enumerate(cases):
        day = TODAY - timedelta(days=(PAYMENT_SERVICE_WINDOW_DAYS * 3) * (n + 1))
        db_session.add(_row(f"s{n:05d}", "paypal", f"-{spent}", currency, day, None, "Bol.com"))
        db_session.add(_row(f"b{n:05d}", "bank", f"-{funded}", currency, day, None,
                            "PayPal Europe S.a r.l."))
    await db_session.flush()

    await match_internal_transfers(db_session)
    rows = await db_session.execute(select(Transaction.id, Transaction.matched_transfer_id))
    linked = dict(rows.tuples().all())

    assert [linked[f"b{n:05d}"] == f"s{n:05d}" for n in range(len(cases))] == [
        True, False, True, False,
    ]


# ── The block a hand mark puts on a one-sided transfer ──────────────────────────────────────────


async def test_a_hand_mark_blocks_in_whole_minor_units_of_its_own_currency(
    db_session: AsyncSession,
) -> None:
    """The reader said the credit on B is no transfer, so the debit to B is not flagged on its own
    (#170). The block is the same amount in minor units of the same currency: 100.004 is 100.00 and
    blocks, 100.01 does not, and USD 100.00 no longer blocks a EUR 100.00 — the same figure in
    another currency is not the same money (#1343), which the float ignored."""
    cases = (("100.00", "EUR"), ("100.004", "EUR"), ("100.01", "EUR"), ("100.00", "USD"))
    db_session.add_all([_account("acc_a", IBAN_A, "Checking"), _account("acc_b", IBAN_B, "Savings")])
    await db_session.flush()
    for n, (blocked, currency) in enumerate(cases):
        day = TODAY - SPACING * (n + 1)
        db_session.add(_row(f"d{n:05d}", "acc_a", "-100.00", "EUR", day, IBAN_B, "Savings"))
        db_session.add(Transaction(
            id=f"m{n:05d}", account_id="acc_b", booking_date=day, value_date=day,
            amount=float(blocked), currency=currency, counterparty_name="Gift",
            is_internal_transfer=False, is_manual_override=True,
        ))
    await db_session.flush()

    await match_internal_transfers(db_session)
    flags = dict((await db_session.execute(
        select(Transaction.id, Transaction.is_internal_transfer)
    )).tuples().all())

    assert [not flags[f"d{n:05d}"] for n in range(len(cases))] == [True, True, False, False]
    float_blocks = [abs(float(blocked) - 100.0) < 0.005 for blocked, _ in cases]
    assert float_blocks == [True, True, False, True]


# ── The pass that moves a pot ───────────────────────────────────────────────────────────────────


async def _pots(db: AsyncSession, moves: list[tuple[str, str, str, float]]) -> list[Account]:
    """One hand-kept pot per move (its currency and balance), each paid by one row on the checking
    account in the row's currency: (amount out, row currency, pot currency, pot balance)."""
    db.add(_account("chk", IBAN_A, "Checking"))
    pots = [
        _account(f"pot{n:03d}", f"NL00POT{n:011d}", f"Pot number {n:03d}", manual=True,
                 currency=pot_currency, balance=balance)
        for n, (_out, _row_currency, pot_currency, balance) in enumerate(moves)
    ]
    db.add_all(pots)
    await db.flush()
    for n, (out, row_currency, _pot_currency, _balance) in enumerate(moves):
        db.add(_row(f"d{n:05d}", "chk", f"-{out}", row_currency, TODAY - timedelta(days=1),
                    f"NL00POT{n:011d}", f"Pot number {n:03d}"))
    await db.flush()
    return pots


def _rates(db: AsyncSession, **per_unit: float) -> None:
    db.add_all(ExchangeRate(currency=code, rate=rate, source="ecb") for code, rate in per_unit.items())


def _quotes(db: AsyncSession, **per_euro: str) -> None:
    """ECB rows: units per euro as the ECB writes them, and the rate made from each (#1849)."""
    db.add_all(
        ExchangeRate(currency=code, rate=1.0 / float(quote), quote=quote, source="ecb")
        for code, quote in per_euro.items()
    )


async def test_a_pot_moves_as_before_on_the_grid_and_back_again(
    db_session: AsyncSession, base_currency: str
) -> None:
    """Rows on the grid into pots of their own currency, and dollars into euro pots at a quote
    (1.25 dollars to the euro, so a dollar is exactly 0.8 euro): the pot moves by what the float
    moved it by, to the cent, and hiding the row gives back exactly that."""
    moves = [(out, "EUR", "EUR", 1000.0) for out in _ON_THE_GRID]
    moves += [(out, "USD", "USD", 0.0) for out in _ON_THE_GRID]
    moves += [(out, "USD", "EUR", 250.25) for out in ("0.10", "12.34", "99.99", "1234.56")]
    _rates(db_session, USD=USD_RATE)
    pots = await _pots(db_session, moves)

    await match_internal_transfers(db_session)

    rates = {"EUR": 1.0, "USD": USD_RATE}
    for pot, (out, row_currency, pot_currency, balance) in zip(pots, moves, strict=True):
        converted = row_currency != pot_currency
        expected = _float_pot(balance, -float(out), rates[row_currency] if converted else None,
                              rates[pot_currency] if converted else None)
        assert _twin(repr(pot.balance), pot_currency) == _twin(repr(expected), pot_currency), out
    for n, pot in enumerate(pots):
        row = await db_session.get(Transaction, f"d{n:05d}")
        assert row is not None and row.moved_manual_account_id == pot.id
        await reverse_manual_balance(db_session, row, sign=-1)
        assert pot.balance == moves[n][3]


async def test_a_converted_half_cent_moves_the_pot_half_away_from_zero(
    db_session: AsyncSession, base_currency: str
) -> None:
    """At 0.8 dollars to the euro (1.25 euros a dollar), each amount below converts to an exact
    half cent. The move is rounded once, a half away from zero; the float rounded the noise of
    `1000 + 0.025` and went either way."""
    amounts = ("0.02", "0.06", "0.10", "0.14", "0.18", "0.22", "1.02", "2.06", "10.10", "100.14")
    _quotes(db_session, USD="0.8")
    pots = await _pots(db_session, [(out, "USD", "EUR", 1000.0) for out in amounts])

    await match_internal_transfers(db_session)

    exact = [Decimal(1000) + (Decimal(out) * Decimal("1.25")).quantize(Decimal("0.01"), ROUND_HALF_UP)
             for out in amounts]
    assert [Decimal(repr(pot.balance)) for pot in pots] == exact
    floats = [_float_pot(1000.0, -float(out), 1.25, 1.0) for out in amounts]
    # The float went the other way on seven of the ten: all but 0.06, 0.18 and 2.06 dollars.
    assert sum(Decimal(repr(f)) != e for f, e in zip(floats, exact, strict=True)) == 7


async def test_a_rate_typed_without_a_quote_moves_no_pot(
    db_session: AsyncSession, base_currency: str
) -> None:
    """A dollar row into a euro pot at a rate nobody published (euros per dollar typed in, the
    inverse of no ECB quote) converts nothing, as in every exact figure (#1849): the pot stays where
    it was, where the float rates moved it by 90."""
    _rates(db_session, USD=0.9)
    pots = await _pots(db_session, [("100.00", "USD", "EUR", 1000.0)])

    await match_internal_transfers(db_session)

    assert pots[0].balance == 1000.0


async def test_a_pot_in_yen_or_dinars_moves_on_its_own_grid(db_session: AsyncSession) -> None:
    """EUR 10.01 is 1601.6 yen at 160 to the euro and 3.315312 dinars at 0.3312: the yen pot takes
    1602 and the dinar pot 3.315. The float rounded both to two decimals: 1601.6 yen, 3.32 dinars."""
    _rates(db_session, JPY=1 / 160.0, KWD=1 / 0.3312)
    pots = await _pots(db_session, [("10.01", "EUR", "JPY", 5000.0), ("10.01", "EUR", "KWD", 1.0)])

    await match_internal_transfers(db_session)

    assert [pot.balance for pot in pots] == [6602.0, 4.315]
    assert _float_pot(5000.0, -10.01, 1.0, 1 / 160.0) == 6601.6
    assert _float_pot(1.0, -10.01, 1.0, 1 / 0.3312) == 4.32


async def test_a_pending_rows_move_handed_over_keeps_the_pot_on_the_grid(
    db_session: AsyncSession, base_currency: str
) -> None:
    """The pending 100 dollars moved the euro pot by 91.24 (at 1.096 dollars to the euro); the bank
    booked 110, which is 100.36. The booking takes the move over and the pot the difference of the
    two moves, 9.12: 1100.36. The float moved it by the unrounded difference, 9.1241, and left
    1100.3641. Taking the booking back afterwards gives back exactly what it holds."""
    _quotes(db_session, USD="1.096")
    pots = await _pots(db_session, [("100.00", "USD", "EUR", 1000.0)])
    await match_internal_transfers(db_session)
    assert pots[0].balance == 1091.24
    pending = await db_session.get(Transaction, "d00000")
    booked = _row("booked", "chk", "-110.00", "USD", TODAY - timedelta(days=1), "NL00POT00000000000",
                  "Pot number 000")
    db_session.add(booked)
    await db_session.flush()
    assert pending is not None

    await hand_over_move(db_session, pending, booked)

    assert pots[0].balance == 1100.36
    rate = 1 / 1.096
    assert round(1091.24 - (-110.0 * rate - -100.0 * rate), 4) == 1100.3641
    await reverse_manual_balance(db_session, booked, sign=-1)
    assert pots[0].balance == 1000.0


async def test_the_loan_check_answers_as_before(db_session: AsyncSession) -> None:
    """Two repayments the pass made on a hand-kept loan of -0.30, and a charge typed on it by hand:
    the loan ends at zero, and the check asks of each step the balance it would leave, now exact,
    with the answers the float gave. Putting a repayment back again would take the loan into
    credit; giving it back would not; giving back the typed charge would (#1574)."""
    db_session.add_all([
        _account("chk", IBAN_A, "Checking"),
        _account("loan", IBAN_POT, "Car loan", manual=True, balance=-0.30, kind="debt"),
    ])
    await db_session.flush()
    for n, out in enumerate(("0.10", "0.20")):
        db_session.add(_row(f"d{n:05d}", "chk", f"-{out}", "EUR", TODAY - timedelta(days=n + 1),
                            IBAN_POT, "Car loan"))
    typed = _row("manual_1849", "loan", "-0.05", "EUR", TODAY, None, "Fee")
    db_session.add(typed)
    await db_session.flush()
    await match_internal_transfers(db_session)
    loan = await db_session.get(Account, "loan")
    assert loan is not None and loan.balance == 0.0

    first = await db_session.get(Transaction, "d00000")
    assert first is not None
    assert await would_lift_a_loan_into_credit(db_session, first, sign=1) is True
    assert await would_lift_a_loan_into_credit(db_session, first, sign=-1) is False
    assert await would_lift_a_loan_into_credit(db_session, typed, sign=-1) is True
