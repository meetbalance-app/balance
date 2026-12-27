"""The Insights page's rules in exact money: parity with the float rules (#1849, #1811).

`insights.normal_of`, `band_of`, the findings 01 to 03 and the savings rate take series of `Money`
in the base since #1849 (ADR-0045). A normal is the one figure they divide: the exact mean rounded
once, a half away from zero. A difference from it is decided in whole minor units of the base,
where the float rule asked for more than half a cent; a ratio (a percentage, the streak's 106 %) is
taken against the exact mean (`mean_of`), where the float rule took the float mean.

This file holds the exact rules to the float rules as they stood before #1849 (frozen below), over
a seeded table of series, with EUR and with USD as the base: every figure to the cent as
`money_parity` records a float (its shortest decimal, a half away from zero), every percentage to
float noise, and every DECISION — which category is 01, 02 and 03, how long a streak runs —
equal. Where the two part, the case is named and must be one of the two kinds `_why` knows:

  * HALF: an exact mean lies on half a minor unit. The float mean of whole cents lands a hair to
    either side of it and was rounded (by `money_parity`, or by the reader's eye) whichever way the
    noise fell; the exact normal goes a half away from zero, every time. A finding at one minor
    unit from such a normal is decided by that half.
  * STREAK: a month lies within half a minor unit of 106 % of its normal. The float rule asked for
    more than half a cent above it, which stood for float noise; the exact rule asks for more than
    nothing.

The feed of `detect_insights` decides in whole minor units of the base too: the price creep is held
to its frozen float rule below. The two demo households' findings, for every month the stepper
reaches, and their feed (every insight's id, kind, severity and metric) were measured equal before
and after outside the suite, on the databases `money_parity.py seed` builds.
"""
from __future__ import annotations

import functools
import math
import operator
import random
from collections.abc import Iterable, Mapping
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from typing import Any

import pytest

from app.core.money import Money, from_minor, minor_exponent, to_minor
from app.services import insights
from app.services.exact_figures import Conversion
from app.services.insights import month_shift

_BASES = ("EUR", "USD")
_MONTH = "2026-09"
_EPSILON = 0.005

# ── The float rules as they stood before #1849 (frozen) ──────────────────────────────────────────


def _f_sum(values: Iterable[float]) -> float:
    """A float sum added left to right, one rounding per step, as `sum` did up to Python 3.11.
    From 3.12 on `sum` compensates the rounding of floats (Neumaier), which takes away the float
    mean's noise this table counts: under it 12 of the 27 normals below no longer move."""
    return functools.reduce(operator.add, values, 0.0)


def _f_months_before(series: Mapping[str, float], month: str) -> list[float]:
    back = (month_shift(month, -k) for k in range(1, 13))
    return [series[m] for m in back if m in series]


def _f_normal(series: Mapping[str, float], month: str) -> float | None:
    values = _f_months_before(series, month)
    if len(values) < 3:
        return None
    return _f_sum(values) / len(values)


def _f_band(series: Mapping[str, float], month: str) -> tuple[float, float] | None:
    values = _f_months_before(series, month)
    if len(values) < 3:
        return None
    values.sort()
    return values[math.floor(len(values) * 0.25)], values[math.ceil(len(values) * 0.75) - 1]


def _f_furthest(
    categories: Mapping[str, Mapping[str, float]], month: str, sign: float
) -> dict[str, Any] | None:
    best: dict[str, Any] | None = None
    for cid in sorted(categories):
        series = categories[cid]
        normal = _f_normal(series, month)
        if normal is None:
            continue
        value = series.get(month, 0.0)
        difference = value - normal
        if not sign * difference > _EPSILON:
            continue
        if best is None or sign * difference > sign * best["difference"]:
            best = {
                "category_id": cid, "value": value, "normal": normal, "difference": difference,
                "pct": difference / normal * 100 if normal > _EPSILON else None,
            }
    return best


def _f_streak(
    categories: Mapping[str, Mapping[str, float]], month: str, exclude: str | None = None
) -> dict[str, Any] | None:
    best: tuple[int, float] | None = None
    found: dict[str, Any] | None = None
    for cid in sorted(categories):
        if cid == exclude:
            continue
        series = categories[cid]
        run: list[tuple[float, float]] = []
        cursor = month
        while cursor in series:
            normal = _f_normal(series, cursor)
            if normal is None or not series[cursor] - 1.06 * normal > _EPSILON:
                break
            run.append((series[cursor], normal))
            cursor = month_shift(cursor, -1)
        if len(run) < 3:
            continue
        key = (len(run), _f_sum(v - n for v, n in run) / len(run))
        if best is None or key > best:
            best = key
            found = {
                "category_id": cid, "months": len(run),
                "mean": _f_sum(v for v, _ in run) / len(run), "normal_before": run[-1][1],
            }
    return found


def _f_savings_rate(
    income: Mapping[str, float], spent: Mapping[str, float], month: str
) -> dict[str, Any] | None:
    received = income.get(month, 0.0)
    if not received > _EPSILON:
        return None
    pct = (received - spent.get(month, 0.0)) / received * 100
    normal_income, normal_spent = _f_normal(income, month), _f_normal(spent, month)
    normal_pct = None
    if normal_income is not None and normal_spent is not None and normal_income > _EPSILON:
        normal_pct = (normal_income - normal_spent) / normal_income * 100
    return {"pct": pct, "normal_pct": normal_pct}


# ── The table ──────────────────────────────────────────────────────────────────────────────────


def _minor_units_of_float(value: float, currency: str) -> int:
    """A float figure in whole minor units, as `money_parity` records it."""
    scaled = Decimal(repr(value)).scaleb(minor_exponent(currency))
    return int(scaled.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def _case(rng: random.Random) -> dict[str, list[int]]:
    """A household of three to six categories, each 4 to 16 months of whole minor units up to the
    shown month: a level, a spread, now and then a month without spending or a run upward."""
    out: dict[str, list[int]] = {}
    for k in range(rng.randint(3, 6)):
        level = rng.choice([500, 2_000, 12_345, 80_000, 250_000])
        months = rng.randint(4, 16)
        values = [max(0, level + rng.randint(-level // 3, level // 3)) for _ in range(months)]
        if rng.random() < 0.3:
            values[rng.randrange(months)] = 0
        if rng.random() < 0.3:
            for j in range(1, min(months, rng.randint(3, 6)) + 1):
                values[-j] = level * 13 // 10 + rng.randint(0, level // 10)
        out[f"cat_{k:02d}"] = values
    return out


def _series(values: list[int]) -> list[str]:
    first = month_shift(_MONTH, 1 - len(values))
    return [month_shift(first, k) for k in range(len(values))]


def _exact(case: dict[str, list[int]], base: str) -> dict[str, dict[str, Money | None]]:
    return {
        cid: {m: from_minor(v, base) for m, v in zip(_series(values), values, strict=True)}
        for cid, values in case.items()
    }


def _float(case: dict[str, list[int]], base: str) -> dict[str, dict[str, float]]:
    """The floats the page handed the rules: each figure the float nearest the exact amount."""
    scale = 10 ** minor_exponent(base)
    return {
        cid: {m: v / scale for m, v in zip(_series(values), values, strict=True)}
        for cid, values in case.items()
    }


def _half_minor(series: Mapping[str, Money | None], month: str) -> bool:
    mean = insights.mean_of(series, month)
    return mean is not None and (mean * 2).denominator == 1 and (mean * 2).numerator % 2 == 1


def _near_106(series: Mapping[str, Money | None], month: str) -> bool:
    """Some month of the series up to ``month`` lies within half a minor unit of 106 % of its
    normal."""
    cursor = month
    while cursor in series:
        mean, value = insights.mean_of(series, cursor), series[cursor]
        if (
            mean is not None
            and value is not None
            and abs(to_minor(value) - Fraction(106, 100) * mean) <= Fraction(1, 2)
        ):
            return True
        cursor = month_shift(cursor, -1)
    return False


def _why(exact: Mapping[str, Mapping[str, Money | None]], kind: str) -> bool:
    """Whether a difference of ``kind`` in this case is one the module docstring names."""
    if kind == "STREAK":
        return any(_near_106(series, _MONTH) for series in exact.values())
    return any(
        _half_minor(series, m) for series in exact.values() for m in series
    )


_CASES = 400
_COMPARED = {"EUR": 1787, "USD": 1787}
#: Of 1,787 normals per base, 27 move by one minor unit: each exact mean lies on a half, which the
#: exact normal takes away from zero and the float mean's noise took down. No decision moves.
_NAMED: dict[str, dict[str, int]] = {
    "EUR": {"HALF normal": 27, "HALF finding": 0, "STREAK": 0},
    "USD": {"HALF normal": 27, "HALF finding": 0, "STREAK": 0},
}


@pytest.mark.parametrize("base", _BASES)
def test_the_exact_rules_agree_with_the_float_rules(base: str) -> None:
    rng = random.Random(1849)
    named: dict[str, int] = {"HALF normal": 0, "HALF finding": 0, "STREAK": 0}
    compared = 0
    for _ in range(_CASES):
        case = _case(rng)
        exact, floats = _exact(case, base), _float(case, base)
        for cid in case:
            normal, f_normal = insights.normal_of(exact[cid], _MONTH), _f_normal(floats[cid], _MONTH)
            assert (normal is None) == (f_normal is None)
            if normal is not None and f_normal is not None:
                compared += 1
                if to_minor(normal) != _minor_units_of_float(f_normal, base):
                    assert _half_minor(exact[cid], _MONTH), (case, cid)
                    named["HALF normal"] += 1
                band, f_band = insights.band_of(exact[cid], _MONTH), _f_band(floats[cid], _MONTH)
                assert band is not None and f_band is not None
                assert [to_minor(edge) for edge in band] == [
                    _minor_units_of_float(edge, base) for edge in f_band
                ]
        for sign, rule in ((1, insights.category_above_normal), (-1, insights.category_below_normal)):
            found, f_found = rule(exact, _MONTH), _f_furthest(floats, _MONTH, float(sign))
            if (found is None) != (f_found is None) or (
                found is not None and f_found is not None
                and found["category_id"] != f_found["category_id"]
            ):
                assert _why(exact, "HALF"), (case, sign)
                named["HALF finding"] += 1
                continue
            if found is None or f_found is None:
                continue
            assert to_minor(found["value"]) == _minor_units_of_float(f_found["value"], base)
            if to_minor(found["normal"]) != _minor_units_of_float(f_found["normal"], base):
                assert _half_minor(exact[found["category_id"]], _MONTH)
            assert found["pct"] == pytest.approx(f_found["pct"], rel=1e-9, abs=1e-9)
        streak, f_streak = insights.category_streak(exact, _MONTH), _f_streak(floats, _MONTH)
        same = (streak is None) == (f_streak is None) and (
            streak is None or f_streak is None
            or (streak["category_id"], streak["months"]) == (f_streak["category_id"], f_streak["months"])
        )
        if not same:
            assert _why(exact, "STREAK"), case
            named["STREAK"] += 1
        elif streak is not None and f_streak is not None:
            assert to_minor(streak["mean"]) == _minor_units_of_float(f_streak["mean"], base) or (
                _why(exact, "HALF")
            )
        cids = sorted(case)
        income, spent = exact[cids[0]], exact[cids[1]]
        rate = insights.savings_rate(income, spent, _MONTH)
        f_rate = _f_savings_rate(floats[cids[0]], floats[cids[1]], _MONTH)
        assert (rate is None) == (f_rate is None)
        if rate is not None and f_rate is not None:
            assert rate["pct"] == pytest.approx(f_rate["pct"], rel=1e-9, abs=1e-9)
            if f_rate["normal_pct"] is None:
                assert rate["normal_pct"] is None
            else:
                assert rate["normal_pct"] == pytest.approx(f_rate["normal_pct"], rel=1e-9, abs=1e-9)
    # The table reaches what it is about, and every difference is counted: a normal of the shown
    # month that moves by one minor unit (its exact mean on a half), a finding 01 or 02 decided by
    # such a half, and a streak decided within half a minor unit of 106 %.
    assert compared == _COMPARED[base]
    assert named == _NAMED[base]


@pytest.mark.parametrize("base", _BASES)
def test_a_normal_on_half_a_minor_unit_goes_away_from_zero(base: str) -> None:
    """Four months of 0.01, 0.02, 0.01 and 0.02 have a mean of exactly 0.015: the normal is 0.02,
    and a month of 0.01 is one minor unit below it — a finding 02 on every order of the months,
    where the float rule's answer was whichever side of half a cent its sum's noise fell."""
    series = {
        m: from_minor(v, base)
        for m, v in zip(_series([1, 2, 1, 2, 1]), [1, 2, 1, 2, 1], strict=True)
    }
    assert insights.normal_of(series, _MONTH) == from_minor(2, base)
    below = insights.category_below_normal({"cat_a": series}, _MONTH)
    assert below is not None and below["difference"] == from_minor(-1, base)


@pytest.mark.parametrize("base", _BASES)
def test_a_month_on_106_percent_of_its_normal_is_no_streak_month(base: str) -> None:
    """Exactly 106 % is not above it; one minor unit more is, where the float rule asked for more
    than half a cent. The eleven months before the shown one have a mean of exactly 101.50, so 106 %
    of it is exactly 107.59; the two months before it are on a streak already."""
    at = [10_000] * 9 + [10_700, 10_950, 10_759]
    above = [10_000] * 9 + [10_700, 10_950, 10_760]
    assert insights.mean_of(_exact({"c": at}, base)["c"], _MONTH) == Fraction(10_150)
    assert insights.category_streak({"cat_a": _exact({"c": at}, base)["c"]}, _MONTH) is None
    found = insights.category_streak({"cat_a": _exact({"c": above}, base)["c"]}, _MONTH)
    assert found is not None and found["months"] == 3
    assert found["normal_before"] == from_minor(10_000, base)


# ── The feed (`detect_insights`): its money decisions in whole minor units ─────────────────────
#
# The recurring groups and the copilot's category reading hand on floats; each analyzer reads each
# figure once into the base (`financial_health.from_unconverted`) and decides on the exact amounts:
# a floor is a floor in the base, a ratio is a ratio of whole minor units. Below, the price creep's
# decision is held to its frozen float rule over a seeded table; the category trend's to its
# frozen float rule over the same kind of table. Where they part, the case is named and must be a
# ratio or a sum ON a bound, which the float rule decided by its noise.


def _group(current: float, old: float, average: float, base: str) -> Any:
    from datetime import date, timedelta

    from app.services.recurring_expenses import RecurringExpenseGroup
    from tests.recurring_stub import figures

    today = date(2026, 9, 15)
    return RecurringExpenseGroup(
        key_kind="name", key_value="bill", label="Bill", counterparty_iban=None,
        category_id=None, category_name=None, cadence="monthly", occurrences=12,
        first_date=today - timedelta(days=400), last_date=today - timedelta(days=20),
        next_expected_date=today + timedelta(days=10), is_active=True, amount_trend=None,
        confidence=0.9, is_subscription=True, is_fixed_cost=False,
        figures=figures(average, current, monthly=current, year_ago=old, base=base),
    )


def _f_price_creep(current: float, old: float, average: float) -> str | None:
    """The price creep's decision as it stood before #1849 (frozen): None, or its severity."""
    if average < 5 or current <= 0 or old <= 0:
        return None
    delta_pct = (current - old) / old
    if delta_pct < 0.04 or delta_pct > 3.0:
        return None
    if (current - old) * 12 < 12:
        return None
    return "warning" if delta_pct >= 0.10 else "notice"


def _on_a_bound(current: int, old: int) -> bool:
    """The ratio or the yearly rise lies exactly on one of the price creep's bounds."""
    ratio = Fraction(current - old, old)
    return ratio in (Fraction(4, 100), Fraction(10, 100), Fraction(3)) or (current - old) * 12 == 1200


@pytest.mark.parametrize("base", _BASES)
async def test_the_price_creep_decides_as_the_float_rule(base: str) -> None:
    rng = random.Random(18491)
    named = compared = 0
    for _ in range(3000):
        old = rng.choice([99, 500, 999, 1_000, 2_500, 4_999, 12_345])
        current = old + rng.choice([0, 1, 40, 99, 100, old // 25, old // 10, old * 3, rng.randint(0, old)])
        average = rng.choice([499, 500, 501, current])
        f_old, f_current, f_average = old / 100, current / 100, average / 100
        found = await insights._price_creep(
            today=_today(), recurring=[_group(f_current, f_old, f_average, base)],
            conversion=Conversion(base, {}, {}),
        )
        exact = found[0].severity if found else None
        compared += 1
        if exact != _f_price_creep(f_current, f_old, f_average):
            assert _on_a_bound(current, old), (current, old, average)
            named += 1
    # Every bound is reached by the table (4 %, 10 %, 300 % and a rise of 1.00 a month), and where the
    # float rule's noise fell below one the exact rule says what the bound says.
    assert compared == 3000
    assert named == _NAMED_CREEP[base]


def _today() -> Any:
    from datetime import date

    return date(2026, 9, 15)


#: Price-creep cases the exact rule decides otherwise than the float one, each ON a bound (the
#: float ratio of two cent amounts lands a hair under 4 % or 10 % where the exact one is on it).
_NAMED_CREEP: dict[str, int] = {"EUR": 0, "USD": 0}


@pytest.mark.parametrize("base", _BASES)
async def test_a_price_rise_of_exactly_four_percent_is_creep(base: str) -> None:
    """25.00 a month a year ago and 26.00 now is exactly 4 %, and 12.00 a year more: on both bounds,
    and a bound is inside."""
    found = await insights._price_creep(
        today=_today(), recurring=[_group(26.0, 25.0, 26.0, base)], conversion=Conversion(base, {}, {})
    )
    assert [(i.kind, i.severity, i.evidence["annual_impact"]) for i in found] == [
        ("price_creep", "notice", 12.0)
    ]
    assert await insights._price_creep(
        today=_today(), recurring=[_group(25.99, 25.0, 26.0, base)], conversion=Conversion(base, {}, {})
    ) == []


async def _duplicate_ledger(db: Any, currency: str) -> None:
    from datetime import date

    from app.models.account import Account
    from app.models.exchange_rate import ExchangeRate
    from app.models.transaction import Transaction
    from tests.conftest import USD_QUOTE, USD_RATE

    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add(Account(id="acc_dup", iban="NL00DUPL0000000001", name="Current", balance=0.0,
                   currency="EUR", is_active=True, is_manual=False))
    await db.flush()
    db.add_all(
        Transaction(
            id=f"txn_dup_{n}", account_id="acc_dup", booking_date=date(2026, 9, 10 + n),
            amount=-25.0, currency=currency, counterparty_name="Webshop",
        )
        for n in range(2)
    )
    await db.commit()


async def test_a_double_charge_is_the_same_minor_units_over_the_floor_in_the_base(
    db_session: Any, base_currency: Any
) -> None:
    """Two charges of 25.00 dollars a day apart: in the dollar base they are 25.00, on the floor, and a
    possible double charge; in the euro base each is 20.00 (at 1.25 a euro), under it, and none."""
    await _duplicate_ledger(db_session, "USD")
    found = await insights.duplicate_charge_signals(db_session, reference=_today())
    if base_currency.code == "USD":
        assert [(i.kind, i.evidence["amount"]) for i in found] == [("duplicate_charge", 25.0)]
    else:
        assert found == []


async def test_a_charge_no_rate_converts_is_no_double_charge(
    db_session: Any, base_currency: Any
) -> None:
    await _duplicate_ledger(db_session, "XYZ")
    assert await insights.duplicate_charge_signals(db_session, reference=_today()) == []
