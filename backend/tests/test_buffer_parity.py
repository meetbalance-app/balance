"""The buffer and the card balances due, exact and in the installation's base: parity with the float
fold (#1849, #1811).

`buffer.compute_buffer_in_base` reads the `balance_minor` twins of the payment accounts, sums them
per currency as integers and converts each currency's total once (`fx.to_base`), into the base
`fx.get_base_currency` reads; the total is `money_agg.sum_by_currency_in_base`, and the per-currency
steps are held to it exactly. `buffer.compute_card_balances_due_in_base` puts every card through
`card_balance.measured_money`: each card's open balance is converted once on its own line, and the
total is each currency's total converted once (ADR-0045, decision 4) — so the lines and the total
are what the float fold printed, each rounded once, and they need not add up to the cent (the last
test). Every test runs with EUR and with USD as the base.

THE YEN tell one rounding from two: three accounts of one yen are 0.01875 euros (0.02) or
0.0234375 dollars (0.02), and 0.03 either way when each account is rounded on its own.
"""
from __future__ import annotations

import math
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, minor_exponent, to_minor
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.services import buffer, fx, money_agg
from app.services.buffer import compute_buffer_in_base, compute_card_balances_due_in_base

_QUOTES = {"USD": "1.25", "JPY": "160"}


def _account(
    aid: str, balance: float, currency: str = "EUR", kind: str | None = "checking", *,
    is_manual: bool = False, active: bool = True, source: str | None = None,
) -> Account:
    return Account(
        id=aid, iban=f"NL00BUFP{aid[-10:].rjust(10, '0')}", name=aid, balance=balance,
        currency=currency, is_active=active, is_manual=is_manual, is_own_account=True,
        manual_account_kind=kind,
        balance_source=source or ("user" if is_manual else "provider"),
    )


async def _seed_quotes(db: AsyncSession) -> None:
    db.add_all(
        ExchangeRate(currency=code, rate=1.0 / float(quote), quote=quote, source="ecb")
        for code, quote in _QUOTES.items()
    )


async def _seed_buffer(db: AsyncSession) -> None:
    await _seed_quotes(db)
    db.add_all(
        [
            _account("pay_eur", 2500.0),
            _account("pay_untyped", 1200.50, kind=None),
            _account("pay_usd_a", 123.45, "USD"),
            _account("pay_usd_b", 10.01, "USD"),
            *(_account(f"pay_jpy_{n}", 1.0, "JPY") for n in "abc"),
            # Not spendable: none of these is in the buffer.
            _account("sav", 5000.0, kind="savings", is_manual=True),
            _account("brk", 7000.0, kind="broker", is_manual=True),
            _account("loan", -10000.0, kind="debt", is_manual=True),
            _account("card", -400.0, kind="card"),
            _account("closed", 999.0, active=False),
        ]
    )
    await db.flush()


#: `_seed_buffer`'s buffer and its per-currency steps, each currency's total converted once.
_BUFFER = {"EUR": "3807.29", "USD": "4759.11"}
_BUFFER_STEPS = {
    "EUR": {"buffer_eur": "3700.50", "buffer_jpy": "0.02", "buffer_usd": "106.77"},
    "USD": {"buffer_eur": "4625.63", "buffer_jpy": "0.02", "buffer_usd": "133.46"},
}


def _minor_units_of_float(value: float | None, currency: str) -> int | None:
    """A float figure in whole minor units, as `money_parity` records it (its shortest decimal, a
    half away from zero); None for a withheld one."""
    if value is None or not math.isfinite(value):
        return None
    scaled = Decimal(repr(value)).scaleb(minor_exponent(currency))
    return int(scaled.quantize(Decimal(1), rounding=ROUND_HALF_UP))


async def _buffer_float_fold(db: AsyncSession, base: str) -> dict[str, float]:
    """The buffer as it was computed before #1849, in `base`: SQL's float `SUM` per currency over
    the buffer's accounts, each converted with the float rates (`fx.convert`), added as floats."""
    rates = await fx.load_rates(db)
    rows = await db.execute(
        select(Account.currency, func.sum(Account.balance))
        .where(*buffer._buffer_conditions())
        .group_by(Account.currency)
    )
    steps = {
        f"buffer_{code.lower()}": fx.convert(float(native), code, base, rates)
        for code, native in rows.all()
    }
    return {**steps, "total": sum(steps.values())}


async def test_the_exact_buffer_agrees_with_the_float_fold_to_the_cent(
    db_session: AsyncSession, base_currency: str
) -> None:
    await _seed_buffer(db_session)
    quotes = await fx.load_quotes(db_session)

    old = await _buffer_float_fold(db_session, base_currency)
    total, trace = await compute_buffer_in_base(db_session, base_currency, quotes)

    assert total == Money(Decimal(_BUFFER[base_currency]), base_currency)
    assert to_minor(total) == _minor_units_of_float(old["total"], base_currency)
    assert total == await money_agg.sum_by_currency_in_base(
        db_session, Account.balance, Account.currency, buffer._buffer_conditions(),
        base_currency, quotes,
    )
    assert trace.currency == base_currency
    assert trace.result == float(total.amount)
    assert trace.reconciles()
    assert {step.op for step in trace.steps} == set(_BUFFER_STEPS[base_currency])
    for step in trace.steps:
        assert step.currency == base_currency, step.op
        assert step.result == float(Decimal(_BUFFER_STEPS[base_currency][step.op])), step.op
        assert _minor_units_of_float(step.result, base_currency) == _minor_units_of_float(
            old[step.op], base_currency
        ), step.op
    jpy = next(step for step in trace.steps if step.op == "buffer_jpy")
    assert jpy.detail == {"native_currency": "JPY", "native_amount": 3.0}
    assert jpy.label == f"Sum of 3 JPY payment-account balance(s), converted to {base_currency}"


async def test_a_payment_account_without_a_quote_withholds_the_buffer_and_is_named(
    db_session: AsyncSession, base_currency: str
) -> None:
    await _seed_buffer(db_session)
    db_session.add(_account("pay_gbp", 100.0, "GBP"))
    await db_session.flush()

    old = await _buffer_float_fold(db_session, base_currency)
    total, trace = await compute_buffer_in_base(
        db_session, base_currency, await fx.load_quotes(db_session)
    )

    assert _minor_units_of_float(old["total"], base_currency) is None
    assert total is None
    assert trace.result is None
    assert "GBP" in trace.model_dump_json()


# ── The card balances due ─────────────────────────────────────────────────────────────────────────


async def _seed_cards(db: AsyncSession) -> None:
    await _seed_quotes(db)
    db.add_all(
        [
            _account("card_eur", -400.0, kind="card"),
            _account("card_usd", -300.01, "USD", kind="card"),
            *(_account(f"card_cent_{n}", -0.01, "USD", kind="card") for n in "abc"),
            _account("card_jpy", -1.0, "JPY", kind="card"),
            # A hand-kept card in credit owes nothing.
            _account("card_credit", 120.0, kind="card", is_manual=True),
        ]
    )
    await db.flush()


#: Each card's open balance in the base, converted on its own and rounded once.
_CARD_LINES = {
    "EUR": {
        "card_eur": "400.00", "card_usd": "240.01", "card_cent_a": "0.01", "card_cent_b": "0.01",
        "card_cent_c": "0.01", "card_jpy": "0.01", "card_credit": "0.00",
    },
    "USD": {
        "card_eur": "500.00", "card_usd": "300.01", "card_cent_a": "0.01", "card_cent_b": "0.01",
        "card_cent_c": "0.01", "card_jpy": "0.01", "card_credit": "0.00",
    },
}
#: The total: each currency's total converted once (300.04 dollars are 240.032 euros, 240.03).
_CARD_TOTAL = {"EUR": "640.04", "USD": "800.05"}


async def _cards_float_fold(db: AsyncSession, base: str) -> dict[str, float]:
    """The cards as they were computed before #1849, in `base`: each card's float balance negated,
    floored at zero and converted with the float rates; the total their float sum."""
    rates = await fx.load_rates(db)
    rows = await db.execute(
        select(Account.id, Account.balance, Account.currency).where(
            Account.manual_account_kind == "card"
        )
    )
    lines = {aid: fx.convert(max(0.0, -balance), code, base, rates) for aid, balance, code in rows}
    return {**lines, "total": sum(lines.values())}


async def test_each_card_line_and_the_total_agree_with_the_float_fold_to_the_cent(
    db_session: AsyncSession, base_currency: str
) -> None:
    await _seed_cards(db_session)

    old = await _cards_float_fold(db_session, base_currency)
    due = await compute_card_balances_due_in_base(
        db_session, base_currency, await fx.load_quotes(db_session)
    )

    assert due.total == Money(Decimal(_CARD_TOTAL[base_currency]), base_currency)
    assert to_minor(due.total) == _minor_units_of_float(old["total"], base_currency)
    lines = {card.account_id: card for card in due.cards}
    assert set(lines) == set(_CARD_LINES[base_currency])
    for aid, expected in _CARD_LINES[base_currency].items():
        card = lines[aid]
        assert card.amount == Money(Decimal(expected), base_currency), aid
        assert to_minor(card.amount) == _minor_units_of_float(old[aid], base_currency), aid
    assert lines["card_usd"].native_amount == Money(Decimal("300.01"), "USD")
    assert lines["card_jpy"].native_amount == Money(Decimal("1"), "JPY")
    assert lines["card_credit"].native_amount == Money(Decimal("0"), "EUR")
    assert due.unconvertible == frozenset()
    assert (due.sign_unestablished, due.never_measured) == (0, 0)


async def test_a_card_without_a_quote_keeps_its_own_figure_and_withholds_the_rest(
    db_session: AsyncSession, base_currency: str
) -> None:
    await _seed_cards(db_session)
    db_session.add(_account("card_gbp", -500.0, "GBP", kind="card"))
    await db_session.flush()

    due = await compute_card_balances_due_in_base(
        db_session, base_currency, await fx.load_quotes(db_session)
    )

    gbp = next(card for card in due.cards if card.account_id == "card_gbp")
    assert gbp.native_amount == Money(Decimal("500"), "GBP")
    assert gbp.amount is None
    assert due.total is None
    assert due.unconvertible == frozenset({"GBP"})


async def test_a_card_whose_balance_is_no_figure_is_withheld_and_counted_by_its_reason(
    db_session: AsyncSession, base_currency: str
) -> None:
    await _seed_cards(db_session)
    db_session.add_all(
        [
            _account("card_unsigned", 80.0, kind="card"),
            _account("card_absent", 0.0, kind="card", source="absent"),
        ]
    )
    await db_session.flush()

    due = await compute_card_balances_due_in_base(
        db_session, base_currency, await fx.load_quotes(db_session)
    )

    lines = {card.account_id: card for card in due.cards}
    assert lines["card_unsigned"].native_amount is None and lines["card_unsigned"].amount is None
    assert lines["card_absent"].native_amount is None and lines["card_absent"].amount is None
    assert due.total is None
    assert (due.sign_unestablished, due.never_measured) == (1, 1)
    assert due.unconvertible == frozenset()


async def test_the_card_lines_need_not_add_up_to_the_total(
    db_session: AsyncSession,
) -> None:
    """What the allocation rule would change. Three cards of one cent are 0.008 euros each, so each
    line rounds to 0.01 while their total, 0.03 dollars converted once, is 0.024 euros: 0.02. The
    float fold printed the same three lines and the same total. `money.allocate` would split the
    total over the lines instead (0.01, 0.01, 0.00), so they add up; the code keeps what it printed
    and the owner decides."""
    await _seed_quotes(db_session)
    db_session.add_all(_account(f"card_cent_{n}", -0.01, "USD", kind="card") for n in "abc")
    await db_session.flush()

    due = await compute_card_balances_due_in_base(
        db_session, "EUR", await fx.load_quotes(db_session)
    )

    assert [card.amount for card in due.cards] == [Money(Decimal("0.01"), "EUR")] * 3
    assert due.total == Money(Decimal("0.02"), "EUR")
