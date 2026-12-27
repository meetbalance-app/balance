"""Net worth, exact and in the installation's base: parity with the float fold (#1849, #1811).

`net_worth.compute_net_worth_in_base` reads the money twins (`balance_minor`, `current_value_minor`,
`balance_eur_minor`) and folds every step through `fx.sum_to_base`: each currency's total converted
and rounded once, never a row, into the base `fx.get_base_currency` reads. The float
`compute_net_worth_traced` stays for the callers not converted yet and returns that exact figure
as a float. This file holds the exact figure and every trace step to the float fold they replaced,
to the cent, on a ledger in EUR, USD and JPY, with EUR and with USD as the base.

THE LEDGER'S YEN are chosen to tell one rounding from two: three single yen of debt are 0.01875
euros (0.02), 0.03 when each yen is rounded on its own; in dollars 0.0234375 (0.02), 0.03 when
the euros are rounded first. The same three yen sit on the accounts' side, so the float fold, which
never rounds, lands on the same cent as the exact one.
"""
from __future__ import annotations

import math
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, minor_exponent, to_minor
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.crypto_wallet import CryptoWallet
from app.models.exchange_rate import ExchangeRate
from app.models.investment import Investment
from app.models.manual_asset import LIABILITY_KINDS, ManualAsset
from app.schemas.figure_trace import OP_CARD_SIGN_UNESTABLISHED
from app.services import card_balance, fx
from app.services.net_worth import compute_net_worth_in_base, compute_net_worth_traced

_QUOTES = {"USD": "1.25", "JPY": "160"}

_STEPS = (
    "sum_accounts", "sum_investments", "sum_crypto", "sum_manual_assets",
    "subtract_manual_liabilities",
)


def _account(aid: str, balance: float, currency: str, kind: str | None = "checking",
             *, is_manual: bool = False) -> Account:
    return Account(
        id=aid, iban=f"NL00NWPA{aid[:10].ljust(10, '0')}", name=aid, balance=balance,
        currency=currency, is_active=True, is_manual=is_manual, is_own_account=True,
        manual_account_kind=kind, balance_source="user" if is_manual else "provider",
    )


def _investment(iid: str, value: float, currency: str, *, active: bool = True) -> Investment:
    return Investment(
        id=iid, name=iid, kind="etf", current_value=value, currency=currency, is_active=active
    )


def _asset(aid: str, kind: str, value: float, currency: str) -> ManualAsset:
    return ManualAsset(id=aid, name=aid, kind=kind, current_value=value, currency=currency,
                       is_active=True)


def _wallet(wid: str, stored: float, *, active: bool = True) -> CryptoWallet:
    return CryptoWallet(
        id=wid, label=wid, blockchain="BTC", address=f"bc1q{wid}", balance_native=0.01,
        balance_eur=stored, is_active=active, last_synced_at=datetime(2026, 9, 29, 12),
    )


async def _seed_quotes(db: AsyncSession) -> None:
    db.add_all(
        ExchangeRate(currency=code, rate=1.0 / float(quote), quote=quote, source="ecb")
        for code, quote in _QUOTES.items()
    )


async def _seed_ledger(db: AsyncSession) -> None:
    await _seed_quotes(db)
    db.add_all(
        [
            _account("acc_eur", 2500.0, "EUR"),
            _account("acc_usd", 123.45, "USD"),
            *(_account(f"acc_jpy_{n}", 1.0, "JPY", "savings", is_manual=True) for n in "abc"),
            _investment("inv_eur", 10000.0, "EUR"),
            _investment("inv_usd", 800.0, "USD"),
            _investment("inv_jpy", 16000.0, "JPY"),
            _investment("inv_sold", 999.0, "USD", active=False),
            _wallet("wal_btc", 1000.0),
            _wallet("wal_old", 5.0, active=False),
            _asset("house", "property", 300000.0, "EUR"),
            _asset("car", "vehicle", 5000.0, "USD"),
            _asset("mortgage", "mortgage", 200000.0, "EUR"),
            _asset("loan", "loan", 2000.0, "USD"),
            *(_asset(f"credit_jpy_{n}", "credit", 1.0, "JPY") for n in "abc"),
        ]
    )
    await db.flush()


#: `_seed_ledger`'s net worth, as the one rounding per currency total makes it.
_EXPECTED = {"EUR": "116738.76", "USD": "145673.45"}


async def _float_fold(db: AsyncSession, base: str) -> dict[str, float]:
    """Net worth as it was computed before #1849, folded into `base`: every row's float converted
    with the float rates (`fx.convert`), every step and the total added up as floats."""
    rates = await fx.load_rates(db)

    def to_base(amount: float, currency: str) -> float:
        return fx.convert(amount, currency, base, rates)

    accounts = await db.execute(
        select(
            Account.balance, Account.currency, Account.manual_account_kind, Account.is_manual,
            Account.balance_source,
        ).where(Account.counts_in_totals())
    )
    investments = await db.execute(
        select(Investment.current_value, Investment.currency).where(Investment.is_active.is_(True))
    )
    wallets = await db.execute(
        select(CryptoWallet.balance_eur).where(CryptoWallet.is_active.is_(True))
    )
    assets = (
        await db.execute(
            select(ManualAsset.kind, ManualAsset.current_value, ManualAsset.currency).where(
                ManualAsset.is_active.is_(True)
            )
        )
    ).all()
    steps = {
        "sum_accounts": sum(
            to_base(math.nan if card_balance.is_unverified(b, k, is_manual=m, source=s) else b, c)
            for b, c, k, m, s in accounts.all()
        ),
        "sum_investments": sum(to_base(v, c) for v, c in investments.all()),
        "sum_crypto": sum(stored for (stored,) in wallets.all()),
        "sum_manual_assets": sum(
            to_base(v, c) for k, v, c in assets if k not in LIABILITY_KINDS
        ),
        "subtract_manual_liabilities": -sum(
            to_base(v, c) for k, v, c in assets if k in LIABILITY_KINDS
        ),
    }
    return {**steps, "total": sum(steps.values())}


def _minor_units_of_float(value: float | None, currency: str) -> int | None:
    """A float figure in whole minor units, as `money_parity` records it (its shortest decimal, a
    half away from zero); None for a withheld one."""
    if value is None or not math.isfinite(value):
        return None
    scaled = Decimal(repr(value)).scaleb(minor_exponent(currency))
    return int(scaled.quantize(Decimal(1), rounding=ROUND_HALF_UP))


async def test_the_exact_net_worth_agrees_with_the_float_fold_to_the_cent(
    db_session: AsyncSession, base_currency: str
) -> None:
    await _seed_ledger(db_session)

    old = await _float_fold(db_session, base_currency)
    total, trace = await compute_net_worth_in_base(db_session)

    assert total == Money(Decimal(_EXPECTED[base_currency]), base_currency)
    assert to_minor(total) == _minor_units_of_float(old["total"], base_currency)
    assert [step.op for step in trace.steps] == list(_STEPS)
    for step in trace.steps:
        assert step.currency == base_currency, step.op
        assert _minor_units_of_float(step.result, base_currency) == _minor_units_of_float(
            old[step.op], base_currency
        ), step.op
    assert trace.currency == base_currency
    assert trace.result == float(total.amount)
    assert trace.reconciles()


async def test_the_float_view_is_the_exact_figure(
    db_session: AsyncSession, base_currency: str
) -> None:
    """What the callers not converted yet read is the exact figure as a float, not a second fold."""
    await _seed_ledger(db_session)

    value, trace = await compute_net_worth_traced(db_session)

    assert value == float(Decimal(_EXPECTED[base_currency]))
    assert trace.result == value
    assert trace.currency == base_currency


# An exact ledger: every currency total converts to a whole cent in either base, so the dollar
# figure is the euro one converted once, to the cent (the ledger above has yen that do not).
async def _seed_exact(db: AsyncSession) -> None:
    await _seed_quotes(db)
    db.add_all(
        [
            _account("acc_eur", 2500.0, "EUR"),
            _account("acc_usd", 400.0, "USD"),
            _investment("inv_eur", 10000.0, "EUR"),
            _investment("inv_usd", 800.0, "USD"),
            _investment("inv_jpy", 16000.0, "JPY"),
            _asset("house", "property", 300000.0, "EUR"),
            _asset("mortgage", "mortgage", 200000.0, "EUR"),
            _asset("loan", "loan", 2000.0, "USD"),
        ]
    )
    await db.flush()


#: `_seed_exact`'s steps in euros; in dollars each is 1.25 times as much.
_EXACT_STEPS_EUR = {
    "sum_accounts": Decimal("2820.00"),
    "sum_investments": Decimal("10740.00"),
    "sum_crypto": Decimal("0.00"),
    "sum_manual_assets": Decimal("300000.00"),
    "subtract_manual_liabilities": Decimal("-201600.00"),
}
_PER_EURO = {"EUR": Decimal(1), "USD": Decimal("1.25")}


async def test_each_step_is_in_the_base_and_the_dollars_are_the_euros_converted_once(
    db_session: AsyncSession, base_currency: str
) -> None:
    await _seed_exact(db_session)

    total, trace = await compute_net_worth_in_base(db_session)

    per_euro = _PER_EURO[base_currency]
    assert total == Money(Decimal("111960.00") * per_euro, base_currency)
    assert {step.op: step.result for step in trace.steps} == {
        op: float(euros * per_euro) for op, euros in _EXACT_STEPS_EUR.items()
    }


async def test_the_dollar_figure_is_the_euro_figure_converted_once(
    db_session: AsyncSession,
) -> None:
    """One ledger, its base changed from EUR to USD."""
    await _seed_exact(db_session)
    in_euros, _trace = await compute_net_worth_in_base(db_session)
    db_session.add(AppSetting(key="BASE_CURRENCY", value="USD"))
    await db_session.flush()

    in_dollars, _trace = await compute_net_worth_in_base(db_session)

    assert in_euros is not None and in_dollars is not None
    assert in_dollars == fx.to_base(in_euros, "USD", await fx.load_quotes(db_session))


async def test_a_wallet_is_counted_in_the_base_its_value_is_stored_in(
    db_session: AsyncSession, base_currency: str
) -> None:
    """A wallet's stored value is in the installation's base (its twin is, #1847; ADR-0045
    decision 6: the base is fixed once there is data), so it is added as it is, never converted."""
    await _seed_quotes(db_session)
    db_session.add(_wallet("wal_btc", 1234.56))
    await db_session.flush()

    total, trace = await compute_net_worth_in_base(db_session)

    assert total == Money(Decimal("1234.56"), base_currency)
    crypto = next(step for step in trace.steps if step.op == "sum_crypto")
    assert crypto.result == 1234.56 and crypto.currency == base_currency


async def test_a_currency_without_a_quote_withholds_the_figure_and_is_named(
    db_session: AsyncSession, base_currency: str
) -> None:
    await _seed_ledger(db_session)
    db_session.add(_investment("inv_gbp", 100.0, "GBP"))
    await db_session.flush()

    old = await _float_fold(db_session, base_currency)
    total, trace = await compute_net_worth_in_base(db_session)
    value, _view_trace = await compute_net_worth_traced(db_session)

    assert _minor_units_of_float(old["total"], base_currency) is None
    assert total is None and value is None
    assert trace.result is None
    assert "GBP" in trace.model_dump_json()


async def test_a_card_without_an_established_sign_withholds_before_any_rate(
    db_session: AsyncSession, base_currency: str
) -> None:
    await _seed_ledger(db_session)
    db_session.add(_account("card_synced", 80.0, "EUR", "card"))
    db_session.add(_investment("inv_gbp", 100.0, "GBP"))
    await db_session.flush()

    total, trace = await compute_net_worth_in_base(db_session)

    assert total is None
    assert trace.result is None
    assert [step.op for step in trace.steps] == [OP_CARD_SIGN_UNESTABLISHED]
