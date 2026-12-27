"""#1999 — net worth is folded one way: on a past day as today, and on the balance statement as on the
dashboard.

Live net worth folds per step: the accounts' savings half and the rest, the investments, the
wallets, the assets and the debts, each currency's total in a step converted once
(`net_worth.compute_net_worth_in_base`). A day before the first snapshot folded every leg at once,
so one currency held in two steps was rounded once there and twice today, and the chart drew a
change of a minor unit that never happened. The balance statement converted each
of its lines on its own, so one currency on two lines of a step made total assets less total
liabilities a minor unit off the net worth printed under them, and the copilot's holdings said the
same (BH-24). Its lines are now each step's figure spread over them.

The amounts: 10.02 in the other currency is 8.016 euros (8.02) at a dollar quote of 1.25, or
12.525 dollars (12.53); two of them are 16.032 (16.03) or 25.05.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.core.timezone import today_local
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.investment import Investment
from app.services import assistant_agent, exact_figures
from app.services.net_worth import compute_net_worth_in_base
from app.services.net_worth_history import net_worth_on
from app.services.report_planner import _net_worth_breakdown_in_base
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency


def _other(base: str) -> str:
    return "USD" if base == "EUR" else "EUR"


def _account(aid: str, currency: str, balance: float, kind: str | None, since: date) -> Account:
    return Account(
        id=aid, iban=f"NL00ONEF{aid[-6:].upper():0>10}", name=aid, balance=balance,
        currency=currency, is_active=True, is_manual=True, is_own_account=True,
        manual_account_kind=kind, balance_source="user", balance_as_of=since,
        created_at=datetime.combine(since, datetime.min.time()),
    )


@pytest.mark.asyncio
async def test_a_day_before_the_snapshots_folds_as_today_does(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """A savings account, a current account and a holding, 10.02 each in the other currency."""
    other = _other(base_currency.code)
    since = today_local() - timedelta(days=60)
    db_session.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db_session.add_all([
        _account("acc_onef_sav", other, 10.02, "savings", since),
        _account("acc_onef_cur", other, 10.02, None, since),
        Investment(id="inv_onef", name="Fund", currency=other, current_value=10.02, is_active=True,
                   last_valued=datetime.combine(since, datetime.min.time()),
                   created_at=datetime.combine(since, datetime.min.time())),
    ])
    await db_session.commit()

    live, _trace = await compute_net_worth_in_base(db_session)
    then = await net_worth_on(db_session, today_local() - timedelta(days=30))

    assert live is not None and then.computed
    assert str(live.amount) == {"EUR": "24.06", "USD": "37.59"}[base_currency.code]
    assert then.figure == live


async def _statement(db: AsyncSession, base: str, *accounts: tuple[str, float, str | None]) -> dict:
    other = _other(base)
    since = today_local() - timedelta(days=5)
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add_all(
        _account(f"acc_onef_{n}", other, balance, kind, since)
        for n, (_label, balance, kind) in enumerate(accounts)
    )
    await db.commit()
    return await _net_worth_breakdown_in_base(db)


@pytest.mark.parametrize(
    "accounts",
    [
        # One currency on two asset lines of the accounts' step: cash and broker cash.
        ({"EUR": (("cash", 10.02, None), ("broker", 10.02, "broker")),
          "USD": (("cash", 10.02, None), ("broker", 10.02, "broker"))}),
        # One currency on both sides of it: cash held and a card owed.
        ({"EUR": (("cash", 10.02, None), ("card", -5.03, "card")),
          "USD": (("cash", 10.02, None), ("card", -5.01, "card"))}),
    ],
    ids=["two-asset-lines", "asset-and-debt"],
)
@pytest.mark.asyncio
async def test_the_statement_adds_up_to_the_net_worth_under_it(
    db_session: AsyncSession, base_currency: BaseCurrency, accounts: dict
) -> None:
    sheet = await _statement(db_session, base_currency.code, *accounts[base_currency.code])
    live, _trace = await compute_net_worth_in_base(db_session)

    assert sheet["net_worth"] == live
    assert sheet["total_assets"] - sheet["total_liabilities"] == sheet["net_worth"]
    # Each line is within a minor unit of its own figure: the spread moves no money between them.
    assert sum((v.amount for _l, v in sheet["asset_lines"]), Decimal(0)) == sheet["total_assets"].amount

    holdings = await assistant_agent._holdings(db_session, today_local())
    assert holdings["net_worth"] == live
    assert holdings["total_assets"] - holdings["total_liabilities"] == holdings["net_worth"]


@pytest.mark.parametrize(
    ("total", "lines", "parts"),
    [
        # One sign: the V8 spread itself.
        ("16.03", ["8.016", "8.016"], ["8.02", "8.01"]),
        # Both signs: rounded down, then the unit the total still lacks to the line furthest above
        # its part (8.016 holds 8.01, 0.006 short; -4.024 holds -4.03, 0.006 short too: the earlier).
        ("3.99", ["8.016", "-4.024"], ["8.02", "-4.03"]),
        # A unit too many (two currencies each rounded down) is taken from the line furthest below
        # its part (8.0101 holds 8.01, -4.0001 holds -4.01); a zero line stays zero.
        ("3.99", ["8.0101", "0", "-4.0001"], ["8.00", "0.00", "-4.01"]),
    ],
)
def test_a_signed_spread_adds_up_to_its_total(total: str, lines: list[str], parts: list[str]) -> None:
    spread = exact_figures.spread_signed(Money(Decimal(total), "EUR"), [Fraction(v) for v in lines])
    assert [str(p.amount) for p in spread] == parts
    assert sum((p.amount for p in spread), Decimal(0)) == Decimal(total)
