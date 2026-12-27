"""Four figures that named the base and were still in euros (#1849, #1850).

Since #1851 an installation has a base currency of its own: dollars in the US. Four figures said
so in `base_currency` (or were read as the base by the screen) and were still computed in euros:

  * `/transactions/summary` converted each currency's sum with `fx.to_eur`, so `net_base` and
    `total_abs_base` were euros the phone header and the table footer print as dollars;
  * `/dashboard/currency-exposure` sent a euro value as `balance_base`, and judged
    `rate_is_fallback` against the euro;
  * the insight feed's large debit compared euro rows with a threshold in the base and published
    the euro figure; the merchant spike published euros too, and every text wrote a €;
  * Ready to assign for a past month subtracted the base's envelopes from an account walk in euros.

Measured before the change, on a dollar base: the summary's net -60.00 for -75.00, the exposure's
euro row 1000.00 for 1250.00, the large debit 100.00 for 125.00 with "€100" in its text, the spike
120.00 for 150.00, and a past month's accounts 800.00 for 1000.00. A ledger wholly in dollars,
with no rate loaded yet, had its own currency named unconvertible on three of them.

Each test runs on a euro base and on a dollar base (`base_currency`): on the euro base nothing
moves, on the dollar base each figure is the euro one converted once. Money stays Float on these
paths (ADR-0003 until their conversion), so every comparison is within `MONEY_EPSILON`.
"""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import MONEY_EPSILON
from app.core.currency_sign import sign_of
from app.core.timezone import today_local
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.services import budget_rollover, net_worth_history
from app.services.net_worth_history import NetWorthDay
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

pytestmark = pytest.mark.asyncio


def _value(day: NetWorthDay) -> float | None:
    """The day's exact figure as a number, None where it is withheld (#1849)."""
    return None if day.figure is None else float(day.figure.amount)

_TODAY = date(2026, 6, 20)


def _account(account_id: str, balance: float, currency: str) -> Account:
    return Account(
        id=account_id, iban=f"NL00BASE{account_id[-6:]:0>10}", name=account_id, balance=balance,
        currency=currency, is_active=True, is_manual=False, is_own_account=True,
        manual_account_kind="checking", balance_source="provider",
    )


def _row(row_id: str, account_id: str, day: date, amount: float, currency: str, **extra: object) -> Transaction:
    return Transaction(
        id=row_id, account_id=account_id, booking_date=day, value_date=day, amount=amount,
        currency=currency, is_internal_transfer=False, raw_payload={"status": "BOOK"}, **extra,
    )


def _usd_rate() -> ExchangeRate:
    return ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb")


async def _dollar_base_without_rates(db: AsyncSession) -> None:
    """A dollar installation before its first ECB refresh: no rate on file at all."""
    db.add(AppSetting(key="BASE_CURRENCY", value="USD"))
    await db.commit()


def _pin_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.api.v1.endpoints.dashboard_trends.today_local", lambda: _TODAY)


def _insight(payload: list[dict], kind: str) -> dict:
    found = [row for row in payload if row["type"] == kind]
    assert len(found) == 1, payload
    return found[0]


# ── /transactions/summary ────────────────────────────────────────────────────


async def test_the_summary_is_in_the_base_it_names(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """EUR -100 and USD +50 (EUR 40): net EUR -60, magnitude EUR 140; in dollars -75 and 175."""
    today = today_local()
    db_session.add_all([_usd_rate(), _account("acc_sum_eur", 1000.0, "EUR"), _account("acc_sum_usd", 500.0, "USD")])
    await db_session.flush()
    db_session.add_all([
        _row("t_sum_eur", "acc_sum_eur", today, -100.0, "EUR"),
        _row("t_sum_usd", "acc_sum_usd", today, 50.0, "USD"),
    ])
    await db_session.commit()

    body = (await client.get("/api/v1/transactions/summary")).json()

    assert body["base_currency"] == base_currency.code
    assert body["net_base"] == pytest.approx(base_currency.of(-60.0), abs=MONEY_EPSILON)
    assert body["total_abs_base"] == pytest.approx(base_currency.of(140.0), abs=MONEY_EPSILON)
    assert body["unconvertible_currencies"] == []


async def test_a_dollar_ledger_needs_no_rate_for_its_own_summary(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _dollar_base_without_rates(db_session)
    today = today_local()
    db_session.add(_account("acc_sum_only", 500.0, "USD"))
    await db_session.flush()
    db_session.add_all([
        _row("t_sum_out", "acc_sum_only", today, -40.25, "USD"),
        _row("t_sum_in", "acc_sum_only", today, 100.0, "USD"),
    ])
    await db_session.commit()

    body = (await client.get("/api/v1/transactions/summary")).json()

    assert body["unconvertible_currencies"] == []
    assert body["net_base"] == pytest.approx(59.75, abs=MONEY_EPSILON)
    assert body["total_abs_base"] == pytest.approx(140.25, abs=MONEY_EPSILON)


# ── /dashboard/currency-exposure ─────────────────────────────────────────────


async def test_the_exposure_is_in_the_base_it_names(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """EUR 1000 and USD 500 (EUR 400): in dollars 1250 and 500."""
    db_session.add_all([_usd_rate(), _account("acc_exp_eur", 1000.0, "EUR"), _account("acc_exp_usd", 500.0, "USD")])
    await db_session.commit()

    rows = {row["currency"]: row for row in (await client.get("/api/v1/dashboard/currency-exposure")).json()}

    assert {code: row["base_currency"] for code, row in rows.items()} == dict.fromkeys(("EUR", "USD"), base_currency.code)
    assert rows["EUR"]["balance_base"] == pytest.approx(base_currency.of(1000.0), abs=MONEY_EPSILON)
    assert rows["USD"]["balance_base"] == pytest.approx(base_currency.of(400.0), abs=MONEY_EPSILON)
    assert [rows[code]["rate_is_fallback"] for code in ("EUR", "USD")] == [False, False]


async def test_a_dollar_ledger_needs_no_rate_for_its_own_exposure(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    await _dollar_base_without_rates(db_session)
    db_session.add(_account("acc_exp_only", 500.0, "USD"))
    await db_session.commit()

    rows = (await client.get("/api/v1/dashboard/currency-exposure")).json()

    assert [(r["currency"], r["balance_base"], r["rate_is_fallback"]) for r in rows] == [("USD", 500.0, False)]


async def test_a_euro_holding_without_the_bases_rate_is_withheld_and_says_why(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The other side of the rule: on a dollar base the euro needs the dollar's rate."""
    await _dollar_base_without_rates(db_session)
    db_session.add_all([_account("acc_exp_d", 500.0, "USD"), _account("acc_exp_e", 100.0, "EUR")])
    await db_session.commit()

    rows = {r["currency"]: r for r in (await client.get("/api/v1/dashboard/currency-exposure")).json()}

    assert (rows["EUR"]["balance_base"], rows["EUR"]["rate_is_fallback"]) == (None, True)
    assert (rows["USD"]["balance_base"], rows["USD"]["rate_is_fallback"]) == (500.0, False)


# ── /dashboard/insights ──────────────────────────────────────────────────────


async def _large_debit_window(db: AsyncSession, currency: str) -> None:
    """Twelve debits of 10 and one of 100 in the thirty days before `_TODAY`, all in `currency`."""
    db.add(_account("acc_ld_base", 5000.0, currency))
    await db.flush()
    db.add_all(
        _row(f"t_ld_{n}", "acc_ld_base", _TODAY - timedelta(days=n + 1), -10.0, currency, counterparty_name="Corner Shop")
        for n in range(12)
    )
    db.add(_row("t_ld_big", "acc_ld_base", _TODAY - timedelta(days=3), -100.0, currency, counterparty_name="Big Store"))
    await db.commit()


async def test_the_large_debit_is_judged_and_published_in_the_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency, monkeypatch: pytest.MonkeyPatch
) -> None:
    _pin_today(monkeypatch)
    db_session.add(_usd_rate())
    await _large_debit_window(db_session, "EUR")

    insight = _insight((await client.get("/api/v1/dashboard/insights")).json(), "large_debit")

    amount = base_currency.of(100.0)
    assert insight["value"] == pytest.approx(amount, abs=MONEY_EPSILON)
    assert insight["params"]["amount"] == pytest.approx(amount, abs=MONEY_EPSILON)
    assert insight["text"] == f"Large debit: {sign_of(base_currency.code)}{amount:,.0f} at Big Store"


async def test_a_dollar_ledger_needs_no_rate_for_its_large_debit(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    _pin_today(monkeypatch)
    await _dollar_base_without_rates(db_session)
    await _large_debit_window(db_session, "USD")

    insight = _insight((await client.get("/api/v1/dashboard/insights")).json(), "large_debit")

    assert insight["params"]["amount"] == pytest.approx(100.0, abs=MONEY_EPSILON)
    assert insight["text"] == "Large debit: $100 at Big Store"


async def test_the_merchant_spike_is_published_in_the_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency, monkeypatch: pytest.MonkeyPatch
) -> None:
    """EUR 30 in April and May, EUR 120 in June: in dollars 37.50 and 150."""
    _pin_today(monkeypatch)
    db_session.add_all([_usd_rate(), _account("acc_spike_base", 0.0, "EUR")])
    await db_session.flush()
    db_session.add_all([
        # The ledger reaches 1 April, so April is a whole month (#1568).
        _row("t_spk_start", "acc_spike_base", date(2026, 3, 30), -5.0, "EUR", counterparty_name="Kiosk"),
        _row("t_spk_apr", "acc_spike_base", date(2026, 4, 10), -30.0, "EUR", counterparty_name="Coffee Bar"),
        _row("t_spk_may", "acc_spike_base", date(2026, 5, 10), -30.0, "EUR", counterparty_name="Coffee Bar"),
        _row("t_spk_jun", "acc_spike_base", date(2026, 6, 5), -120.0, "EUR", counterparty_name="Coffee Bar"),
    ])
    await db_session.commit()

    insight = _insight((await client.get("/api/v1/dashboard/insights")).json(), "merchant_spike")

    sign = sign_of(base_currency.code)
    current, avg = base_currency.of(120.0), base_currency.of(30.0)
    assert insight["params"]["current"] == pytest.approx(current, abs=MONEY_EPSILON)
    assert insight["params"]["avg"] == pytest.approx(avg, abs=MONEY_EPSILON)
    assert insight["params"]["ratio"] == pytest.approx(4.0)
    assert insight["text"].endswith(f"({sign}{current:,.0f} vs {sign}{avg:,.0f})")


async def test_no_insight_text_writes_the_euro_on_a_dollar_base(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The positive month, the category deviation, the large debit and the spike, in one feed."""
    _pin_today(monkeypatch)
    await _dollar_base_without_rates(db_session)
    from app.models.category import Category

    db_session.add_all([_account("acc_txt", 0.0, "USD"), Category(id="cat_txt", name="Dining")])
    await db_session.flush()
    rows = [_row("t_txt_start", "acc_txt", date(2026, 2, 27), -5.0, "USD", counterparty_name="Kiosk")]
    for month in (3, 4, 5):
        rows += [
            _row(f"t_txt_pay_{month}", "acc_txt", date(2026, month, 2), 900.0, "USD", counterparty_name="Employer"),
            _row(f"t_txt_din_{month}", "acc_txt", date(2026, month, 8), -30.0, "USD", counterparty_name="Diner", category_id="cat_txt"),
        ]
    rows += [
        _row("t_txt_din_6", "acc_txt", date(2026, 6, 5), -120.0, "USD", counterparty_name="Diner", category_id="cat_txt"),
        *(
            _row(f"t_txt_small_{n}", "acc_txt", _TODAY - timedelta(days=n + 1), -10.0, "USD", counterparty_name="Corner Shop")
            for n in range(12)
        ),
    ]
    db_session.add_all(rows)
    await db_session.commit()

    payload = (await client.get("/api/v1/dashboard/insights")).json()

    kinds = {row["type"] for row in payload}
    assert {"positive_month", "avg_deviation", "large_debit", "merchant_spike"} <= kinds, payload
    assert [row["text"] for row in payload if "€" in row["text"]] == []


# ── Ready to assign, a past month ────────────────────────────────────────────


async def _past_walk(db: AsyncSession, currency: str) -> date:
    """1000 on the account today, +200 booked ten days back: 800 twelve days back. The first
    booking, twenty days back, makes that day one the net-worth line knows too."""
    today = today_local()
    db.add(_account("acc_rta_base", 1000.0, currency))
    await db.flush()
    db.add_all([
        _row("t_rta_first", "acc_rta_base", today - timedelta(days=20), -100.0, currency),
        _row("t_rta_base", "acc_rta_base", today - timedelta(days=10), 200.0, currency),
    ])
    await db.commit()
    return today - timedelta(days=12)


async def test_a_past_months_accounts_are_in_the_base(
    db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    db_session.add(_usd_rate())
    day = await _past_walk(db_session, "EUR")

    money = await budget_rollover.budget_money_as_of(db_session, on=day)
    history = await net_worth_history.net_worth_on(db_session, day)

    assert money.unconvertible == frozenset()
    assert float(money.total.amount) == pytest.approx(base_currency.of(800.0), abs=MONEY_EPSILON)
    # The net-worth line reads the same balance for the same day, in the same base.
    assert _value(history) == pytest.approx(float(money.total.amount), abs=MONEY_EPSILON)


async def test_a_dollar_ledger_needs_no_rate_for_a_past_months_pool(db_session: AsyncSession) -> None:
    await _dollar_base_without_rates(db_session)
    day = await _past_walk(db_session, "USD")

    money = await budget_rollover.budget_money_as_of(db_session, on=day)

    assert money.unconvertible == frozenset()
    assert float(money.total.amount) == pytest.approx(800.0, abs=MONEY_EPSILON)
