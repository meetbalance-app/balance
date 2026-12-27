"""Holdings, the settings answers and the duplicate checks in exact money (#1849, #1850, slice S6).

The read models of the assets, the investments, the wallets, the categories, the counterparty page,
the settings and the tester's sample send their money from the whole-minor-unit twins as `Money`
(`MoneyNumber`), and each answer with a figure in the base names it (`base_currency`). What the app
sends in is an `AmountNumber`, read into a `Decimal` without a float. Run on both bases, with
currencies of no, two and three decimals (JPY, EUR and USD, KWD) and a coin's eight.
"""
from __future__ import annotations

import math

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.category import Category
from app.models.crypto_wallet import CryptoWallet
from app.models.exchange_rate import ExchangeRate
from app.models.investment import Investment
from app.models.manual_asset import ManualAsset
from app.models.transaction import Transaction
from app.services import crypto_service, duplicate_pairs, same_booking
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency


async def _usd_quote(db: AsyncSession) -> None:
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    await db.commit()


def _in_base(base: BaseCurrency, eur: str, usd: str) -> float:
    return float(eur if base.code == "EUR" else usd)


# -- Manual assets ----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("currency", "value"), [("JPY", 1234), ("EUR", 1234.56), ("USD", 100.01), ("KWD", 1.234)]
)
async def test_an_asset_goes_in_and_comes_out_on_its_grid(
    client: AsyncClient, base_currency: BaseCurrency, currency: str, value: float
) -> None:
    created = await client.post(
        "/api/v1/assets", json={"name": "a", "kind": "valuable", "current_value": value, "currency": currency}
    )
    assert created.status_code == 201, created.text
    assert created.json()["current_value"] == value
    listed = (await client.get("/api/v1/assets")).json()
    assert [row["current_value"] for row in listed] == [value]
    assert listed[0]["base_currency"] == base_currency.code
    history = (await client.get(f"/api/v1/assets/{listed[0]['id']}/valuations")).json()
    assert [row["value"] for row in history] == [value]


async def test_each_asset_names_its_value_in_the_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _usd_quote(db_session)
    db_session.add_all(
        [
            ManualAsset(id="ast_usd", name="u", kind="valuable", current_value=100.01, currency="USD"),
            ManualAsset(id="ast_eur", name="e", kind="valuable", current_value=50.0, currency="EUR"),
            ManualAsset(id="ast_chf", name="c", kind="valuable", current_value=10.0, currency="CHF"),
        ]
    )
    await db_session.commit()
    rows = {row["id"]: row for row in (await client.get("/api/v1/assets")).json()}
    # 100.01 dollars at 1.25 a euro is 80.008 euros; 50 euros are 62.50 dollars; no franc quote.
    assert rows["ast_usd"]["value_base"] == _in_base(base_currency, "80.01", "100.01")
    assert rows["ast_eur"]["value_base"] == _in_base(base_currency, "50.00", "62.50")
    assert rows["ast_chf"]["value_base"] is None
    assert {row["base_currency"] for row in rows.values()} == {base_currency.code}


async def test_a_booking_exactly_one_percent_off_a_debt_is_a_candidate(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """101.00 owed and 102.01 or 99.99 paid out: one percent exactly, which the float band left
    out (102.01 - 101.0 is a hair above 101.0 * 0.01 in binary)."""
    db_session.add(Account(id="acc_1", name="Current", iban="NL00TEST0000000001", balance=0.0, currency="EUR"))
    db_session.add(ManualAsset(id="ast_loan", name="loan", kind="loan", current_value=101.0, currency="EUR"))
    await db_session.flush()
    from datetime import date, datetime

    from app.models.manual_asset import ManualAssetValuation

    db_session.add(ManualAssetValuation(id="val_1", asset_id="ast_loan", as_of=date(2026, 9, 1), value=101.0,
                                       created_at=datetime(2026, 9, 1)))
    for txn_id, amount in (("t_in", 102.01), ("t_out", 102.02), ("t_low", 99.99), ("t_mid", 101.5)):
        db_session.add(Transaction(id=txn_id, account_id="acc_1", booking_date=date(2026, 9, 2),
                                   amount=amount, currency="EUR", description=txn_id))
    await db_session.commit()
    found = (await client.get("/api/v1/assets/ast_loan/incoming-candidates")).json()
    assert sorted((row["transaction_id"], row["amount"]) for row in found) == [
        ("t_in", 102.01),
        ("t_low", 99.99),
        ("t_mid", 101.5),
    ]


# -- Investments ------------------------------------------------------------------------------------


@pytest.mark.parametrize(("currency", "value", "cost"), [("JPY", 1234, 1000), ("KWD", 1.234, 1.001)])
async def test_a_holding_goes_in_and_comes_out_on_its_grid(
    client: AsyncClient, base_currency: BaseCurrency, currency: str, value: float, cost: float
) -> None:
    created = await client.post(
        "/api/v1/investments",
        json={"name": "h", "kind": "etf", "current_value": value, "cost_basis": cost, "currency": currency,
              "quantity": 0.12345678},
    )
    assert created.status_code == 201, created.text
    body = created.json()
    assert (body["current_value"], body["cost_basis"], body["quantity"]) == (value, cost, 0.12345678)
    assert body["base_currency"] == base_currency.code
    snap = await client.post(
        f"/api/v1/investments/{body['id']}/snapshots", json={"snapshot_date": "2026-09-01", "value": value}
    )
    assert snap.status_code == 201, snap.text
    assert (snap.json()["value"], snap.json()["value_eur"]) == (value, value)
    listed = (await client.get("/api/v1/investments")).json()
    assert [(row["current_value"], row["cost_basis"]) for row in listed] == [(value, cost)]


async def test_a_pension_payout_is_kept_in_the_base(
    client: AsyncClient, base_currency: BaseCurrency
) -> None:
    created = await client.post(
        "/api/v1/investments",
        json={"name": "p", "kind": "pension", "current_value": 0, "currency": "EUR",
              "expected_monthly_payout": 1234.5},
    )
    assert created.status_code == 201, created.text
    assert created.json()["expected_monthly_payout"] == 1234.5


async def _holdings(db: AsyncSession) -> None:
    await _usd_quote(db)
    db.add_all(
        [
            Investment(id="inv_a", name="a", kind="etf", current_value=1000.0, cost_basis=800.0, currency="EUR"),
            Investment(id="inv_b", name="b", kind="etf", current_value=100.01, currency="USD"),
            Investment(id="inv_c", name="c", kind="stock", current_value=12.34, cost_basis=10.0, currency="USD"),
            Investment(id="inv_d", name="d", kind="pension", current_value=5000.0, currency="EUR"),
            Investment(id="inv_e", name="e", kind="stock", current_value=99.0, currency="EUR", is_active=False),
        ]
    )
    await db.commit()


async def test_the_holdings_summary_totals_each_currency_once_per_kind_and_overall(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _holdings(db_session)
    resp = await client.get("/api/v1/investments/summary")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["base_currency"] == base_currency.code
    if base_currency.code == "EUR":
        # 112.35 dollars is 89.88 euros; the etf's 100.01 dollars 80.008, so 1080.01 with its euros.
        assert (body["value"], body["priced_value"], body["cost"]) == (6089.88, 1009.87, 808.0)
        kinds = [("pension", 5000.0, 0.0, 0.0), ("etf", 1080.01, 1000.0, 800.0), ("stock", 9.87, 9.87, 8.0)]
    else:
        assert (body["value"], body["priced_value"], body["cost"]) == (7612.35, 1262.34, 1010.0)
        kinds = [("pension", 6250.0, 0.0, 0.0), ("etf", 1350.01, 1250.0, 1000.0), ("stock", 12.34, 12.34, 10.0)]
    assert [(k["kind"], k["value"], k["priced_value"], k["cost"]) for k in body["kinds"]] == kinds
    assert [k["holding_count"] for k in body["kinds"]] == [1, 2, 1]
    assert body["holding_count"] == 4
    assert body["unconvertible_currencies"] == []


async def test_the_kinds_add_up_to_the_summary_total(client: AsyncClient, db_session: AsyncSession) -> None:
    """Three cents in each of two kinds: 0.024 euros each, 0.048 together. Each kind on its own is
    0.02, so the lines are spread over the total (V8) and print 0.03 and 0.02."""
    await _usd_quote(db_session)
    db_session.add_all(
        [
            Investment(id="inv_x", name="x", kind="etf", current_value=0.03, currency="USD"),
            Investment(id="inv_y", name="y", kind="stock", current_value=0.03, currency="USD"),
        ]
    )
    await db_session.commit()
    body = (await client.get("/api/v1/investments/summary")).json()
    assert body["value"] == 0.05
    assert sorted(k["value"] for k in body["kinds"]) == [0.02, 0.03]


async def test_a_currency_without_a_quote_withholds_the_holdings_summary(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _holdings(db_session)
    db_session.add(Investment(id="inv_f", name="f", kind="fund", current_value=1.0, currency="CHF"))
    await db_session.commit()
    body = (await client.get("/api/v1/investments/summary")).json()
    assert (body["value"], body["priced_value"], body["cost"]) == (None, None, None)
    assert {k["kind"]: k["value"] for k in body["kinds"]}["fund"] is None
    assert body["holding_count"] == 5
    assert body["unconvertible_currencies"] == ["CHF"]


async def test_each_holding_names_its_value_in_the_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _holdings(db_session)
    rows = {row["id"]: row for row in (await client.get("/api/v1/investments")).json()}
    assert rows["inv_b"]["value_base"] == _in_base(base_currency, "80.01", "100.01")
    assert rows["inv_a"]["value_base"] == _in_base(base_currency, "1000.00", "1250.00")


async def test_an_upo_capital_off_its_grid_is_refused_and_one_on_it_read_exactly(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(Investment(id="inv_jpy", name="j", kind="pension", current_value=0.0, currency="JPY"))
    db_session.add(Investment(id="inv_eur", name="e", kind="pension", current_value=0.0, currency="EUR"))
    await db_session.commit()
    header = "datum,opgebouwd_kapitaal,verwachte_uitkering_per_" + "maa" + "nd\n"
    refused = await client.post(
        "/api/v1/investments/inv_jpy/upo-import",
        files={"file": ("upo.csv", header + "2026-01-01,1234.5,\n", "text/csv")},
    )
    assert refused.status_code == 422
    assert refused.json()["detail"]["code"] == "upo.amount_off_grid"
    read = await client.post(
        "/api/v1/investments/inv_eur/upo-import",
        files={"file": ("upo.csv", header + "2026-01-01,\"12.345,67\",1234.56\n", "text/csv")},
    )
    assert read.status_code == 201, read.text
    assert [row["value"] for row in read.json()] == [12345.67]
    holding = (await client.get("/api/v1/investments")).json()
    assert {row["id"]: (row["current_value"], row["expected_monthly_payout"]) for row in holding}["inv_eur"] == (
        12345.67,
        1234.56,
    )


# -- Crypto -----------------------------------------------------------------------------------------


async def test_a_wallet_sends_its_coins_as_they_are_and_its_value_in_the_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    db_session.add(CryptoWallet(id="cw_1", label="w", blockchain="BTC", address="bc1qtest",
                                balance_native=0.12345678, balance_eur=7123.45))
    await db_session.commit()
    [wallet] = (await client.get("/api/v1/crypto/wallets")).json()
    assert wallet["balance_native"] == 0.12345678
    assert (wallet["balance_base"], wallet["balance_eur"]) == (7123.45, 7123.45)
    assert wallet["base_currency"] == base_currency.code


async def test_the_coin_prices_are_handed_on_exactly() -> None:
    """CoinGecko's price is a rate, kept as its digits; the coins on a chain are a quantity."""
    import inspect

    assert inspect.signature(crypto_service._fetch_coingecko_rates).return_annotation == "dict[str, Decimal]"
    assert callable(crypto_service._get_btc_quantity)
    assert callable(crypto_service._get_eth_quantity)


# -- Categories, counterparties, rules --------------------------------------------------------------


async def test_a_category_sends_its_budget_from_its_twin_in_the_base(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(AppSetting(key="BASE_CURRENCY", value="JPY"))
    await db_session.commit()
    created = await client.post(
        "/api/v1/categories", json={"id": "cat_t", "name": "T", "monthly_budget": 1000, "target_amount": 12.5}
    )
    assert created.status_code == 201, created.text
    # Yen have no decimals: the target's twin is 13 yen, the figure the board computes with.
    assert (created.json()["monthly_budget"], created.json()["target_amount"]) == (1000, 13)
    listed = {row["id"]: row for row in (await client.get("/api/v1/categories")).json()}
    assert (listed["cat_t"]["monthly_budget"], listed["cat_t"]["base_currency"]) == (1000, "JPY")


async def test_the_counterparty_page_names_its_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    from datetime import date

    await _usd_quote(db_session)
    db_session.add(Account(id="acc_1", name="Current", iban="NL00TEST0000000001", balance=0.0, currency="EUR"))
    db_session.add(Transaction(id="t_1", account_id="acc_1", booking_date=date(2026, 9, 2), amount=-100.01,
                               currency="USD", description="x", counterparty_name="Shop"))
    await db_session.commit()
    body = (await client.get("/api/v1/counterparties/Shop")).json()
    assert body["base_currency"] == base_currency.code
    assert body["paid_total"] == _in_base(base_currency, "80.01", "100.01")


async def test_a_rule_preview_sends_each_sample_on_its_grid(client: AsyncClient, db_session: AsyncSession) -> None:
    from datetime import date

    db_session.add(Account(id="acc_1", name="Current", iban="NL00TEST0000000001", balance=0.0, currency="KWD"))
    db_session.add(Transaction(id="t_1", account_id="acc_1", booking_date=date(2026, 9, 2), amount=-1.234,
                               currency="KWD", description="fuel"))
    db_session.add(Transaction(id="t_2", account_id="acc_1", booking_date=date(2026, 9, 2), amount=-12.34,
                               currency="€", description="fuel"))
    await db_session.commit()
    body = (
        await client.post(
            "/api/v1/rules/test",
            json={"pattern": "fuel", "match_field": "description", "amount_min": -12.34, "amount_max": -1.234},
        )
    ).json()
    assert sorted(sample["amount"] for sample in body["samples"]) == [-12.34, -1.234]


async def test_a_suggestion_reads_the_amount_and_the_rule_bounds_exactly(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    from app.models.rule import Rule

    db_session.add(Category(id="cat_fuel", name="Fuel"))
    db_session.add(Rule(pattern="shell", match_field="counterparty_name", category_id="cat_fuel",
                        amount_min=-12.34, amount_max=-0.1))
    await db_session.commit()
    for amount, expected in (("-12.34", "cat_fuel"), ("-0.1", "cat_fuel"), ("-12.35", None), ("-0.09", None)):
        body = (await client.get(f"/api/v1/categories/suggest?counterparty_name=Shell&amount={amount}")).json()
        assert (body["category_id"] == "cat_fuel") is (expected is not None), amount


# -- The settings and the tester's sample -----------------------------------------------------------


async def test_the_settings_send_the_threshold_in_the_base(client: AsyncClient, base_currency: BaseCurrency) -> None:
    body = (await client.get("/api/v1/system/config")).json()
    assert body["base_currency"] == base_currency.code
    assert isinstance(body["low_balance_threshold"], int | float)


async def test_a_sampled_row_in_a_code_that_names_no_currency_still_lists(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """An import before #1886 kept what a currency cell held ("€"): its twin was written at a
    hundredth, and the tester's sample reads it there rather than refusing the whole sample."""
    from datetime import date

    db_session.add(Account(id="acc_1", name="Current", iban="NL00TEST0000000001", balance=0.0, currency="EUR"))
    db_session.add(Transaction(id="t_odd", account_id="acc_1", booking_date=date(2026, 9, 2), amount=-12.34,
                               currency="€", description="odd"))
    db_session.add(Transaction(id="t_kwd", account_id="acc_1", booking_date=date(2026, 9, 3), amount=-1.234,
                               currency="KWD", description="kwd"))
    await db_session.commit()
    resp = await client.get("/api/v1/tester/sample")
    assert resp.status_code == 200, resp.text
    assert {row["id"]: row["amount"] for row in resp.json()["rows"]} == {"t_odd": -12.34, "t_kwd": -1.234}


# -- The duplicate checks ---------------------------------------------------------------------------


def test_the_float_amount_checks_are_gone() -> None:
    """Every decision compares whole minor units (#1849); the float twins had no caller left."""
    assert not hasattr(same_booking, "same_amount")
    assert not hasattr(duplicate_pairs, "within_duplicate_band")
    assert not hasattr(same_booking, "probable_match")
    assert callable(same_booking.probable_match_similarity)


def test_a_money_figure_is_never_a_float_in_the_read_models() -> None:
    from app.schemas.investment import InvestmentRead
    from app.schemas.manual_asset import ManualAssetRead
    from app.schemas.money import MoneyNumber

    for model in (InvestmentRead, ManualAssetRead):
        assert model.model_fields["current_value"].annotation == MoneyNumber | None


# -- The write routes keep the digits a body sent -------------------------------------------------


async def test_an_asset_update_records_the_new_value_on_its_grid(client: AsyncClient) -> None:
    created = (
        await client.post("/api/v1/assets", json={"name": "a", "kind": "valuable", "current_value": 1, "currency": "KWD"})
    ).json()
    patched = await client.patch(f"/api/v1/assets/{created['id']}", json={"current_value": "1.234"})
    assert patched.status_code == 200, patched.text
    assert patched.json()["current_value"] == 1.234
    refused = await client.patch(f"/api/v1/assets/{created['id']}", json={"current_value": "1.2345000000000000001"})
    assert refused.status_code == 422


async def test_a_holding_update_keeps_its_figures_on_its_grid(client: AsyncClient) -> None:
    created = (
        await client.post("/api/v1/investments", json={"name": "h", "kind": "etf", "current_value": 1, "currency": "JPY"})
    ).json()
    patched = await client.patch(
        f"/api/v1/investments/{created['id']}", json={"current_value": 1500, "cost_basis": 1200}
    )
    assert patched.status_code == 200, patched.text
    assert (patched.json()["current_value"], patched.json()["cost_basis"]) == (1500, 1200)
    history = (await client.get(f"/api/v1/investments/{created['id']}/snapshots")).json()
    assert [row["value"] for row in history] == [1500]


async def test_a_category_update_reads_a_long_text_amount_once(client: AsyncClient) -> None:
    await client.post("/api/v1/categories", json={"id": "cat_t", "name": "T"})
    patched = await client.patch("/api/v1/categories/cat_t", json={"monthly_budget": "400.0000000000000001"})
    assert patched.status_code == 200, patched.text
    assert patched.json()["monthly_budget"] == 400


async def test_resending_a_rules_bounds_changes_nothing(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import shipped_rules

    noted: list[str] = []

    async def _note(db: AsyncSession, rule: object, how: str) -> None:
        noted.append(how)

    monkeypatch.setattr(shipped_rules, "note_reader_change", _note)
    db_session.add(Category(id="cat_fuel", name="Fuel"))
    await db_session.commit()
    body = {"pattern": "shell", "match_field": "description", "category_id": "cat_fuel",
            "amount_min": -12.34, "amount_max": -0.1}
    created = (await client.post("/api/v1/rules", json=body)).json()["rule"]
    assert (created["amount_min"], created["amount_max"]) == (-12.34, -0.1)
    resent = await client.patch(f"/api/v1/rules/{created['id']}", json={**body, "is_active": True})
    assert resent.status_code == 200, resent.text
    assert noted == []


# -- What a stored infinity or an amount past reach meets (the repair round) -----------------------

_JSON = {"Content-Type": "application/json"}
#: An amount a float cannot hold, as text and as a JSON integer of 401 digits.
_PAST_REACH = ['"1e400"', "1" + "0" * 400]


async def _rule(db: AsyncSession, **bounds: float) -> None:
    from app.models.rule import Rule

    db.add(Category(id="cat_fuel", name="Fuel"))
    db.add(Rule(pattern="shell", match_field="counterparty_name", category_id="cat_fuel", **bounds))
    await db.commit()


async def test_a_stored_infinite_rule_bound_lists_as_null(client: AsyncClient, db_session: AsyncSession) -> None:
    """#1624's rule for a read model: the write refuses a value that is no number, the read lists one
    stored before as null rather than failing the whole rule list."""
    await _rule(db_session, amount_min=math.inf, amount_max=-math.inf)
    resp = await client.get("/api/v1/rules")
    assert resp.status_code == 200, resp.text
    assert [(row["amount_min"], row["amount_max"]) for row in resp.json()] == [(None, None)]


@pytest.mark.parametrize(
    ("bounds", "proposed"),
    [
        ({"amount_max": math.inf}, True),
        ({"amount_min": -math.inf}, True),
        ({"amount_min": math.inf}, False),
        ({"amount_max": -math.inf}, False),
    ],
    ids=["max+inf", "min-inf", "min+inf", "max-inf"],
)
async def test_a_suggestion_reads_an_infinite_rule_bound_as_the_engine_does(
    client: AsyncClient, db_session: AsyncSession, bounds: dict[str, float], proposed: bool
) -> None:
    """The engine compares the float column, so an infinite bound is an infinite bound: past it on
    the open side no amount is refused, on the closed side every amount is."""
    await _rule(db_session, **bounds)
    resp = await client.get("/api/v1/categories/suggest", params={"counterparty_name": "Shell", "amount": "-12.34"})
    assert resp.status_code == 200, resp.text
    assert (resp.json()["category_id"] == "cat_fuel") is proposed


async def test_each_figure_stored_as_infinity_reads_as_withheld(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """D8: a stored infinity has no twin, so its figure is withheld (null), never a 500 on the list."""
    from datetime import date, datetime

    from app.models.investment_snapshot import InvestmentSnapshot
    from app.models.manual_asset import ManualAssetValuation

    db_session.add(Account(id="acc_1", name="Current", iban="NL00TEST0000000001", balance=0.0, currency="EUR"))
    db_session.add(ManualAsset(id="ast_1", name="a", kind="valuable", current_value=1.0, currency="EUR"))
    db_session.add(Investment(id="inv_1", name="i", kind="etf", current_value=1.0, currency="EUR"))
    db_session.add(CryptoWallet(id="cw_1", label="w", blockchain="BTC", address="bc1qtest", balance_native=1.0,
                                balance_eur=math.inf))
    db_session.add(Transaction(id="t_inf", account_id="acc_1", booking_date=date(2026, 9, 2), amount=math.inf,
                               currency="EUR", description="fuel"))
    await db_session.flush()
    db_session.add(ManualAssetValuation(id="val_1", asset_id="ast_1", as_of=date(2026, 9, 1), value=math.inf,
                                        created_at=datetime(2026, 9, 1)))
    db_session.add(InvestmentSnapshot(id="snap_1", investment_id="inv_1", snapshot_date=date(2026, 9, 1),
                                      value_eur=math.inf, source="manual"))
    await db_session.commit()

    valuations = await client.get("/api/v1/assets/ast_1/valuations")
    snapshots = await client.get("/api/v1/investments/inv_1/snapshots")
    wallets = await client.get("/api/v1/crypto/wallets")
    preview = await client.post("/api/v1/rules/test", json={"pattern": "fuel", "match_field": "description"})
    sample = await client.get("/api/v1/tester/sample")
    for resp in (valuations, snapshots, wallets, preview, sample):
        assert resp.status_code == 200, resp.text
    assert [row["value"] for row in valuations.json()] == [None]
    assert [row["value"] for row in snapshots.json()] == [None]
    assert [row["balance_base"] for row in wallets.json()] == [None]
    assert [row["amount"] for row in preview.json()["samples"]] == [None]
    assert [row["amount"] for row in sample.json()["rows"]] == [None]


@pytest.mark.parametrize("literal", _PAST_REACH, ids=["text", "integer"])
async def test_a_rule_bound_past_reach_is_refused(
    client: AsyncClient, db_session: AsyncSession, literal: str
) -> None:
    await _rule(db_session)
    rule_id = (await client.get("/api/v1/rules")).json()[0]["id"]
    created = await client.post(
        "/api/v1/rules", content=f'{{"pattern": "x", "amount_min": {literal}}}', headers=_JSON
    )
    patched = await client.patch(f"/api/v1/rules/{rule_id}", content=f'{{"amount_max": {literal}}}', headers=_JSON)
    tested = await client.post(
        "/api/v1/rules/test", content=f'{{"pattern": "x", "amount_min": {literal}}}', headers=_JSON
    )
    assert [created.status_code, patched.status_code, tested.status_code] == [422, 422, 422]


@pytest.mark.parametrize("literal", _PAST_REACH, ids=["text", "integer"])
async def test_a_pension_payout_past_reach_is_refused(client: AsyncClient, literal: str) -> None:
    created = await client.post(
        "/api/v1/investments",
        content=f'{{"name": "p", "kind": "pension", "expected_monthly_payout": {literal}}}',
        headers=_JSON,
    )
    holding = (await client.post("/api/v1/investments", json={"name": "q", "kind": "pension"})).json()
    patched = await client.patch(
        f"/api/v1/investments/{holding['id']}", content=f'{{"expected_monthly_payout": {literal}}}', headers=_JSON
    )
    assert [created.status_code, patched.status_code] == [422, 422]


@pytest.mark.parametrize("amount", ["1e400", "1" + "0" * 400], ids=["text", "integer"])
async def test_a_suggestion_for_an_amount_past_reach_is_refused(client: AsyncClient, amount: str) -> None:
    resp = await client.get("/api/v1/categories/suggest", params={"counterparty_name": "Shell", "amount": amount})
    assert resp.status_code == 422, resp.text


@pytest.mark.parametrize("column", ["current_value", "cost_basis"])
async def test_a_holding_whose_figure_cannot_be_read_withholds_the_summary_and_says_so(
    client: AsyncClient, db_session: AsyncSession, column: str
) -> None:
    """A stored infinity is no figure, nor a currency without a rate: every figure is withheld with
    the list of such currencies empty, and the schema says what that pair means."""
    from app.schemas.investment import InvestmentSummary

    db_session.add(Investment(id="inv_a", name="a", kind="etf", current_value=10.0, cost_basis=5.0, currency="EUR"))
    unread = {"current_value": 10.0, "cost_basis": 5.0, column: math.inf}
    db_session.add(Investment(id="inv_b", name="b", kind="stock", currency="EUR", **unread))
    await db_session.commit()
    body = (await client.get("/api/v1/investments/summary")).json()
    assert (body["value"], body["priced_value"], body["cost"]) == (None, None, None)
    assert {(k["value"], k["priced_value"], k["cost"]) for k in body["kinds"]} == {(None, None, None)}
    assert body["unconvertible_currencies"] == []
    described = InvestmentSummary.model_fields["unconvertible_currencies"].description or ""
    assert "cannot be read" in described


async def test_a_column_of_mixed_signs_still_adds_its_kinds_up_to_its_total(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    """A cost of -3 stored before the bound beside a cost of 5: the kinds of two signs are spread
    over the column's total too (V8, `spread_signed`, #2107)."""
    await _usd_quote(db_session)
    db_session.add(Investment(id="inv_a", name="a", kind="etf", current_value=10.0, cost_basis=5.0, currency="EUR"))
    db_session.add(Investment(id="inv_b", name="b", kind="stock", current_value=10.0, cost_basis=-3.0,
                              currency="USD"))
    await db_session.commit()
    body = (await client.get("/api/v1/investments/summary")).json()
    costs = {k["kind"]: k["cost"] for k in body["kinds"]}
    # 3 dollars are 2.40 euros; 5 euros are 6.25 dollars.
    assert costs == ({"etf": 5.0, "stock": -2.4} if base_currency.code == "EUR" else {"etf": 6.25, "stock": -3.0})
    for column in ("value", "priced_value", "cost"):
        assert round(sum(k[column] for k in body["kinds"]), 2) == body[column], column


async def test_a_debt_stored_negative_is_offered_its_incoming_booking(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """A loan stored as -101.00 before the bound: its size is 101.00, as the float route compared it."""
    from datetime import date, datetime

    from app.models.manual_asset import ManualAssetValuation

    db_session.add(Account(id="acc_1", name="Current", iban="NL00TEST0000000001", balance=0.0, currency="EUR"))
    db_session.add(ManualAsset(id="ast_loan", name="loan", kind="loan", current_value=-101.0, currency="EUR"))
    await db_session.flush()
    db_session.add(ManualAssetValuation(id="val_1", asset_id="ast_loan", as_of=date(2026, 9, 1), value=-101.0,
                                        created_at=datetime(2026, 9, 1)))
    db_session.add(Transaction(id="t_in", account_id="acc_1", booking_date=date(2026, 9, 2), amount=101.0,
                               currency="EUR", description="payout"))
    await db_session.commit()
    found = (await client.get("/api/v1/assets/ast_loan/incoming-candidates")).json()
    assert [(row["transaction_id"], row["amount"]) for row in found] == [("t_in", 101.0)]


@pytest.mark.parametrize(
    ("holding", "row", "code"),
    [
        ("inv_jpy", "2026-01-01,1234.5,\n", "upo.amount_off_grid"),
        ("inv_eur", "2026-01-01,1234.56,12.3456\n", "upo.payout_off_grid"),
    ],
    ids=["capital", "payout"],
)
async def test_an_upo_figure_off_its_grid_is_refused_with_its_own_reason(
    client: AsyncClient, db_session: AsyncSession, holding: str, row: str, code: str
) -> None:
    """Off the grid is a figure with too many decimals, not a cell that is no amount: its own code."""
    db_session.add(Investment(id="inv_jpy", name="j", kind="pension", current_value=0.0, currency="JPY"))
    db_session.add(Investment(id="inv_eur", name="e", kind="pension", current_value=0.0, currency="EUR"))
    await db_session.commit()
    header = "datum,opgebouwd_kapitaal,verwachte_uitkering_per_" + "maa" + "nd\n"
    refused = await client.post(
        f"/api/v1/investments/{holding}/upo-import", files={"file": ("upo.csv", header + row, "text/csv")}
    )
    assert refused.status_code == 422, refused.text
    assert refused.json()["detail"]["code"] == code
    assert "more decimals than" in refused.json()["detail"]["message"]


async def test_a_rule_preview_reads_an_amount_only_for_the_samples_it_keeps(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Thirty matches and a limit of three: three amounts read, the rest of the ledger left as rows."""
    from datetime import date

    from app.services import exact_figures

    db_session.add(Account(id="acc_1", name="Current", iban="NL00TEST0000000001", balance=0.0, currency="EUR"))
    for n in range(30):
        db_session.add(Transaction(id=f"t_{n}", account_id="acc_1", booking_date=date(2026, 9, 2), amount=-1.0 - n,
                                   currency="EUR", description="fuel"))
    await db_session.commit()
    stored = exact_figures.stored
    reads: list[object] = []

    def _counted(minor: int | None, value: object, currency: str) -> object:
        reads.append(value)
        return stored(minor, value, currency)

    monkeypatch.setattr(exact_figures, "stored", _counted)
    resp = await client.post("/api/v1/rules/test", json={"pattern": "fuel", "match_field": "description", "limit": 3})
    assert resp.status_code == 200, resp.text
    assert resp.json()["match_count"] == 30
    assert len(reads) == 3


@pytest.mark.parametrize("line", ["paid € 12,34 today", "paid 12,34 € today", "paid €12.34 today", "paid $12.34"])
def test_the_debug_journal_keeps_no_amount_in_any_currency_sign(line: str) -> None:
    """The central redactor reads every sign before and after the figure; the journal's own euro
    pattern, which read one of them, is gone."""
    from app.api.v1.endpoints import system

    assert not hasattr(system, "_EUR_AMOUNT_RE")
    redacted = system._sanitize_log_message(line)
    assert "12" not in redacted and "[AMOUNT_REDACTED]" in redacted, redacted


def test_one_rule_reads_the_code_a_rows_twin_was_written_at() -> None:
    """The rule preview and the tester's sample read a stored code by the grid check's own rule."""
    from app.api.v1.endpoints import rules, tester
    from app.schemas import currency

    assert not hasattr(duplicate_pairs, "twin_code")
    assert rules.twin_code is currency.twin_code is tester.twin_code
    assert [currency.twin_code(code) for code in ("eur", "€", "202", "KWD")] == ["EUR", "XXX", "XXX", "KWD"]
