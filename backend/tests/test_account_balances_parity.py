"""#262 — the account split reconciles to the net-worth trace, on data that makes it hard.

THE REQUIREMENT IS RECONCILIATION, not plausibility. The dashboard's savings / not-savings halves
must add up to the `sum_accounts` step the net-worth headline is built from — the same rule the
Uncategorised bar carries in the expenses donut. A second `func.sum` over the same rows cannot
meet it: `sum_accounts` puts every row through `card_balance.measured_money` first, so a raw sum agrees
with it right up until an install owns a card.

So the fixture owns a card, an untyped account and a foreign currency, and asserts the identity
rather than a number. These tests run against the UNPATCHED `net_worth`, which is the point: if
`account_balances_in_base` already reproduces the trace step exactly, routing `net_worth` through it
cannot change behaviour.

EXACT, AND IN THE INSTALLATION'S BASE (#1849, ADR-0045). The walk reads the `balance_minor` twins
and folds each half through `fx.sum_to_base`: every currency's total converted and rounded once,
never a row. Every test here runs with EUR and with USD as the base (`base_currency`); the USD
figures are the EUR ones converted once, which the fixture's quote (2 dollars to the euro) makes
exact. The second half of the file holds the exact fold to the float fold it replaced, to the
cent, on a ledger in EUR, USD and JPY whose yen would round differently if a row were rounded on
its own or a figure rounded twice.
"""
from __future__ import annotations

import math
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money, from_minor, minor_exponent, to_minor
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import account_balances, card_balance, exact_figures, fx
from app.services.account_balances import account_balances_in_base
from app.services.net_worth import compute_net_worth_traced

pytestmark = pytest.mark.asyncio

#: What one euro is in each base the tests run with: the fixture's USD quote.
_PER_EURO = {"EUR": 1, "USD": 2}


def _acc(aid: str, balance: float, *, kind: str | None, currency: str = "EUR",
         is_manual: bool = True) -> Account:
    return Account(
        id=aid, iban=f"NL00PARI{aid[:10].ljust(10, '0')}", name=aid, balance=balance,
        currency=currency, is_active=True, is_manual=is_manual, is_own_account=True,
        manual_account_kind=kind,
    )


async def _seed(db: AsyncSession) -> None:
    db.add_all(
        [
            ExchangeRate(currency="USD", rate=0.5, source="test"),
            _acc("sav1", 20000.0, kind="savings"),
            _acc("sav2", 400.0, kind="savings", currency="USD"),   # 200 EUR
            _acc("chk1", 4200.0, kind="checking"),
            _acc("untyped", 300.0, kind=None),                     # NULL kind — must not vanish
            _acc("card1", -250.0, kind="card"),                    # a debt, signed
        ]
    )
    await db.flush()


async def _step(db: AsyncSession) -> float | None:
    _total, trace = await compute_net_worth_traced(db)
    return next((s.result for s in trace.steps if s.op == "sum_accounts"), None)


async def test_the_halves_reconcile_to_the_trace_step(
    db_session: AsyncSession, base_currency: str
) -> None:
    await _seed(db_session)

    balances = await account_balances_in_base(db_session, *await exact_figures.conversion(db_session))
    step = await _step(db_session)

    assert step is not None and balances.total is not None
    assert Decimal(repr(step)) == balances.total.amount, "the split is built from the walk the step uses"
    assert balances.savings is not None and balances.non_savings is not None
    assert balances.savings + balances.non_savings == balances.total


async def test_an_untyped_account_lands_in_a_half_rather_than_neither(
    db_session: AsyncSession, base_currency: str
) -> None:
    """`kind != 'savings'` is SQL NULL for an untyped account, so a filter pair built that way
    drops it from BOTH halves and they quietly stop adding up. Complements cannot do that."""
    await _seed(db_session)

    balances = await account_balances_in_base(db_session, *await exact_figures.conversion(db_session))

    # savings: 20000 + (400 USD @ 0.5 = 200) = 20200. Everything else: 4200 + 300 - 250 = 4250.
    # In dollars each is the euro figure converted once.
    assert balances.savings == Money(Decimal(20200 * _PER_EURO[base_currency]), base_currency)
    assert balances.non_savings == Money(Decimal(4250 * _PER_EURO[base_currency]), base_currency)
    assert balances.count == 5


async def test_an_unverified_card_withholds_both_the_half_and_the_step(
    db_session: AsyncSession, base_currency: str
) -> None:
    """A SYNCED card whose sign was never established is NaN, not a number — and it must reach the
    half and the trace step identically, or the dashboard would show a total the headline refuses."""
    await _seed(db_session)
    db_session.add(_acc("card_synced", 250.0, kind="card", is_manual=False))
    await db_session.flush()

    balances = await account_balances_in_base(db_session, *await exact_figures.conversion(db_session))
    net_worth, trace = await compute_net_worth_traced(db_session)

    assert balances.non_savings is None, "an unmeasured card poisons its own half"
    assert balances.total is None
    assert balances.savings is not None, "and only that half — savings is untouched"
    # And the headline refuses on the SAME input, with the right reason: net worth withholds
    # before the FX gate and names the unverified card, so the trace carries no steps at all.
    # The parity that matters here is that neither side invents a number.
    assert net_worth is None
    assert balances.unverified_cards == 1
    assert not [s for s in trace.steps if s.op == "sum_accounts"]


async def test_a_missing_rate_is_reported_back_for_the_trace(
    db_session: AsyncSession, base_currency: str
) -> None:
    """net_worth's trace names the currency that stopped the figure. With the walk moved out, the
    codes have to come BACK or the disclosure goes silent."""
    await _seed(db_session)
    db_session.add(_acc("gbp", 100.0, kind="checking", currency="GBP"))  # no rate seeded
    await db_session.flush()

    balances = await account_balances_in_base(db_session, *await exact_figures.conversion(db_session))

    assert "GBP" in balances.unconvertible
    assert balances.non_savings is None, "the pound is withheld, never counted as zero"
    assert balances.savings is not None


async def test_the_dollar_figures_are_the_euro_figures_converted_once(
    db_session: AsyncSession,
) -> None:
    """One ledger, its base changed from EUR to USD: each figure is the euro one converted once."""
    await _seed(db_session)
    quotes = await fx.load_quotes(db_session)

    in_euros = await account_balances.account_balances_in_base(db_session, "EUR", quotes)
    db_session.add(AppSetting(key="BASE_CURRENCY", value="USD"))
    await db_session.flush()
    in_dollars = await account_balances.account_balances_in_base(
        db_session, await fx.get_base_currency(db_session), quotes
    )

    assert in_dollars.base == "USD"
    for euros, dollars in (
        (in_euros.total, in_dollars.total),
        (in_euros.savings, in_dollars.savings),
        (in_euros.non_savings, in_dollars.non_savings),
    ):
        assert euros is not None and dollars is not None
        assert dollars == fx.to_base(euros, "USD", quotes)


# ── The exact fold against the float fold it replaced (#1849) ──────────────────────────────────
#
# Quotes as the ECB writes them: 1.25 dollars and 160 yen to the euro. Three savings accounts hold
# one yen each: their total is 0.01875 euros (0.02), where a yen rounded on its own is 0.01 and
# three of them 0.03; in dollars it is 0.0234375 (0.02), where rounding through the euro first
# gives 0.02 euros, then 0.025 dollars (0.03). The float fold never rounds, so it lands on the one
# rounding.
_QUOTES = {"USD": "1.25", "JPY": "160"}

#: Each account: its id, balance, currency, kind, whether it is hand-kept, and its balance source.
_LEDGER: tuple[tuple[str, float, str, str | None, bool, str | None], ...] = (
    ("sav_eur", 20000.0, "EUR", "savings", True, "user"),
    ("sav_usd", 400.0, "USD", "savings", True, "user"),
    ("sav_jpy_a", 1.0, "JPY", "savings", True, "user"),
    ("sav_jpy_b", 1.0, "JPY", "savings", True, "user"),
    ("sav_jpy_c", 1.0, "JPY", "savings", True, "user"),
    ("chk_eur", 4200.0, "EUR", "checking", True, "user"),
    ("untyped_eur", 300.0, "EUR", None, True, None),
    ("card_eur", -250.0, "EUR", "card", True, "user"),
    ("chk_usd", 123.45, "USD", "checking", False, "provider"),
    ("chk_jpy", 5120.0, "JPY", "checking", False, "provider"),
)

#: The figures of `_LEDGER`, as the one rounding per currency total makes them.
_EXPECTED = {
    "EUR": {"savings": "20320.02", "non_savings": "4380.76", "total": "24700.78"},
    "USD": {"savings": "25400.02", "non_savings": "5475.95", "total": "30875.97"},
}


async def _seed_ledger(
    db: AsyncSession, ledger: tuple[tuple[str, float, str, str | None, bool, str | None], ...]
) -> None:
    db.add_all(
        ExchangeRate(currency=code, rate=1.0 / float(quote), quote=quote, source="ecb")
        for code, quote in _QUOTES.items()
    )
    db.add_all(
        Account(
            id=aid, iban=f"NL00FOLD{aid[:10].ljust(10, '0')}", name=aid, balance=balance,
            currency=currency, is_active=True, is_manual=is_manual, is_own_account=True,
            manual_account_kind=kind, balance_source=source,
        )
        for aid, balance, currency, kind, is_manual, source in ledger
    )
    await db.flush()


async def _float_fold(db: AsyncSession, base: str) -> dict[str, float]:
    """The walk as it was before #1849, folded into `base`: every counted row's float figure
    (NaN where `card_balance.is_unverified` refuses it, converted with the float rates), added up
    per half as floats."""
    rates = await fx.load_rates(db)
    rows = await db.execute(
        select(
            Account.balance, Account.currency, Account.manual_account_kind, Account.is_manual,
            Account.balance_source,
        ).where(Account.counts_in_totals())
    )
    savings = non_savings = 0.0
    for balance, currency, kind, is_manual, source in rows.all():
        unverified = card_balance.is_unverified(balance, kind, is_manual=is_manual, source=source)
        figure = fx.convert(math.nan if unverified else balance, currency, base, rates)
        if kind == "savings":
            savings += figure
        else:
            non_savings += figure
    return {"savings": savings, "non_savings": non_savings, "total": savings + non_savings}


def _minor_units_of_float(value: float, currency: str) -> int | None:
    """A float figure in whole minor units, as `money_parity` records it (its shortest decimal, a
    half away from zero); None for a withheld one."""
    if not math.isfinite(value):
        return None
    scaled = Decimal(repr(value)).scaleb(minor_exponent(currency))
    return int(scaled.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _figures(balances: account_balances.BaseBalances) -> dict[str, Money | None]:
    return {
        "savings": balances.savings, "non_savings": balances.non_savings, "total": balances.total,
    }


async def test_the_exact_fold_agrees_with_the_float_fold_to_the_cent(
    db_session: AsyncSession, base_currency: str
) -> None:
    await _seed_ledger(db_session, _LEDGER)

    old = await _float_fold(db_session, base_currency)
    new = await account_balances.account_balances_in_base(
        db_session, base_currency, await fx.load_quotes(db_session)
    )

    assert new.base == base_currency
    for name, figure in _figures(new).items():
        assert figure is not None, name
        assert figure.currency == base_currency
        assert to_minor(figure) == _minor_units_of_float(old[name], base_currency), name
        assert figure == Money(Decimal(_EXPECTED[base_currency][name]), base_currency), name
    assert new.savings is not None and new.non_savings is not None
    assert new.total == new.savings + new.non_savings
    assert (new.count, new.unverified_cards, new.unconvertible) == (10, 0, frozenset())


async def test_a_withheld_figure_is_withheld_on_both_sides(
    db_session: AsyncSession, base_currency: str
) -> None:
    """A pound with no quote in the savings half and a synced card with no established sign in the
    other: the float fold is NaN in both halves and the exact fold withholds both, never a zero."""
    await _seed_ledger(
        db_session,
        (*_LEDGER,
         ("sav_gbp", 50.0, "GBP", "savings", True, "user"),
         ("card_synced", 80.0, "EUR", "card", False, "provider")),
    )

    old = await _float_fold(db_session, base_currency)
    new = await account_balances.account_balances_in_base(
        db_session, base_currency, await fx.load_quotes(db_session)
    )

    for name, figure in _figures(new).items():
        assert _minor_units_of_float(old[name], base_currency) is None, name
        assert figure is None, name
    assert new.unconvertible == frozenset({"GBP"})
    assert new.unverified_cards == 1


async def test_a_base_without_a_quote_withholds_what_is_not_in_it(
    db_session: AsyncSession,
) -> None:
    """Dollars as the base and no dollar quote: nothing in another currency has a figure, and the
    codes that could not be converted come back for the trace."""
    await _seed_ledger(db_session, _LEDGER)
    quotes = {code: quote for code, quote in (await fx.load_quotes(db_session)).items() if code != "USD"}

    new = await account_balances.account_balances_in_base(db_session, "USD", quotes)

    assert new.savings is None and new.non_savings is None and new.total is None
    assert new.unconvertible == frozenset({"EUR", "JPY"})


# ── The running balance: the same walk, on the twins (#1849) ──────────────────────────────────


async def test_the_running_balance_walks_the_twins_in_the_accounts_currency(
    db_session: AsyncSession, base_currency: str
) -> None:
    """Each older booking reads the newer one's figure less that booking's amount, exactly, in the
    account's own currency whatever the base."""
    db_session.add(_acc("walk_jpy", 10000.0, kind="checking", currency="JPY", is_manual=False))
    db_session.add(_acc("walk_eur", 1000.1, kind="checking", is_manual=False))
    await db_session.flush()
    for aid, currency, amounts in (
        ("walk_jpy", "JPY", (3000.0, -1234.0, -1.0)),
        ("walk_eur", "EUR", (0.1, 0.2, -0.3, 500.05)),
    ):
        db_session.add_all(
            Transaction(
                id=f"{aid}_{day}", account_id=aid, booking_date=date(2026, 9, day), amount=amount,
                currency=currency, is_internal_transfer=False, is_manual_override=False,
            )
            for day, amount in enumerate(amounts, start=1)
        )
    await db_session.flush()

    for aid, currency, stored, amounts in (
        ("walk_jpy", "JPY", "10000", ("3000", "-1234", "-1")),
        ("walk_eur", "EUR", "1000.10", ("0.10", "0.20", "-0.30", "500.05")),
    ):
        bookings = [(date(2026, 9, day), f"{aid}_{day}") for day in range(1, len(amounts) + 1)]
        exact = await account_balances.running_balances_exact(db_session, aid, bookings)
        assert exact is not None
        assert exact.currency == currency

        left = Money(Decimal(stored), currency)
        for day in range(len(amounts), 0, -1):
            txn_id = f"{aid}_{day}"
            assert exact.after[txn_id] == left, txn_id
            left = left - Money(Decimal(amounts[day - 1]), currency)


async def test_a_booking_without_a_twin_ends_the_walk(db_session: AsyncSession) -> None:
    """A row whose twin is NULL (no whole minor amount) cannot be taken off the balance: the rows it
    stands between withhold, never read as if it were zero."""
    db_session.add(_acc("walk_gap", 100.0, kind="checking", is_manual=False))
    await db_session.flush()
    db_session.add_all(
        Transaction(
            id=f"gap_{day}", account_id="walk_gap", booking_date=date(2026, 9, day), amount=amount,
            currency="EUR", is_internal_transfer=False, is_manual_override=False,
        )
        for day, amount in ((1, 10.0), (2, 20.0), (3, 30.0))
    )
    await db_session.flush()
    await db_session.execute(
        update(Transaction).where(Transaction.id == "gap_2").values(amount=math.inf)
    )

    exact = await account_balances.running_balances_exact(
        db_session, "walk_gap", [(date(2026, 9, 1), "gap_1"), (date(2026, 9, 2), "gap_2")]
    )

    assert exact is not None
    assert exact.after["gap_2"] == from_minor(7000, "EUR"), "100 less the newer 30"
    assert exact.after["gap_1"] is None, "reached only across the row without a twin"
