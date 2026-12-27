"""Accounts and transactions in exact money (#1849, #1850, ADR-0045).

The two endpoint files summed and compared floats: the selection's totals were float sums converted
row group by row group and sent unrounded, a reconcile's derived balance was a float sum, a split
and a transfer's two legs were compared within half a cent, a loan was "in credit" only past half a
cent. Half a cent is two decimals' tolerance: in a currency of three (KWD) it let a split that is a
fils off pass, offered a leg that is four fils off and left a loan in credit. Each figure is now
the twins summed per currency, each currency's total converted once, and compared to the minor unit.
The panel's totals and an account's three terms come from the server. Every figure test runs with
EUR and with USD as the base; the old float figure is worked out beside it, to the cent.
"""

from __future__ import annotations

import math
import time
from collections.abc import Callable
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from types import SimpleNamespace

import pytest
from httpx import AsyncClient
from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.transaction import Transaction
from app.schemas.money import AmountNumber
from app.services import transaction_search
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

pytestmark = pytest.mark.asyncio

CENT = Decimal("0.01")


def _cents(value: Decimal | float) -> Decimal:
    """A figure to the cent, half away from zero: the one rounding (ADR-0045)."""
    return Decimal(repr(value) if isinstance(value, float) else value).quantize(CENT, ROUND_HALF_UP)


def _in_base(eur: str, base: BaseCurrency) -> Decimal:
    """A euro figure as the base holds it: converted once."""
    return Decimal(eur) if base.code == "EUR" else _cents(Decimal(eur) * USD_QUOTE)


def _usd_in_base(usd: str, base: BaseCurrency) -> Decimal:
    return Decimal(usd) if base.code == "USD" else _cents(Decimal(usd) / USD_QUOTE)


def _quote_usd(db: AsyncSession) -> None:
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))


def _account(id_: str, currency: str, balance: float, **over: object) -> Account:
    fields: dict[str, object] = {
        "id": id_,
        "iban": f"NL00EXACT{id_.upper():0>10}"[:34],
        "name": id_,
        "balance": balance,
        "currency": currency,
        "is_active": True,
        "is_manual": False,
        "is_own_account": True,
        "balance_source": "provider",
    }
    fields.update(over)
    return Account(**fields)


def _row(id_: str, account: str, amount: float, currency: str, **over: object) -> Transaction:
    day = over.pop("day", today_local())
    fields: dict[str, object] = {
        "id": id_,
        "account_id": account,
        "booking_date": day,
        "value_date": day,
        "amount": amount,
        "currency": currency,
        "description": f"row {id_}",
        "counterparty_name": "Party",
        "is_manual_override": False,
        "is_internal_transfer": False,
    }
    fields.update(over)
    return Transaction(**fields)


# ── The selection's totals ────────────────────────────────────────────────────────────────────────


async def test_the_summary_is_each_currencys_total_converted_once(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    _quote_usd(db_session)
    db_session.add(_account("sum_eur", "EUR", 0.0))
    eur = [0.1, 0.2, -33.33]
    usd = [-33.33, -33.33, -33.34]
    db_session.add_all(
        [_row(f"sum_e{i}", "sum_eur", amount, "EUR") for i, amount in enumerate(eur)]
        + [_row(f"sum_u{i}", "sum_eur", amount, "USD") for i, amount in enumerate(usd)]
    )
    await db_session.commit()

    body = (
        await client.get(
            "/api/v1/transactions/summary", params={"account_id": "sum_eur", "exclude_internal": "false"}
        )
    ).json()

    # Each currency's total, converted once: 33.63 EUR and 100.00 USD in absolute value.
    total = _in_base("33.63", base_currency) + _usd_in_base("100.00", base_currency)
    net = _in_base("-33.03", base_currency) + _usd_in_base("-100.00", base_currency)
    assert body["base_currency"] == base_currency.code
    assert Decimal(repr(body["total_abs_base"])) == total
    assert Decimal(repr(body["net_base"])) == net
    # The old float figure (each currency's float sum converted at the float rate), to the cent.
    rate = {"EUR": 1.0, "USD": USD_RATE}
    old_abs = sum(abs(a) for a in eur) * rate["EUR"] / rate[base_currency.code] + sum(
        abs(a) for a in usd
    ) * rate["USD"] / rate[base_currency.code]
    old_net = sum(eur) * rate["EUR"] / rate[base_currency.code] + sum(usd) * rate["USD"] / rate[
        base_currency.code
    ]
    assert _cents(old_abs) == total
    assert _cents(old_net) == net


async def test_a_currency_without_a_quote_withholds_the_total_and_names_itself(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    _quote_usd(db_session)
    db_session.add(_account("sum_chf", "EUR", 0.0))
    db_session.add_all([_row("chf_1", "sum_chf", -5.0, "CHF"), _row("chf_2", "sum_chf", -5.0, "EUR")])
    await db_session.commit()

    body = (await client.get("/api/v1/transactions/summary", params={"account_id": "sum_chf"})).json()

    assert body["total_abs_base"] is None
    assert body["net_base"] is None
    assert body["unconvertible_currencies"] == ["CHF"]
    assert body["count"] == 2


# ── A row in another currency than its account ───────────────────────────────────────────────────


async def test_a_dollar_row_on_a_euro_account_and_the_reverse(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """The reconcile converts each currency's total into the ACCOUNT's currency, whatever the base."""
    _quote_usd(db_session)
    db_session.add_all([_account("rc_eur", "EUR", 100.0), _account("rc_usd", "USD", 100.0)])
    db_session.add_all(
        [
            _row("rc_e1", "rc_eur", 0.1, "EUR"),
            _row("rc_e2", "rc_eur", 0.2, "EUR"),
            _row("rc_e3", "rc_eur", -12.5, "USD"),
            _row("rc_u1", "rc_usd", 10.0, "EUR"),
            _row("rc_u2", "rc_usd", 0.07, "USD"),
        ]
    )
    await db_session.commit()

    on_euros = (await client.get("/api/v1/accounts/rc_eur/reconcile")).json()
    on_dollars = (await client.get("/api/v1/accounts/rc_usd/reconcile")).json()

    # 0.10 + 0.20 EUR and -12.50 USD = -10.00 EUR: -9.70, never 0.30000000000000004 - 10.
    assert Decimal(repr(on_euros["derived_balance"])) == Decimal("-9.70")
    assert Decimal(repr(on_euros["difference"])) == Decimal("109.70")
    # 10.00 EUR = 12.50 USD, and 0.07 USD: 12.57.
    assert Decimal(repr(on_dollars["derived_balance"])) == Decimal("12.57")
    assert Decimal(repr(on_dollars["difference"])) == Decimal("87.43")
    assert on_euros["transaction_count"] == 3


async def test_a_reconcile_writes_a_difference_smaller_than_half_a_cent_in_fils(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(_account("rc_kwd", "KWD", 1.003))
    db_session.add(_row("rc_k1", "rc_kwd", 1.0, "KWD"))
    await db_session.commit()

    applied = await client.post("/api/v1/accounts/rc_kwd/reconcile")

    assert applied.status_code == 200, applied.text
    assert applied.json()["balance"] == 1.0
    log = (await client.get("/api/v1/accounts/rc_kwd/balance-adjustments")).json()
    assert [(e["old_balance"], e["new_balance"], e["delta"]) for e in log] == [(1.003, 1.0, -0.003)]


# ── Splits, legs and loans, to the minor unit ────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("currency", "parent", "parts", "adds_up"),
    [
        ("KWD", -10.0, [-3.333, -6.666], False),
        ("KWD", -10.0, [-3.334, -6.666], True),
        ("EUR", -10.0, [-3.33, -6.66], False),
        ("EUR", -10.0, [-3.34, -6.66], True),
        ("JPY", -1000.0, [-333.0, -666.0], False),
    ],
)
async def test_a_split_must_add_up_to_its_row_exactly(
    client: AsyncClient,
    db_session: AsyncSession,
    currency: str,
    parent: float,
    parts: list[float],
    adds_up: bool,
) -> None:
    db_session.add_all(
        [
            Category(id="cat_sx_a", name="Split A", color="#71717a"),
            Category(id="cat_sx_b", name="Split B", color="#71717a"),
            _account("sx_acc", currency, 0.0),
            _row("sx_row", "sx_acc", parent, currency),
        ]
    )
    await db_session.commit()

    response = await client.patch(
        "/api/v1/transactions/sx_row",
        json={"splits": [{"category_id": f"cat_sx_{n}", "amount": a} for n, a in zip("ab", parts, strict=True)]},
    )

    if adds_up:
        assert response.status_code == 200, response.text
        assert [part["amount"] for part in response.json()["splits"]] == parts
    else:
        assert response.status_code == 422, response.text
        assert "sum to the transaction amount" in response.text


async def test_transfer_candidates_and_the_partner_link_compare_the_twins(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add_all([_account("tl_a", "KWD", 0.0), _account("tl_b", "KWD", 0.0)])
    db_session.add_all(
        [
            _row("tl_out", "tl_a", -1.0, "KWD"),
            _row("tl_near", "tl_b", 1.004, "KWD", day=today_local() - timedelta(days=1)),
            _row("tl_same", "tl_b", 1.0, "KWD", day=today_local() - timedelta(days=2)),
        ]
    )
    await db_session.commit()

    offered = (await client.get("/api/v1/transactions/tl_out/transfer-candidates")).json()
    near = await client.post("/api/v1/transactions/tl_out/transfer-partner", json={"partner_id": "tl_near"})
    same = await client.post("/api/v1/transactions/tl_out/transfer-partner", json={"partner_id": "tl_same"})

    # Four fils is not the same amount, however close: only the leg of exactly 1.000 KWD.
    assert [(row["id"], row["amount"]) for row in offered] == [("tl_same", 1.0)]
    assert near.status_code == 422, near.text
    assert same.status_code == 200, same.text
    assert same.json()["matched_transfer_id"] == "tl_same"


async def test_a_loan_takes_no_credit_of_a_few_fils(client: AsyncClient, db_session: AsyncSession) -> None:
    created = await client.post(
        "/api/v1/accounts",
        json={
            "iban": "NL00EXACTLOANKWD0001",
            "currency": "KWD",
            "balance": -1.0,
            "account_kind": "debt",
        },
    )
    assert created.status_code == 201, created.text

    typed = await client.post(
        "/api/v1/transactions/manual",
        json={
            "account_id": created.json()["id"],
            "booking_date": today_local().isoformat(),
            "amount": 1.003,
            "kind": "income",
        },
    )

    assert typed.status_code == 422, typed.text
    assert typed.json()["detail"]["code"] == "loan.in_credit"


# ── What goes in comes back ──────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("currency", "balance", "amount", "restated"),
    [
        ("EUR", 1234.56, -0.07, 1234567890123.45),
        ("USD", 0.3, -12.5, 0.1),
        ("JPY", 1234.0, -1250.0, 999999999999999.0),
        ("KWD", -1.234, 0.001, 12.345),
    ],
)
async def test_every_amount_sent_reads_back_as_sent(
    client: AsyncClient,
    db_session: AsyncSession,
    currency: str,
    balance: float,
    amount: float,
    restated: float,
) -> None:
    created = await client.post(
        "/api/v1/accounts",
        json={"iban": f"NL00EXACTTRIP{currency}0001", "currency": currency, "balance": balance,
              "account_kind": "checking"},
    )
    assert created.status_code == 201, created.text
    account_id = created.json()["id"]
    assert created.json()["balance"] == balance

    typed = await client.post(
        "/api/v1/transactions/manual",
        json={"account_id": account_id, "booking_date": today_local().isoformat(), "amount": amount},
    )
    assert typed.status_code == 201, typed.text
    assert typed.json()["amount"] == amount
    moved = (await client.get(f"/api/v1/accounts/{account_id}")).json()["balance"]
    assert Decimal(repr(moved)) == Decimal(repr(balance)) + Decimal(repr(amount))

    patched = await client.patch(f"/api/v1/accounts/{account_id}", json={"balance": restated})
    assert patched.status_code == 200, patched.text
    assert patched.json()["balance"] == restated
    listed = (await client.get("/api/v1/transactions", params={"account_id": account_id})).json()
    assert [row["amount"] for row in listed["items"]] == [amount]


@pytest.mark.parametrize(("currency", "amount"), [("JPY", 12.5), ("EUR", 1.005), ("KWD", 0.0005)])
async def test_an_amount_off_its_currencys_grid_is_refused(
    client: AsyncClient, currency: str, amount: float
) -> None:
    created = await client.post(
        "/api/v1/accounts",
        json={"iban": f"NL00EXACTGRID{currency}0001", "currency": currency, "balance": amount},
    )
    assert created.status_code == 422, created.text


async def test_a_row_whose_currency_names_no_grid_still_lists(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """An import kept what a currency cell held before #1886 ("€", "202"): such a row is read at
    the hundredth its twin was written at, never a 500 for the whole page."""
    db_session.add_all([_account("odd_acc", "€", 12.5), _row("odd_1", "odd_acc", -5.25, "€"),
                        _row("odd_2", "odd_acc", -1.0, "202")])
    await db_session.commit()

    listed = await client.get("/api/v1/transactions", params={"account_id": "odd_acc"})
    account = await client.get("/api/v1/accounts/odd_acc")

    assert listed.status_code == 200, listed.text
    assert sorted(row["amount"] for row in listed.json()["items"]) == [-5.25, -1.0]
    assert account.status_code == 200, account.text
    assert account.json()["balance"] == 12.5
    assert account.json()["currency"] == "€"


async def test_a_figure_finds_its_amount_exactly_in_each_currency(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add_all([_account("sr_eur", "EUR", 0.0), _account("sr_kwd", "KWD", 0.0),
                        _account("sr_jpy", "JPY", 0.0)])
    db_session.add_all([
        _row("sr_e", "sr_eur", -1.0, "EUR"),
        _row("sr_k", "sr_kwd", -1.004, "KWD"),
        _row("sr_j", "sr_jpy", -1250.0, "JPY"),
        _row("sr_e2", "sr_eur", 12.5, "EUR"),
    ])
    await db_session.commit()

    async def found(search: str) -> list[str]:
        listed = (await client.get("/api/v1/transactions", params={"search": search})).json()
        return sorted(row["id"] for row in listed["items"])

    assert await found("1,00") == ["sr_e"]
    assert await found("1,004") == ["sr_k"]
    assert await found("12,50") == ["sr_e2"]
    assert await found("1250") == ["sr_j"]


# ── The panel's totals and an account's three terms, from the server ──────────────────────────────


async def test_the_accounts_summary_totals_each_currency_once(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    _quote_usd(db_session)
    db_session.add_all(
        [
            _account("as_eur", "EUR", 1000.1),
            _account("as_usd", "USD", 100.07),
            _account("as_pot", "EUR", 50.05, is_manual=True, balance_source="user"),
            _account("as_hid", "EUR", 999.0, hidden_by_user=True),
        ]
    )
    await db_session.commit()

    body = (await client.get("/api/v1/accounts/summary")).json()

    linked = _in_base("1000.10", base_currency) + _usd_in_base("100.07", base_currency)
    manual = _in_base("50.05", base_currency)
    assert body["base_currency"] == base_currency.code
    assert body["count"] == 3
    assert [(g["group"], g["count"], Decimal(repr(g["total_base"]))) for g in body["groups"]] == [
        ("linked", 2, linked),
        ("manual", 1, manual),
    ]
    # Each currency's total converted once: the two euro accounts are one total of 1050.15.
    assert Decimal(repr(body["total_base"])) == _in_base("1050.15", base_currency) + _usd_in_base(
        "100.07", base_currency
    )
    assert body["converted"] is True
    assert body["unconvertible_currencies"] == []


async def test_a_balance_nobody_stated_withholds_its_group_and_the_total(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    _quote_usd(db_session)
    db_session.add_all(
        [
            _account("ab_eur", "EUR", 10.0),
            _account("ab_pot", "EUR", 0.0, is_manual=True, balance_source="absent"),
        ]
    )
    await db_session.commit()

    body = (await client.get("/api/v1/accounts/summary")).json()

    assert body["total_base"] is None
    assert [g["total_base"] is None for g in body["groups"]] == [False, True]


async def test_an_accounts_flows_are_three_terms_in_the_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    _quote_usd(db_session)
    first = today_local().replace(day=1)
    db_session.add(_account("fl_acc", "EUR", 0.0))
    db_session.add_all(
        [
            _row("fl_in", "fl_acc", 100.0, "EUR", day=first),
            _row("fl_out", "fl_acc", -40.1, "EUR", day=first),
            _row("fl_usd", "fl_acc", -12.5, "USD", day=first),
            _row("fl_move", "fl_acc", -20.0, "EUR", day=first, is_internal_transfer=True),
            _row("fl_before", "fl_acc", -99.0, "EUR", day=first - timedelta(days=1)),
            _row("fl_dup", "fl_acc", -40.1, "EUR", day=first, duplicate_of_id="fl_out"),
        ]
    )
    await db_session.commit()

    body = (await client.get("/api/v1/accounts/fl_acc/flows")).json()

    income = _in_base("100.00", base_currency)
    expenses = _in_base("-40.10", base_currency) + _usd_in_base("-12.50", base_currency)
    transfers = _in_base("-20.00", base_currency)
    assert body["base_currency"] == base_currency.code
    assert body["count"] == 4
    assert [Decimal(repr(body[k])) for k in ("income", "expenses", "transfers", "net")] == [
        income,
        expenses,
        transfers,
        income + expenses + transfers,
    ]
    missing = await client.get("/api/v1/accounts/nope/flows", params={"from_date": date(2026, 1, 1).isoformat()})
    assert missing.status_code == 404


# ── After review: what a stored row, an absurd figure and a second odd code do ───────────────────


async def test_a_stored_split_part_that_is_no_figure_still_lists(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """The update refuses a part that is not finite; one stored before it did must not fail the
    whole page (#1624's rule for the read side)."""
    parts = [{"category_id": "cat_nf_a", "amount": math.nan}, {"category_id": "cat_nf_a", "amount": -10.0}]
    db_session.add_all([
        Category(id="cat_nf_a", name="NF A", color="#71717a"),
        _account("nf_acc", "EUR", 0.0),
        _row("nf_row", "nf_acc", -10.0, "EUR", splits=parts),
    ])
    await db_session.commit()

    listed = await client.get("/api/v1/transactions", params={"account_id": "nf_acc"})
    refused = await client.patch(
        "/api/v1/transactions/nf_row",
        content='{"splits": [{"category_id": "cat_nf_a", "amount": NaN}]}',
        headers={"content-type": "application/json"},
    )

    assert listed.status_code == 200, listed.text
    assert [part["amount"] for part in listed.json()["items"][0]["splits"]] == [None, -10.0]
    assert refused.status_code == 422, refused.text


async def test_a_new_amount_on_a_manual_row_with_such_a_part_is_refused_not_a_500(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(Category(id="cat_nf_m", name="NF M", color="#71717a"))
    await db_session.commit()
    created = await client.post(
        "/api/v1/accounts", json={"iban": "NL00EXACTNFSPLIT0001", "currency": "EUR", "balance": 50.0,
                                  "account_kind": "checking"},
    )
    typed = await client.post(
        "/api/v1/transactions/manual",
        json={"account_id": created.json()["id"], "booking_date": today_local().isoformat(), "amount": -10.0},
    )
    row = await db_session.get(Transaction, typed.json()["id"])
    assert row is not None
    row.splits = [{"category_id": "cat_nf_m", "amount": math.nan}, {"category_id": "cat_nf_m", "amount": -10.0}]
    await db_session.commit()

    retyped = await client.patch(f"/api/v1/transactions/{row.id}", json={"amount": -12.0})

    assert retyped.status_code == 422, retyped.text
    assert "sum to the transaction amount" in retyped.text


_REACH_WORDS = "at most eighteen digits before the point and eighteen after it"


def _assert_refused_by_reach(body: object, where: list[str]) -> None:
    """The 422 is request validation's, on `where`, and its reason is `AmountNumber`'s reach rule."""
    assert isinstance(body, dict) and isinstance(body.get("detail"), list), body
    assert any(
        list(error.get("loc", [])) == where and _REACH_WORDS in error.get("msg", "") for error in body["detail"]
    ), body


@pytest.mark.parametrize("path", ["", "/summary", "/export"])
async def test_an_amount_filter_past_any_reach_answers_at_once(client: AsyncClient, path: str) -> None:
    """The old float filter read 1e999999 as infinity and answered an empty selection (200); the
    exact one is refused (422) by `AmountNumber`'s reach rule while the request is read, before any
    route code turns the bound into seconds of integer work. The refusal is the request
    validation's own, on the query parameter, with the reach rule's words: no wall clock needed."""
    response = await client.get(f"/api/v1/transactions{path}", params={"min_amount": "1e999999"})

    assert response.status_code == 422, response.text
    _assert_refused_by_reach(response.json(), ["query", "min_amount"])


@pytest.mark.parametrize(
    ("least", "most", "found"),
    [
        ("1e999999", None, []),
        ("-1e999999", "1e999999", ["aw_e", "aw_j", "aw_k", "aw_z"]),
        (None, "-1e999999", []),
        ("1e-9999999", None, ["aw_k"]),
        ("-0.0001", "0", ["aw_z"]),
    ],
)
async def test_the_amount_filter_compares_a_bound_before_it_converts_it(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch, least: str | None, most: str | None, found: list[str]
) -> None:
    db_session.add_all([
        _account("aw_eur", "EUR", 0.0), _account("aw_jpy", "JPY", 0.0), _account("aw_kwd", "KWD", 0.0),
        _row("aw_e", "aw_eur", -1.0, "EUR"), _row("aw_j", "aw_jpy", -1250.0, "JPY"),
        _row("aw_k", "aw_kwd", 0.001, "KWD"), _row("aw_z", "aw_eur", 0.0, "EUR"),
    ])
    await db_session.commit()

    # Compared before it is converted: `math.ceil` and `math.floor` turn a bound into minor units,
    # and each is weighed here before it runs, so a bound past the twin bound that reaches them
    # (a clamp after the conversion, or none) fails at once instead of building an integer of a
    # million digits (126 s of CPU time on 16 October 2026). CPU time stands behind it, for a
    # conversion by any other road: the clamped filter is built in milliseconds.
    bound = transaction_search._TWIN_BOUND

    def weighed(round_: Callable[[Decimal], int]) -> Callable[[Decimal], int]:
        def converted(value: Decimal) -> int:
            assert abs(value) < bound, f"a bound of {value} was converted before it was compared"
            return round_(value)

        return converted

    monkeypatch.setattr(
        transaction_search,
        "math",
        SimpleNamespace(**{**vars(math), "ceil": weighed(math.ceil), "floor": weighed(math.floor)}),
    )
    started = time.process_time()
    condition = transaction_search.amount_within(
        None if least is None else Decimal(least), None if most is None else Decimal(most)
    )
    assert time.process_time() - started < 5.0
    monkeypatch.setattr(transaction_search, "math", math)
    # Every bound the condition binds is a whole number of minor units within the twin bound (the
    # condition also binds each currency code, text, beside its decimals).
    numbers = [value for value in condition.compile().params.values() if not isinstance(value, str)]
    assert numbers
    assert all(type(value) is int and -bound <= value <= bound for value in numbers), numbers
    rows = (await db_session.execute(select(Transaction.id).where(condition))).scalars().all()
    assert sorted(rows) == found


_AN_AMOUNT: TypeAdapter[Decimal] = TypeAdapter(AmountNumber)


@pytest.mark.parametrize(
    "value",
    [
        "1e309", "1e200000", "1e9999999", "-1e9999999", "1e18", "-1e18", 1e22, "1000000000000000000.5",
        "1e-2000000", "1e-4000000", "-1e-99999999999", "1e-19", "0.0000000000000000001", 5e-324,
        "1." + "0" * 30 + "1",
    ],
)
async def test_an_amount_past_what_any_twin_holds_is_refused_at_once(value: object) -> None:
    """Refused by the reach rule itself, the first check after the number is read: nothing that
    works the amount's digits runs before it."""
    with pytest.raises(ValidationError, match=_REACH_WORDS):
        _AN_AMOUNT.validate_python(value)


@pytest.mark.parametrize(
    ("value", "read"),
    [
        ("999999999999999999", "999999999999999999"),
        ("-999999999999999999.999999999999999999", "-999999999999999999.999999999999999999"),
        ("0.000000000000000001", "1E-18"),
        ("1.5" + "0" * 40, "1.5"),
        (2**53 + 1, "9007199254740993"),
        (1e17, "1E+17"),
        ("0E+30", "0"),
        ("0E-99999999999", "0"),
        (0.30000000000000004, "0.30000000000000004"),
    ],
)
async def test_an_amount_within_reach_is_still_read_as_written(value: object, read: str) -> None:
    assert _AN_AMOUNT.validate_python(value) == Decimal(read)


@pytest.mark.parametrize("value", ["1e200000", "-1e200000", "1e-2000000", "1e-4000000"])
async def test_a_balance_past_reach_is_refused_before_the_grid_is_worked(
    client: AsyncClient, value: str
) -> None:
    """Refused by the reach rule while the body is read, not by the grid check after the route has
    worked the amount's digits against the currency's grid."""
    response = await client.post(
        "/api/v1/accounts", json={"iban": "NL00EXACTREACH00001", "currency": "EUR", "balance": value}
    )

    assert response.status_code == 422, response.text
    _assert_refused_by_reach(response.json(), ["body", "balance"])


async def _base(db_session: AsyncSession, code: str) -> None:
    db_session.add(AppSetting(key="BASE_CURRENCY", value=code))
    await db_session.commit()


@pytest.mark.parametrize(
    ("base", "field", "value"),
    [
        ("EUR", "savings_goal", 12.345),
        ("EUR", "savings_goal", 0.004),
        ("JPY", "savings_goal", 0.4),
        ("JPY", "savings_goal", 99.5),
        ("KWD", "low_balance_threshold", 1.0005),
        ("JPY", "low_balance_threshold", 12.5),
        ("EUR", "savings_goal", 1e17),
        ("EUR", "savings_goal", "1e309"),
    ],
)
async def test_a_goal_or_a_threshold_off_the_bases_grid_or_past_reach_is_refused(
    client: AsyncClient, db_session: AsyncSession, base: str, field: str, value: object
) -> None:
    await _base(db_session, base)
    db_session.add(_account("gt_acc", base, 0.0, is_manual=True, balance_source="user"))
    await db_session.commit()

    response = await client.patch("/api/v1/accounts/gt_acc", json={field: value})

    assert response.status_code == 422, response.text
    assert (await client.get("/api/v1/accounts/gt_acc")).json()[field] is None


@pytest.mark.parametrize(
    ("code", "goal", "threshold", "first", "retyped", "parts"),
    [
        ("EUR", 12.34, 100.05, -10.0, -12.34, [-2.34, -10.0]),
        ("USD", 0.1, 0.3, -0.3, -0.1, [-0.07, -0.03]),
        ("JPY", 12.0, 99.0, -1000.0, -1250.0, [-250.0, -1000.0]),
        ("KWD", 12.345, 0.001, -1.0, -1.005, [-0.005, -1.0]),
    ],
)
async def test_a_goal_a_threshold_a_retyped_amount_and_a_split_read_back_as_sent(
    client: AsyncClient,
    db_session: AsyncSession,
    code: str,
    goal: float,
    threshold: float,
    first: float,
    retyped: float,
    parts: list[float],
) -> None:
    await _base(db_session, code)
    db_session.add_all([Category(id="cat_rt_a", name="RT A", color="#71717a"),
                        Category(id="cat_rt_b", name="RT B", color="#71717a")])
    await db_session.commit()
    created = await client.post(
        "/api/v1/accounts",
        json={"iban": f"NL00EXACTROUND{code}01", "currency": code, "balance": 100.0, "account_kind": "checking"},
    )
    account = created.json()["id"]

    patched = await client.patch(
        f"/api/v1/accounts/{account}", json={"savings_goal": goal, "low_balance_threshold": threshold}
    )
    assert patched.status_code == 200, patched.text
    read = (await client.get(f"/api/v1/accounts/{account}")).json()
    assert (read["savings_goal"], read["low_balance_threshold"]) == (goal, threshold)

    typed = await client.post(
        "/api/v1/transactions/manual",
        json={"account_id": account, "booking_date": today_local().isoformat(), "amount": first},
    )
    row = typed.json()["id"]
    again = await client.patch(f"/api/v1/transactions/{row}", json={"amount": retyped})
    assert again.status_code == 200, again.text
    split = await client.patch(
        f"/api/v1/transactions/{row}",
        json={"splits": [{"category_id": f"cat_rt_{n}", "amount": a} for n, a in zip("ab", parts, strict=True)]},
    )
    assert split.status_code == 200, split.text

    listed = (await client.get("/api/v1/transactions", params={"account_id": account})).json()["items"]
    assert [(item["amount"], [p["amount"] for p in item["splits"]]) for item in listed] == [(retyped, parts)]
    balance = (await client.get(f"/api/v1/accounts/{account}")).json()["balance"]
    assert Decimal(repr(balance)) == Decimal(100) + Decimal(repr(retyped))


async def test_the_panels_groups_add_up_to_its_total(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """V8: lines shown with their total add up to it. 10.02 EUR is 12.525 USD, so each group on its
    own reads 12.53 while the 20.04 EUR of both reads 25.05."""
    _quote_usd(db_session)
    db_session.add_all([
        _account("sp_link", "EUR", 10.02),
        _account("sp_pot", "EUR", 10.02, is_manual=True, balance_source="user"),
    ])
    await db_session.commit()

    body = (await client.get("/api/v1/accounts/summary")).json()

    groups = [Decimal(repr(group["total_base"])) for group in body["groups"]]
    assert Decimal(repr(body["total_base"])) == _in_base("20.04", base_currency)
    assert sum(groups) == Decimal(repr(body["total_base"]))
    assert all(abs(group - _in_base("10.02", base_currency)) <= CENT for group in groups)


async def test_the_panels_groups_add_up_to_its_total_beside_a_loan(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """V8 over both signs (#1919). At 1.111111 dollars a euro, 1,000.05 dollars linked is 900.05 on
    its own and a loan of 2,000 dollars kept by hand -1,800.00: -899.95 together, while the total
    of -999.95 dollars is -899.96. Spread, the groups are 900.04 and -1,800.00."""
    db_session.add(ExchangeRate(currency="USD", rate=1.0 / 1.111111, quote="1.111111", source="ecb"))
    db_session.add_all([
        _account("sl_link", "USD", 1000.05),
        _account("sl_loan", "USD", -2000.0, is_manual=True, manual_account_kind="debt",
                 balance_source="user"),
    ])
    await db_session.commit()

    body = (await client.get("/api/v1/accounts/summary")).json()

    groups = [Decimal(repr(group["total_base"])) for group in body["groups"]]
    assert Decimal(repr(body["total_base"])) == Decimal("-899.96")
    assert groups == [Decimal("900.04"), Decimal("-1800.00")]
    assert sum(groups) == Decimal(repr(body["total_base"]))


async def test_two_codes_that_name_no_currency_are_two_currencies(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """"€" and "202" (imports before #1886) have no rate, so a sum of both is unanswerable, as the
    rate table answered it (409); a sum of one with itself is not."""
    db_session.add_all([
        _account("odd_two", "€", 12.5), _row("odd_t1", "odd_two", -5.25, "€"), _row("odd_t2", "odd_two", -1.0, "202"),
        _account("odd_one", "€", 12.5), _row("odd_o1", "odd_one", -5.25, "€"), _row("odd_o2", "odd_one", -1.0, "€"),
    ])
    await db_session.commit()

    two = await client.get("/api/v1/accounts/odd_two/reconcile")
    applied = await client.post("/api/v1/accounts/odd_two/reconcile")
    one = await client.get("/api/v1/accounts/odd_one/reconcile")

    assert two.status_code == 409, two.text
    assert applied.status_code == 409, applied.text
    assert one.status_code == 200, one.text
    assert one.json()["derived_balance"] == -6.25


async def test_a_pot_moved_by_a_row_in_another_code_that_names_none_keeps_its_own_currency(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add_all([
        _account("odd_pot", "€", 0.0, is_manual=True, balance_source="user",
                 balance_as_of=today_local() - timedelta(days=5)),
        _account("odd_src", "202", 0.0),
        _row("odd_mv", "odd_src", -3.0, "202", moved_manual_account_id="odd_pot"),
    ])
    await db_session.commit()

    moved = (await client.get("/api/v1/accounts/odd_pot/movements")).json()

    assert [(m["amount"], m["currency"]) for m in moved] == [(3.0, "202")]


async def test_a_currency_with_no_rate_is_named_as_stored_on_every_total(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add_all([
        _account("odd_nm", "€", 12.5), _row("odd_n1", "odd_nm", -5.25, "€"), _row("odd_n2", "odd_nm", -1.0, "202"),
    ])
    await db_session.commit()

    panel = (await client.get("/api/v1/accounts/summary")).json()
    flows = (await client.get("/api/v1/accounts/odd_nm/flows")).json()
    selection = (await client.get("/api/v1/transactions/summary", params={"account_id": "odd_nm"})).json()

    assert panel["unconvertible_currencies"] == ["€"]
    assert flows["unconvertible_currencies"] == ["202", "€"]
    assert selection["unconvertible_currencies"] == ["202", "€"]


async def test_a_rename_of_a_loan_a_few_fils_in_credit_is_not_refused(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A loan at +0.003 KWD, as the transfer matcher could leave one while it allowed half a cent
    (before #1849), must stay editable; only a balance stated or a kind made `debt` is judged."""
    db_session.add_all([
        _account("ln_kwd", "KWD", 0.003, is_manual=True, manual_account_kind="debt", balance_source="user"),
        _account("ln_sav", "EUR", 5.0, is_manual=True, manual_account_kind="savings", balance_source="user"),
    ])
    await db_session.commit()

    renamed = await client.patch("/api/v1/accounts/ln_kwd", json={"name": "Car loan", "manual_account_kind": "debt"})
    restated = await client.patch("/api/v1/accounts/ln_kwd", json={"balance": 0.003})
    made_a_debt = await client.patch("/api/v1/accounts/ln_sav", json={"manual_account_kind": "debt"})

    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "Car loan"
    assert restated.status_code == 422, restated.text
    assert made_a_debt.status_code == 422, made_a_debt.text


async def test_an_accounts_flows_refuse_a_period_that_ends_before_it_starts(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(_account("fl_rev", "EUR", 0.0))
    await db_session.commit()

    response = await client.get(
        "/api/v1/accounts/fl_rev/flows", params={"from_date": "2026-02-01", "to_date": "2026-01-01"}
    )

    assert response.status_code == 422, response.text
