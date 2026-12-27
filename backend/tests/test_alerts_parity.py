"""The alerts' money decisions in whole minor units of the base: parity with the float ones (#1849,
#1811).

An alert decides: a balance below its threshold, a debit at or beyond the large-debit line, a
category's spend past 90 % or 100 % of its budget, spend plus what is still planned past 110 %. The
float comparisons are now made in whole minor units of the installation's base. The thresholds are
amounts in the base (plan #1811, point 7): an account's own threshold is its `_minor` twin, the
global `LOW_BALANCE_THRESHOLD` and `LARGE_DEBIT_THRESHOLD` are read as `Money` once. A balance or a
debit in another currency is converted into the base once, rounded once to its minor unit, and a
currency no quote converts is not compared. The percentages an alert shows stay floats (ratios).

This file holds each decision to the float decision as it stood before #1849 (frozen below), over a
table of figures exactly on each line, a cent under and a cent over, in the base and in other
currencies, with EUR and with USD as the base. Every decision that changes is named in `_CHANGED`
with its reason; every other one is the same. The two demo households' alerts (their kinds,
severities, amounts and fingerprints) were measured equal before and after outside the suite, on
the databases `money_parity.py seed` builds.
"""
from __future__ import annotations

import math
from collections import Counter
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.core.timezone import today_local
from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.schemas.dashboard import Alert
from app.schemas.money import money_number
from app.services import alerts, budget_planned, fx
from app.services.alerts import _BudgetSpendRow, build_alert_fingerprint
from tests.conftest import BaseCurrency

_BASES = ("EUR", "USD")


def _m(text: str, base: str) -> Money:
    return Money(Decimal(text), base)


# ── The quotes: a dollar is 0.80 euro, a forint 1/400 euro; XYZ has no quote ───────────────────


def _rates() -> list[ExchangeRate]:
    return [
        ExchangeRate(currency="USD", rate=0.8, quote="1.25", source="ecb"),
        ExchangeRate(currency="HUF", rate=0.0025, quote="400", source="ecb"),
    ]


# ── Low balance ─────────────────────────────────────────────────────────────────────────────────

#: (account, native balance, currency). The global threshold is 100.00 of the base.
_BALANCES = (
    ("eur_on", "100.00", "EUR"),
    ("eur_under", "99.99", "EUR"),
    ("eur_over", "100.01", "EUR"),
    ("eur_red", "-0.01", "EUR"),
    ("eur_85", "85.00", "EUR"),
    ("eur_80", "80.00", "EUR"),
    ("eur_79_99", "79.99", "EUR"),
    ("usd_on", "125.00", "USD"),
    ("usd_under", "124.99", "USD"),
    ("usd_over", "125.01", "USD"),
    ("usd_100", "100.00", "USD"),
    ("usd_99_99", "99.99", "USD"),
    ("huf_a_hair_under", "39999.00", "HUF"),
    ("huf_under", "39996.00", "HUF"),
    ("xyz", "1.00", "XYZ"),
)

#: Every low-balance decision that changes, with why. Keyed (base, account).
_LOW_CHANGED = {
    # 39,999 forint is 99.9975 euro: the float compared it unrounded and found it under 100. Once
    # converted and rounded to the cent it is 100.00, on the threshold and not under it.
    ("EUR", "huf_a_hair_under"): "converted and rounded once: 100.00, on the threshold",
    # With USD as the base the threshold is 100 dollars. The float converted every balance into
    # euros, whatever the base, and compared that number with it.
    ("USD", "eur_under"): "in dollars: 99.99 euros is 124.99, above 100",
    ("USD", "eur_85"): "in dollars: 85.00 euros is 106.25, above 100",
    ("USD", "eur_80"): "in dollars: 80.00 euros is 100.00, on 100",
    ("USD", "usd_under"): "in dollars: 124.99, above 100 (99.99 in euros was under)",
    ("USD", "usd_100"): "in dollars: 100.00, on 100 (80.00 in euros was under)",
    ("USD", "huf_a_hair_under"): "in dollars: 124.996875 is 125.00, above 100",
    ("USD", "huf_under"): "in dollars: 124.9875 is 124.99, above 100",
}


def _old_low(native: str, currency: str, threshold: float, rates: dict[str, float]) -> str | None:
    """The low-balance decision before #1849: the balance converted into euros with the float
    rates, compared unrounded with the threshold. The severity, or None."""
    balance = fx.to_eur(float(native), currency, rates)
    if not math.isfinite(balance) or balance >= threshold:
        return None
    return "critical" if balance < 0 else "warning"


async def test_low_balance_decisions_on_and_around_the_threshold(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    db_session.add_all(_rates())
    db_session.add_all(
        Account(
            id=f"acc_lb_{name}", iban=f"NL00LBAL{index:010d}", name=f"Low {name}",
            balance=float(native), currency=currency, is_active=True, is_manual=False,
            is_own_account=True, balance_source="provider",
        )
        for index, (name, native, currency) in enumerate(_BALANCES)
    )
    await db_session.commit()
    rates = {"EUR": 1.0, "USD": 0.8, "HUF": 0.0025}

    fired = {a.account_id: a for a in await alerts._low_balance_alerts(db_session, 100.0)}

    changed = {}
    for name, native, currency in _BALANCES:
        old = _old_low(native, currency, 100.0, rates)
        new = fired.get(f"acc_lb_{name}")
        if old != (None if new is None else new.severity):
            changed[(str(base_currency), name)] = _LOW_CHANGED.get((str(base_currency), name))
        if new is not None:
            # The alert names the balance and the threshold in the base.
            assert new.limit == _m("100", str(base_currency)) and new.base_currency == str(base_currency)
            assert isinstance(new.amount, Money) and new.amount.currency == str(base_currency)
    expected = {key: why for key, why in _LOW_CHANGED.items() if key[0] == str(base_currency)}
    assert changed == expected
    # The ones that fire in either base, as a check on the table itself.
    assert {"acc_lb_eur_red", "acc_lb_eur_79_99", "acc_lb_usd_99_99"} <= set(fired)
    assert fired["acc_lb_eur_red"].severity == "critical"
    assert "acc_lb_xyz" not in fired, "a balance no quote converts is not compared"


async def test_an_accounts_own_threshold_is_its_twin_in_the_base(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """A threshold of 50.00 on the account wins over the global one: 49.99 is under, 50.00 is
    not."""
    db_session.add_all(
        Account(
            id=f"acc_lb_own_{name}", iban=f"NL00LBOWN{index:09d}", name=f"Own {name}",
            balance=balance, currency=str(base_currency), is_active=True, is_manual=False,
            is_own_account=True, balance_source="provider", low_balance_threshold=50.0,
        )
        for index, (name, balance) in enumerate((("under", 49.99), ("on", 50.0)))
    )
    await db_session.commit()

    fired = {a.account_id: a for a in await alerts._low_balance_alerts(db_session, 1000.0)}

    assert set(fired) >= {"acc_lb_own_under"}
    assert "acc_lb_own_on" not in fired
    assert fired["acc_lb_own_under"].limit == _m("50", str(base_currency))


# ── Large debit ─────────────────────────────────────────────────────────────────────────────────

#: (transaction, native amount, currency). The line is 500.00 of the base.
_DEBITS = (
    ("eur_on", "-500.00", "EUR"),
    ("eur_under", "-499.99", "EUR"),
    ("eur_over", "-500.01", "EUR"),
    ("eur_400", "-400.00", "EUR"),
    ("usd_on", "-625.00", "USD"),
    ("usd_under", "-624.99", "USD"),
    ("usd_over", "-625.01", "USD"),
    ("usd_520", "-520.00", "USD"),
    ("usd_500", "-500.00", "USD"),
    ("huf_on", "-200000.00", "HUF"),
    ("huf_a_hair_under", "-199999.00", "HUF"),
    ("xyz", "-900.00", "XYZ"),
)

#: Every large-debit decision that changes, with why. Keyed (base, transaction). The float compared
#: each debit's own number with the line, whatever its currency.
_DEBIT_CHANGED = {
    ("EUR", "usd_under"): "converted: 624.99 dollars is 499.99 euros, under 500",
    ("EUR", "usd_520"): "converted: 520 dollars is 416.00 euros, under 500",
    ("EUR", "usd_500"): "converted: 500 dollars is 400.00 euros, under 500",
    ("EUR", "xyz"): "no quote converts it: not compared",
    ("USD", "eur_under"): "converted: 499.99 euros is 624.99 dollars, over 500",
    ("USD", "eur_400"): "converted: 400 euros is 500.00 dollars, on the line",
    ("USD", "xyz"): "no quote converts it: not compared",
}


async def test_large_debit_decisions_on_and_around_the_line(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    day = today_local() - timedelta(days=1)
    db_session.add_all(_rates())
    db_session.add(
        Account(
            id="acc_ld", iban="NL00LDEB0000000001", name="Large debits", balance=0.0,
            currency="EUR", is_active=True, is_manual=False, is_own_account=True,
        )
    )
    await db_session.flush()
    db_session.add_all(
        Transaction(
            id=f"txn_ld_{name}", account_id="acc_ld", booking_date=day, value_date=day,
            amount=float(native), currency=currency, counterparty_iban=f"NL00EXT{index:011d}",
        )
        for index, (name, native, currency) in enumerate(_DEBITS)
    )
    await db_session.commit()

    found = {row.id for row in await alerts.detect_large_debit_transactions(db_session, day, 500.0)}

    changed = {}
    for name, native, _currency in _DEBITS:
        old = float(native) <= -500.0
        if old != (f"txn_ld_{name}" in found):
            changed[(str(base_currency), name)] = _DEBIT_CHANGED.get((str(base_currency), name))
    assert changed == {key: why for key, why in _DEBIT_CHANGED.items() if key[0] == str(base_currency)}
    assert {"txn_ld_eur_on", "txn_ld_eur_over", "txn_ld_usd_on", "txn_ld_usd_over"} <= found


# ── The budget lines ────────────────────────────────────────────────────────────────────────────

#: Budgets (the effective ceiling) and, for each, spends exactly on 90 % and 100 % and a cent either
#: side of each, plus planned charges that bring a spend of half the budget exactly to 110 % and a
#: cent either side.
_BUDGETS = ("100.00", "0.30", "33.33", "1234.56", "7.00", "45.45", "0.10", "999.99")


def _cent_around(value: Decimal) -> list[Decimal]:
    cent = Decimal("0.01")
    exact = value.quantize(cent)
    return [exact - cent, exact, exact + cent] if exact == value else [
        value.quantize(cent, rounding="ROUND_FLOOR"), value.quantize(cent, rounding="ROUND_CEILING")
    ]


def _budget_cases() -> list[tuple[str, str, str]]:
    """(budget, spend, planned) over the table; the planned charge is "0" for none."""
    cases = []
    for text in _BUDGETS:
        budget = Decimal(text)
        for share in (Decimal("0.9"), Decimal(1)):
            cases += [(text, str(spend), "0") for spend in _cent_around(budget * share)]
        half = (budget / 2).quantize(Decimal("0.01"))
        cases += [(text, str(half), str(p - half)) for p in _cent_around(budget * Decimal("1.1"))]
    return list(dict.fromkeys(cases))


#: Every budget decision that changes, with why: three cases exactly on a line, where the float
#: arithmetic of amounts that are not binary fractions landed a hair under it and the alert stayed
#: silent. In whole cents each is on the line, which the line's `>=` counts.
_BUDGET_CHANGED = {
    ("0.10", "0.09", "0"): "90 % exactly: 0.09 / 0.10 × 100 was 89.99999999999999; now it warns",
    ("0.30", "0.15", "0.18"): "110 % exactly: 0.30 + 0.03 was 0.32999999999999996; now it warns",
    ("0.10", "0.05", "0.06"): "110 % exactly: the float projection fell a hair under; now it warns",
}


def _old_budget(budget: float, spent: float, planned: float) -> list[tuple]:
    """The two budget passes before #1849 (frozen here), on one envelope with no other charge:
    (kind, severity, amount, limit, pct) for each alert that fires."""
    fired: list[tuple] = []
    pct = spent / budget * 100
    if pct >= 90.0:
        severity = "critical" if pct >= 100.0 else "warning"
        fired.append(("budget_overrun", severity, spent, round(budget, 2), pct))
    elif planned:
        expected = round((budget - spent) - round(planned, 2), 2)
        projected = budget - expected
        projected_pct = projected / budget * 100
        if projected_pct >= 110.0:
            fired.append(
                ("budget_pace", "warning", round(projected, 2), round(budget, 2), round(projected_pct, 1))
            )
    return fired


def _new_budget(base: str, budget: str, spent: str, planned: str) -> list[Alert]:
    row = _BudgetSpendRow("cat_line", "Line", _m(budget, base), _m(spent, base), _m(spent, base))
    effective = {"cat_line": _m(budget, base)}
    plans = {}
    if Decimal(planned):
        plans["cat_line"] = budget_planned._envelope_charges(
            [(today_local(), "Bill", _m(planned, base))], base
        )
    return alerts._budget_alerts([row], effective) + alerts._budget_pace_alerts([row], effective, plans)


@pytest.mark.parametrize("base", _BASES)
def test_every_budget_decision_on_and_around_its_line_is_the_float_one(base: str) -> None:
    """The decisions on the 90 %, 100 % and 110 % lines, exactly on each and a cent either side,
    are the float ones but the three `_BUDGET_CHANGED` names. Where both fire, the amounts, limits,
    percentages and fingerprints are the float ones too, so an acknowledged alert stays
    acknowledged."""
    cases = _budget_cases()
    fired: Counter[tuple[str, str]] = Counter()
    changed = {}
    for case in cases:
        old = _old_budget(*(float(figure) for figure in case))
        new = _new_budget(base, *case)
        fired.update((a.kind, a.severity) for a in new)
        if [(a.kind, a.severity, money_number(a.amount), money_number(a.limit), a.pct) for a in new] != old:
            assert old == [] and len(new) == 1, case
            changed[case] = _BUDGET_CHANGED.get(case)
            continue
        for alert, (_kind, _severity, amount, limit, pct) in zip(new, old, strict=True):
            was = alert.model_copy(update={"amount": amount, "limit": limit, "pct": pct})
            assert build_alert_fingerprint(alert) == build_alert_fingerprint(was), case
    assert changed == _BUDGET_CHANGED
    # The table reaches every line: warnings, criticals and pace alerts all fire in it.
    assert len(cases) == 62
    assert dict(fired) == {
        ("budget_overrun", "warning"): 18,
        ("budget_overrun", "critical"): 16,
        ("budget_pace", "warning"): 12,
    }


@pytest.mark.parametrize("base", _BASES)
def test_a_withheld_spend_or_budget_decides_nothing(base: str) -> None:
    rows = [
        _BudgetSpendRow("cat_a", "A", _m("100", base), None, _m("95", base)),
        _BudgetSpendRow("cat_b", "B", _m("100", base), _m("95", base), _m("95", base)),
    ]
    effective = {"cat_a": _m("100", base), "cat_b": None}

    assert alerts._budget_alerts(rows, effective) == []
    assert alerts._budget_pace_alerts(rows, effective, {}) == []


# ── Two tolerances that stood for float noise ───────────────────────────────────────────────────

#: (card, balance, currency): a card the sync typed, its balance positive with no indicator. The
#: float judged it against half a cent (`MONEY_EPSILON`); the twin is judged in whole minor units.
_CARDS = (
    ("residue", 0.004, "EUR"),
    ("half_a_cent", 0.005, "EUR"),
    ("a_cent", 0.01, "EUR"),
    ("four_fils", 0.004, "KWD"),
)
#: The two that change: a balance on half a cent is a whole cent once read onto the grid (the
#: trigger's rule), and four fils are four whole minor units of a three-decimal currency, which the
#: half-cent tolerance of a two-decimal one had hidden. Both are now named as unestablished, as the
#: figures they hold back already were (`card_balance.measured_money` reads the same twin).
_CARD_CHANGED = {"half_a_cent", "four_fils"}


async def test_a_cards_sign_is_judged_on_its_twin(db_session: AsyncSession) -> None:
    db_session.add_all(
        Account(
            id=f"acc_cs_{name}", iban=f"NL00CARD{index:010d}", name=f"Card {name}", balance=balance,
            currency=currency, is_active=True, is_manual=False, is_own_account=True,
            manual_account_kind="card", balance_source="provider",
        )
        for index, (name, balance, currency) in enumerate(_CARDS)
    )
    await db_session.commit()

    named = {a.account_id for a in await alerts._card_sign_unestablished_alerts(db_session)}

    changed = set()
    for name, balance, _currency in _CARDS:
        old = balance > 0.005
        if old != (f"acc_cs_{name}" in named):
            changed.add(name)
    assert changed == _CARD_CHANGED
    assert "acc_cs_a_cent" in named and "acc_cs_residue" not in named


async def test_a_loose_legs_other_half_is_the_mirrored_twin(db_session: AsyncSession) -> None:
    """The unmarked row on the target account with the mirrored amount: one fils apart in Kuwaiti
    dinars was within the half-cent tolerance and named as the other half; in whole fils it is
    another amount, and no candidate is named. The euro control is named both ways."""
    old = today_local() - timedelta(days=30)
    db_session.add(ExchangeRate(currency="KWD", rate=1 / 0.35, quote="0.35", source="ecb"))
    for code, ours, theirs in (("EUR", 100.0, -100.0), ("KWD", 100.0, -100.001)):
        main, sav = f"acc_ll_main_{code}", f"acc_ll_sav_{code}"
        main_iban, sav_iban = f"NL00LLMA{code}000000001", f"NL00LLSA{code}000000001"
        db_session.add_all([
            Account(id=main, iban=main_iban, name=f"Main {code}", balance=0.0, currency=code,
                    is_active=True, is_manual=False, is_own_account=True),
            Account(id=sav, iban=sav_iban, name=f"Savings {code}", balance=0.0, currency=code,
                    is_active=True, is_manual=False, is_own_account=True),
        ])
        await db_session.flush()
        db_session.add_all([
            Transaction(id=f"ll_in_{code}", account_id=sav, booking_date=old, value_date=old,
                        amount=ours, currency=code, counterparty_iban=main_iban,
                        is_internal_transfer=True, is_manual_override=False),
            Transaction(id=f"ll_out_{code}", account_id=main, booking_date=old, value_date=old,
                        amount=theirs, currency=code, counterparty_iban=sav_iban,
                        is_internal_transfer=False, is_manual_override=False),
        ])
    await db_session.commit()

    found = {a.account_id: a for a in await alerts._transfer_leg_loose_alerts(db_session, today_local())}

    assert found["acc_ll_sav_EUR"].counterpart_id == "ll_out_EUR"
    # Before #1849: 0.001 apart, within the tolerance of 0.005, named. Now: another amount.
    assert found["acc_ll_sav_KWD"].counterpart_id is None
