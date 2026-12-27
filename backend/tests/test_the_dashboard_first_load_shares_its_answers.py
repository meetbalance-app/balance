"""The dashboard's first load asks fewer variants, and every figure stays the one it was (#2696).

Two of the variants the page asked separately are now one request each:

* the transactions card's foot asked `/transactions/summary` three times, for the whole filter and
  for each direction. `sides=true` answers the three in one response; each side must be, field for
  field, the answer the separate `direction=` request gives.
* the cards anchored to the calendar month asked `/dashboard/summary` with no dates while the band
  beside them asked the same window, the 1st to today, by its dates. The page now asks the dates
  for both, so the answer with no dates must be, field for field, the answer with those dates.

Each comparison is exact equality of the JSON, never a tolerance: these are the same computation
over the same rows, and any difference is a figure the reader would see change.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
import time_machine
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

pytestmark = pytest.mark.asyncio

GBP_QUOTE = "0.83333"  # 1 GBP = 1.20 EUR
GBP_RATE = 1.0 / float(GBP_QUOTE)


def _txn(tid: str, day: date, amount: float, currency: str = "EUR", **over: object) -> Transaction:
    fields: dict[str, object] = {
        "id": tid,
        "account_id": "acc_share",
        "booking_date": day,
        "value_date": day,
        "amount": amount,
        "currency": currency,
        "description": "Shared row",
        "counterparty_name": "Party",
        "is_manual_override": False,
        "is_internal_transfer": False,
    }
    fields.update(over)
    return Transaction(**fields)


async def _seed(db: AsyncSession, *, gbp_rate: bool) -> None:
    db.add_all(
        [
            Account(
                id="acc_share",
                iban="NL22ABNA0555000777",
                name="Everyday",
                balance=1234.56,
                currency="EUR",
                is_active=True,
                is_manual=False,
                is_own_account=True,
            ),
            Account(
                id="acc_share_sav",
                iban="NL22ABNA0555000888",
                name="Savings",
                balance=800.0,
                currency="EUR",
                is_active=True,
                is_manual=False,
                is_own_account=True,
                manual_account_kind="savings",
            ),
            ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"),
        ]
    )
    if gbp_rate:
        db.add(ExchangeRate(currency="GBP", rate=GBP_RATE, quote=GBP_QUOTE, source="ecb"))
    await db.flush()
    july, sept = date(2026, 7, 3), date(2026, 9, 12)
    db.add_all(
        [
            # July: debits and credits in three currencies, cents that do not add up in floats.
            _txn("sh_d1", july, -10.01),
            _txn("sh_d2", july, -20.02, counterparty_name="Shop"),
            _txn("sh_c1", july, 4.07, description="Internet refund"),
            _txn("sh_gbp_d", july, -5.13, "GBP"),
            _txn("sh_gbp_c", july, 2.29, "GBP"),
            _txn("sh_usd_d", july, -0.07, "USD"),
            # An own-account transfer, both legs: in the count when asked, never in a net.
            _txn("sh_tr_out", july, -500.0, is_internal_transfer=True, description="To savings"),
            _txn(
                "sh_tr_in",
                july,
                500.0,
                account_id="acc_share_sav",
                is_internal_transfer=True,
                description="From everyday",
            ),
            # A duplicate the reader merged away: hidden from every figure.
            _txn("sh_dup", july, -10.01, duplicate_of_id="sh_d1"),
            # September, the dashboard's month: income, spending, a dollar and a transfer.
            _txn("sh_sep_in", sept, 2500.33, description="Salary"),
            _txn("sh_sep_out", sept, -1200.11),
            _txn("sh_sep_usd", sept, -19.99, "USD"),
            _txn("sh_sep_tr", sept, -300.0, is_internal_transfer=True, description="To savings"),
            _txn(
                "sh_sep_tr_in",
                sept,
                300.0,
                account_id="acc_share_sav",
                is_internal_transfer=True,
                description="From everyday",
            ),
        ]
    )
    await db.commit()


async def _get(client: AsyncClient, path: str, params: dict[str, Any]) -> dict[str, Any]:
    resp = await client.get(path, params=params)
    assert resp.status_code == 200, resp.text
    body: dict[str, Any] = resp.json()
    return body


#: The filters the foot is asked with, and the ones it may be: the whole ledger, the transfers
#: shown, a month with no rows, a search, the transfers kind, an account, and a direction set.
_FILTERS: list[dict[str, Any]] = [
    {},
    {"exclude_internal": "false"},
    {"from_date": "2026-07-01", "to_date": "2026-07-31"},
    {"from_date": "2026-08-01", "to_date": "2026-08-31"},
    {"search": "net"},
    {"kind": "transfers"},
    {"account_id": "acc_share", "exclude_internal": "false"},
    {"direction": "credit"},
    {"direction": "debit", "from_date": "2026-07-01", "to_date": "2026-07-31"},
]


@pytest.mark.parametrize("gbp_rate", [True, False], ids=["gbp-rate", "gbp-no-rate"])
@pytest.mark.parametrize(
    "params", _FILTERS, ids=lambda p: "&".join(f"{k}={v}" for k, v in p.items()) or "all"
)
async def test_the_foots_three_figures_in_one_answer_are_the_three_answers(
    client: AsyncClient,
    db_session: AsyncSession,
    base_currency: BaseCurrency,
    gbp_rate: bool,
    params: dict[str, Any],
) -> None:
    await _seed(db_session, gbp_rate=gbp_rate)
    path = "/api/v1/transactions/summary"

    plain = await _get(client, path, params)
    combined = await _get(client, path, {**params, "sides": "true"})

    # The whole is the answer it was, field for field; only `sides` is added.
    assert plain["sides"] is None
    assert {k: v for k, v in combined.items() if k != "sides"} == {
        k: v for k, v in plain.items() if k != "sides"
    }
    for side in ("credit", "debit"):
        if params.get("direction") in (None, side):
            alone = await _get(client, path, {**params, "direction": side})
            assert combined["sides"][side] == alone, side
        else:
            # A side the filter's own direction leaves out is not asked, and not answered.
            assert combined["sides"][side] is None, side


async def test_the_sides_carry_real_figures_so_the_equality_is_not_of_nothing(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed(db_session, gbp_rate=True)
    body = await _get(
        client,
        "/api/v1/transactions/summary",
        {"from_date": "2026-07-01", "to_date": "2026-07-31", "sides": "true"},
    )
    credit, debit = body["sides"]["credit"], body["sides"]["debit"]
    assert credit["base_currency"] == debit["base_currency"] == base_currency.code
    assert credit["net_base"] > 0 > debit["net_base"]
    assert credit["count"] > 0 and debit["count"] > 0
    # An empty month is answered as one, on each side: nothing counted, a net of zero.
    empty = await _get(
        client,
        "/api/v1/transactions/summary",
        {"from_date": "2026-08-01", "to_date": "2026-08-31", "sides": "true"},
    )
    for side in ("credit", "debit"):
        assert empty["sides"][side]["count"] == 0
        assert empty["sides"][side]["net_base"] == 0


@pytest.mark.parametrize(
    ("now", "first", "today"),
    [
        # A month with income, spending, a dollar and a transfer.
        ("2026-09-30 12:00:00", "2026-09-01", "2026-09-30"),
        # A month with no rows at all.
        ("2026-11-15 12:00:00", "2026-11-01", "2026-11-15"),
        # The 1st: a window of one day.
        ("2026-10-01 12:00:00", "2026-10-01", "2026-10-01"),
    ],
    ids=["september", "an-empty-month", "the-first"],
)
@pytest.mark.parametrize("gbp_rate", [True, False], ids=["gbp-rate", "gbp-no-rate"])
async def test_the_summary_without_dates_is_the_summary_of_the_month_to_date(
    client: AsyncClient,
    db_session: AsyncSession,
    base_currency: BaseCurrency,
    gbp_rate: bool,
    now: str,
    first: str,
    today: str,
) -> None:
    await _seed(db_session, gbp_rate=gbp_rate)
    path = "/api/v1/dashboard/summary"
    # The clock stands still, so the traces' `computed_at` is one instant in both answers.
    with time_machine.travel(now, tick=False):
        undated = await _get(client, path, {})
        dated = await _get(client, path, {"from_date": first, "to_date": today})
    assert undated == dated
    # Not a comparison of two empty answers: the net worth is there in both.
    assert dated["base_currency"] == base_currency.code
    assert dated["accounts_balance_total"] is not None
