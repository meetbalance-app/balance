"""`financial_health` on `Money`: the score's money inputs exact, the score a float (#1849, #1811).

The well-being score has four money inputs: the month's fixed costs and the income of the last
month the ledger saw whole (the fixed-cost ratio), the net worth (the sign branch) and the net-worth
line (the trend). They were floats (ADR-0003), divided and compared as floats. They are `Money` in
the installation's base now (ADR-0045): the endpoint reads each from the surface the score has
always read it from, once (`from_unconverted`), and the score divides them exactly. What it
publishes stays a float, by ADR-0045 (decision 7): a ratio, a percentage, a score.

The table below holds every part's score to the float scoring as it stood before #1849 (frozen
here): incomes and net worths on the cent grid, fixed costs and later net worths a cent or two
either side of every band's edge, and a spread of ordinary ratios. Every score is the same except
where the exact ratio lies ON an edge: there the float quotient of two amounts that are not
binary fractions landed a hair past it, and the part scored a band lower (750.21 of 2,500.70 is
exactly 30 %, a float 0.30000000000000004, so 20 where the band's `<=` says 25). Those cases are
named and counted. The parity on the two demo households (the score and every money input equal,
before and after) was measured outside the suite, on the databases `money_parity.py seed` builds.

Each test that builds amounts runs with EUR and with USD as the base (`base_currency`): every input
is in the base, so no score moves with it.
"""
from __future__ import annotations

import math
from datetime import timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import CurrencyMismatchError, Money
from app.core.timezone import now_utc, today_local
from app.models.account import Account
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.services import financial_health

#: Incomes of the last whole month, and net worths at the start of the line, on the cent grid.
_AMOUNTS = ("75.00", "999.99", "1000.00", "2500.70", "2560.35", "3210.45", "4000.00", "12345.67")
#: The fixed-cost bands' upper edges (`ratio <= edge`), and the trend's lower ones (`trend >= edge`).
_COST_EDGES = (Decimal("0.3"), Decimal("0.4"), Decimal("0.5"), Decimal("0.65"))
_TREND_EDGES = (Decimal("0.05"), Decimal("0.02"), Decimal("0"), Decimal("-0.02"))
#: Ratios between the edges, and a few far from them.
_ORDINARY = (Decimal("0.1"), Decimal("0.35"), Decimal("0.45"), Decimal("0.6"), Decimal("0.9"), Decimal("1.7"))
_CENTS = (-2, -1, 0, 1, 2)


def _money(text: str | Decimal, currency: str) -> Money:
    return Money(Decimal(text), currency)


def _near(amount: Decimal, ratios: tuple[Decimal, ...]) -> list[Decimal]:
    """`amount` times each ratio, to the cent, and a cent or two either side."""
    cent = Decimal("0.01")
    return sorted({(amount * ratio).quantize(cent) + cent * step for ratio in ratios for step in _CENTS})


def _scores(**inputs: Any) -> dict[str, float]:
    result = financial_health.compute_financial_health(
        goals=[], budget_usages=[], recurring_count=3, net_worth_delta_pct=None,
        net_worth_delta_spans_time=False, trend_spans_a_month=True,
        **{"monthly_recurring": None, "observed_month_income": None, "net_worth": None,
           "nw_balances": [], **inputs},
    )
    return {c.key: c.score for c in result.components if c.available}


# ── The float scoring as it stood before #1849 ──────────────────────────────────────────────────


def _float_fixed_costs(recurring: float, income: float) -> float:
    ratio = recurring / income
    return 25.0 if ratio <= 0.3 else 20.0 if ratio <= 0.4 else 14.0 if ratio <= 0.5 else (
        8.0 if ratio <= 0.65 else 2.0
    )


def _float_trend(oldest: float, latest: float) -> float:
    trend = (latest - oldest) / abs(oldest) if oldest != 0 else (1.0 if latest > 0 else -1.0)
    return 25.0 if trend >= 0.05 else 20.0 if trend >= 0.02 else 15.0 if trend >= 0 else (
        8.0 if trend >= -0.02 else 2.0
    )


# ── The tests ───────────────────────────────────────────────────────────────────────────────────


async def test_the_fixed_cost_part_scores_as_the_float_did_off_its_edges(
    db_session: AsyncSession, base_currency: str
) -> None:
    pairs = 0
    on_an_edge: list[tuple[Decimal, Decimal]] = []
    for text in _AMOUNTS:
        income = Decimal(text)
        for recurring in _near(income, (*_COST_EDGES, *_ORDINARY)):
            pairs += 1
            exact = _scores(monthly_recurring=_money(recurring, base_currency),
                            observed_month_income=_money(income, base_currency))["fixed_costs"]
            floats = _float_fixed_costs(float(recurring), float(income))
            if exact != floats:
                # Only a ratio exactly on an edge, which the float quotient put past it.
                assert recurring / income in _COST_EDGES, (recurring, income)
                assert floats < exact
                on_an_edge.append((recurring, income))
    # 8 incomes, 10 ratios, 5 cents: on an edge and off it the same score, but for 750.21 of
    # 2,500.70 (30 %) and 1,024.14 of 2,560.35 (40 %), whose float quotients lie past the edge.
    assert pairs == 8 * 10 * 5
    assert on_an_edge == [(Decimal("750.21"), Decimal("2500.70")), (Decimal("1024.14"), Decimal("2560.35"))]


async def test_the_trend_scores_as_the_float_did_off_its_edges(
    db_session: AsyncSession, base_currency: str
) -> None:
    pairs = 0
    on_an_edge: list[tuple[Decimal, Decimal]] = []
    for text in _AMOUNTS:
        for oldest in (Decimal(text), -Decimal(text)):
            for latest in _near(oldest, tuple(1 + edge for edge in (*_TREND_EDGES, *_ORDINARY))):
                pairs += 1
                exact = _scores(nw_balances=[_money(oldest, base_currency), _money(latest, base_currency)])["networth"]
                floats = _float_trend(float(oldest), float(latest))
                if exact != floats:
                    assert (latest - oldest) / abs(oldest) in _TREND_EDGES, (oldest, latest)
                    assert floats < exact
                    on_an_edge.append((oldest, latest))
    # 8 starts, both signs, 10 trends, 5 cents: every score the same. A trend exactly on an edge
    # whose float lies past it is the next tests'.
    assert pairs == 8 * 2 * 10 * 5
    assert on_an_edge == []


@pytest.mark.parametrize(
    ("recurring", "income", "exact", "floats"),
    [("750.21", "2500.70", 25.0, 20.0), ("1024.14", "2560.35", 20.0, 14.0),
     ("1625.13", "2500.20", 8.0, 2.0), ("1350.00", "4500.00", 25.0, 25.0)],
)
def test_a_fixed_cost_ratio_exactly_on_a_band_edge_is_inside_it(
    recurring: str, income: str, exact: float, floats: float
) -> None:
    """750.21 of 2,500.70 is 30 % to the cent, and `ratio <= 0.3` scores it 25. As floats the
    quotient is 0.30000000000000004 and it scored 20. Whole amounts (1,350 of 4,500) are binary
    fractions and divided exactly before as well."""
    scores = _scores(monthly_recurring=_money(recurring, "EUR"), observed_month_income=_money(income, "EUR"))
    assert scores["fixed_costs"] == exact
    assert _float_fixed_costs(float(recurring), float(income)) == floats


@pytest.mark.parametrize(
    ("oldest", "latest", "exact", "floats"),
    [("10000.20", "10500.21", 25.0, 20.0), ("10002.50", "10202.55", 20.0, 15.0),
     ("10000.50", "9800.49", 8.0, 2.0)],
)
def test_a_trend_exactly_on_a_band_edge_is_inside_it(
    oldest: str, latest: str, exact: float, floats: float
) -> None:
    """10,000.20 to 10,500.21 is 5 % to the cent; the float difference over the start came out
    0.0499999… and scored 20 where `trend >= 0.05` says 25."""
    scores = _scores(nw_balances=[_money(oldest, "USD"), _money(latest, "USD")])
    assert scores["networth"] == exact
    assert _float_trend(float(oldest), float(latest)) == floats


def test_the_sign_branch_and_the_published_measurements() -> None:
    """The sign of an exact net worth, and what the score publishes: floats, as before."""
    plus = financial_health.compute_financial_health(
        goals=[], budget_usages=[], monthly_recurring=_money("300.00", "EUR"), recurring_count=3,
        net_worth_delta_pct=None, net_worth=_money("0.01", "EUR"),
        observed_month_income=_money("1000.00", "EUR"), nw_balances=[],
        net_worth_delta_spans_time=False, trend_spans_a_month=False,
    )
    networth = next(c for c in plus.components if c.key == "networth")
    fixed = next(c for c in plus.components if c.key == "fixed_costs")
    assert (networth.score, networth.detail) == (15.0, {"branch": "sign", "net_worth": 0.01})
    assert (fixed.score, fixed.measured, fixed.detail) == (25.0, 0.3, {"ratio": 0.3})
    assert isinstance(fixed.measured, float)
    assert _scores(net_worth=_money("-0.01", "EUR"))["networth"] == 2.0
    assert "networth" not in _scores(net_worth=_money("0.00", "EUR"))


def test_two_currencies_do_not_divide() -> None:
    """Every input is in the base; a ratio of two currencies is a mistake upstream, not a score."""
    with pytest.raises(CurrencyMismatchError):
        _scores(monthly_recurring=_money("300.00", "USD"), observed_month_income=_money("1000.00", "EUR"))
    with pytest.raises(CurrencyMismatchError):
        _scores(nw_balances=[_money("1000.00", "EUR"), _money("1100.00", "USD")])


def test_a_figure_from_a_module_not_converted_yet_is_read_once() -> None:
    """The endpoint's inputs arrive as floats from surfaces ADR-0003 still governs. Each is read
    into the base once: the shortest decimal that reads back as the float, to the minor unit, a
    half away from zero. A withheld figure (None, or a NaN not yet turned into None) stays
    withheld. A fixed-cost total of 300.004 is 300.00, so of 1,000.00 it is 30 % and scores 25,
    where the float's 0.300004 scored 20."""
    read = financial_health.from_unconverted
    assert read(1234.56, "EUR") == _money("1234.56", "EUR")
    assert read(0.1 + 0.2, "USD") == _money("0.30", "USD")
    assert read(1234.5, "JPY") == _money("1235", "JPY")
    assert read(-2.675, "EUR") == _money("-2.68", "EUR")
    assert read(3, "EUR") == _money("3.00", "EUR")
    assert [read(value, "EUR") for value in (None, math.nan, math.inf, True)] == [None] * 4

    total = read(300.004, "EUR")
    assert _scores(monthly_recurring=total, observed_month_income=_money("1000.00", "EUR"))["fixed_costs"] == 25.0
    assert _float_fixed_costs(300.004, 1000.0) == 20.0


async def test_the_endpoint_hands_the_score_money_in_the_base(
    db_session: AsyncSession, base_currency: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The four money inputs reach the score as `Money` in the installation's base, or withheld."""
    from app.api.v1.endpoints.dashboard import get_financial_health

    # Added now on Python's clock: SQLite's default stays behind under --travel-to, and the history
    # then walks the account back a year before the stand (#1929).
    db_session.add(Account(id="acc_health", iban="NL00HLTH0000018490", name="Current", balance=1234.56,
                           currency=base_currency, is_active=True, is_manual=True, is_own_account=True,
                           created_at=now_utc()))
    # A stand a month ago, so the line has a stored point beside today's live one.
    db_session.add(NetWorthSnapshot(snapshot_date=today_local() - timedelta(days=30), total_balance=1000.1))
    await db_session.commit()
    seen: dict[str, Any] = {}
    compute = financial_health.compute_financial_health

    def spy(**kwargs: Any) -> Any:
        seen.update(kwargs)
        return compute(**kwargs)

    monkeypatch.setattr(financial_health, "compute_financial_health", spy)
    await get_financial_health(from_date=None, to_date=None, db=db_session)

    assert seen["net_worth"] == _money("1234.56", base_currency)
    assert seen["monthly_recurring"] == _money("0", base_currency)
    assert seen["observed_month_income"] is None
    assert seen["nw_balances"] == [_money("1000.10", base_currency), _money("1234.56", base_currency)]


@pytest.mark.parametrize(
    ("amount", "currency", "score"),
    [("-123456", "JPY", 2.0), ("12.345", "KWD", 15.0), ("-0.01", "USD", 2.0), ("98765.43", "EUR", 15.0)],
)
def test_the_sign_branch_carries_the_number_of_the_exact_net_worth(amount: str, currency: str, score: float) -> None:
    """The detail's net worth is the float of the exact figure, at its currency's decimals (#1852)."""
    networth = financial_health._networth_score(
        [], None, _money(amount, currency), delta_spans_time=False, trend_spans_a_month=False
    )
    assert (networth.score, networth.detail) == (score, {"branch": "sign", "net_worth": float(amount)})
    assert isinstance(networth.detail["net_worth"], float)
