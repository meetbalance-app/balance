"""`MoneyNumber` on two answers: the assets summary and the budget board's totals (#1850, ADR-0045).

Both endpoints already held each total as `Money` (#1849) and turned it into a float at the wire
(`exact_figures.wire`, `exact_figures.total_as_float`). Their schemas now take the `Money`
(`schemas/money.py`'s `MoneyNumber`), and its one serializer sends a JSON number whose value is the
exact amount, or refuses an amount a double cannot carry rather than send a neighbour. The two
answers that did not say which currency their totals are in now name it (`base_currency`).

PARITY: each total is the float the endpoint sent before, to the cent, with EUR and with USD as the
base and a yen figure among the lines; its JSON number reads back as exactly the base's decimals;
and on a yen base, as a whole number.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from pydantic import BaseModel
from pydantic_core import PydanticSerializationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.models.account import Account
from app.models.app_setting import AppSetting
from app.models.category import Category
from app.models.exchange_rate import ExchangeRate
from app.models.manual_asset import ManualAsset
from app.models.transaction import Transaction
from app.schemas.budget_envelope import BudgetEnvelopeBoard, EnvelopeClosePreview
from app.schemas.manual_asset import ManualAssetSummary
from tests.conftest import USD_QUOTE, USD_RATE, BaseCurrency

#: Yen per euro: a thousand yen is 6.25 euros, and 7.8125 dollars at the dollar's 1.25.
_JPY_QUOTE = Decimal("160")

#: Every total this issue puts `Money` on, by the schema that carries it.
_TOTALS: tuple[tuple[type[BaseModel], str], ...] = (
    (ManualAssetSummary, "total_assets"),
    (ManualAssetSummary, "total_liabilities"),
    (ManualAssetSummary, "net"),
    (BudgetEnvelopeBoard, "total_budgeted"),
    (BudgetEnvelopeBoard, "total_spent"),
    (BudgetEnvelopeBoard, "total_available"),
    (BudgetEnvelopeBoard, "total_overspent"),
    (BudgetEnvelopeBoard, "total_to_target"),
    (EnvelopeClosePreview, "total_rollover_out"),
    (EnvelopeClosePreview, "total_pre_close_balance"),
)
_IDS = [f"{model.__name__}.{field}" for model, field in _TOTALS]


def _exact(text: str) -> Any:
    """A JSON answer with each number read as the decimal it was written as, never a float."""
    return json.loads(text, parse_float=Decimal)


def _on_grid(value: Decimal, places: int) -> bool:
    """Whether a number has no digit past a currency's decimals: 12.3 is on the grid of two and
    1602.0 on the grid of none; 12.345 is on neither."""
    return value == value.quantize(Decimal(1).scaleb(-places))


def _quotes(db: AsyncSession) -> None:
    db.add(ExchangeRate(currency="USD", rate=USD_RATE, quote=str(USD_QUOTE), source="ecb"))
    db.add(ExchangeRate(currency="JPY", rate=1.0 / float(_JPY_QUOTE), quote=str(_JPY_QUOTE),
                        source="ecb"))


# -- The schemas take Money and send its exact value ----------------------------------------------


@pytest.mark.parametrize(("model", "field"), _TOTALS, ids=_IDS)
@pytest.mark.parametrize(
    ("amount", "currency", "number"),
    [("12.30", "USD", 12.3), ("-0.07", "EUR", -0.07), ("1234", "JPY", 1234.0), ("1.235", "KWD", 1.235)],
)
def test_a_total_holds_money_and_sends_its_exact_value(
    model: type[BaseModel], field: str, amount: str, currency: str, number: float
) -> None:
    figure = Money(Decimal(amount), currency)
    sent = model.model_construct(**{field: figure}).model_dump_json(include={field})
    assert _exact(sent)[field] == figure.amount
    assert json.loads(sent)[field] == number


@pytest.mark.parametrize(("model", "field"), _TOTALS, ids=_IDS)
def test_a_total_a_double_cannot_carry_is_refused_not_sent_as_a_neighbour(
    model: type[BaseModel], field: str
) -> None:
    # 240000000000000.01 has no double: the nearest is 240000000000000.0, a cent off.
    figure = Money(Decimal("240000000000000.01"), "EUR")
    with pytest.raises(PydanticSerializationError, match="more digits than a JSON number"):
        model.model_construct(**{field: figure}).model_dump_json(include={field})


# -- The assets summary ---------------------------------------------------------------------------

#: (id, kind, value, currency): a house in euros, savings and a loan in dollars, a watch in yen.
_ASSETS = (
    ("ast_mn_house", "property", 250000.00, "EUR"),
    ("ast_mn_savings", "other_asset", 100.01, "USD"),
    ("ast_mn_watch", "valuable", 123457.0, "JPY"),
    ("ast_mn_loan", "loan", 0.18, "USD"),
)

#: Per base: each currency's total converted once and rounded a half away from zero.
#: EUR: 100.01 USD is 80.008 → 80.01, 123457 JPY is 771.60625 → 771.61, 0.18 USD is 0.144 → 0.14.
#: USD: 250000 EUR is 312500.00, 123457 JPY is 964.5078125 → 964.51.
_ASSETS_EXPECTED = {
    "EUR": (Decimal("250851.62"), Decimal("0.14"), Decimal("250851.48")),
    "USD": (Decimal("313564.52"), Decimal("0.18"), Decimal("313564.34")),
}


async def _seed_assets(db: AsyncSession, items: tuple[tuple[str, str, float, str], ...]) -> None:
    _quotes(db)
    db.add_all(
        ManualAsset(id=id_, name=id_, kind=kind, current_value=value, currency=currency,
                    is_active=True)
        for id_, kind, value, currency in items
    )
    await db.commit()


@pytest.mark.asyncio
async def test_the_assets_summary_sends_the_exact_totals_it_sent_as_floats(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed_assets(db_session, _ASSETS)
    resp = await client.get("/api/v1/assets/summary")
    assert resp.status_code == 200, resp.text
    exact = _exact(resp.text)
    expected = _ASSETS_EXPECTED[base_currency.code]
    assert (exact["total_assets"], exact["total_liabilities"], exact["net"]) == expected
    assert all(_on_grid(value, 2) for value in expected)
    # The floats the endpoint sent before (`exact_figures.wire`), to the cent.
    body = resp.json()
    assert (body["total_assets"], body["total_liabilities"], body["net"]) == tuple(
        float(value) for value in expected
    )


@pytest.mark.asyncio
async def test_the_assets_summary_names_its_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed_assets(db_session, _ASSETS)
    body = (await client.get("/api/v1/assets/summary")).json()
    assert body["base_currency"] == base_currency.code
    # Withheld, it still names the base its totals would be in.
    db_session.add(ManualAsset(id="ast_mn_chf", name="chf", kind="other_asset", current_value=1.0,
                               currency="CHF", is_active=True))
    await db_session.commit()
    body = (await client.get("/api/v1/assets/summary")).json()
    assert (body["total_assets"], body["net"], body["base_currency"]) == (None, None, base_currency.code)


@pytest.mark.asyncio
async def test_on_a_yen_base_the_totals_are_whole_yen(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    db_session.add(AppSetting(key="BASE_CURRENCY", value="JPY"))
    await db_session.commit()
    # 10.01 euros are 1601.6 yen → 1602, and 1000 yen are themselves.
    await _seed_assets(db_session, (("ast_mn_eur", "cash", 10.01, "EUR"),
                                    ("ast_mn_yen", "cash", 1000.0, "JPY")))
    resp = await client.get("/api/v1/assets/summary")
    exact = _exact(resp.text)
    assert exact["total_assets"] == Decimal(2602)
    assert _on_grid(exact["total_assets"], 0)
    assert exact["base_currency"] == "JPY"


@pytest.mark.asyncio
async def test_the_assets_summary_refuses_a_total_a_double_cannot_carry(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Old: `exact_figures.wire` sent 240000000000000.0, a cent beside the figure."""
    from app.services import fx

    await _seed_assets(db_session, (("ast_mn_big", "property", 1.0, "EUR"),))
    monkeypatch.setattr(fx, "sum_to_base", lambda *_a, **_k: Money(Decimal("240000000000000.01"), "EUR"))
    with pytest.raises(PydanticSerializationError, match="more digits than a JSON number"):
        await client.get("/api/v1/assets/summary")


# -- The budget board and the close preview -------------------------------------------------------

_MONTH = "2026-08"
_FIRST = date(2026, 8, 1)

#: Spending on three budgeted categories in three currencies, with cents a float sum carries badly.
_BOOKINGS = (
    ("cat_mn_food", -12.34, "EUR"),
    ("cat_mn_food", -0.1, "EUR"),
    ("cat_mn_food", -0.2, "EUR"),
    ("cat_mn_food", -45.67, "USD"),
    ("cat_mn_home", -999.99, "EUR"),
    ("cat_mn_home", -1235.0, "JPY"),
    ("cat_mn_fun", -333.33, "EUR"),
    ("cat_mn_fun", 0.03, "USD"),
)


async def _seed_board(db: AsyncSession) -> None:
    _quotes(db)
    db.add_all(
        [
            Category(id="cat_mn_food", name="Food", color="#71717a", monthly_budget=300.1),
            Category(id="cat_mn_home", name="Home", color="#71717a", monthly_budget=1200.2),
            Category(id="cat_mn_fun", name="Fun", color="#71717a", monthly_budget=0.3,
                     target_type="monthly", target_amount=500.07),
            Account(
                id="acc_mn", iban="NL00MNAC0000000001", name="Money number", balance=4321.09,
                currency="EUR", is_active=True, is_manual=False, is_own_account=True,
            ),
        ]
    )
    await db.flush()
    db.add_all(
        Transaction(
            id=f"mn_{n}", account_id="acc_mn", booking_date=_FIRST + timedelta(days=n % 27),
            amount=amount, currency=currency, category_id=category, is_internal_transfer=False,
        )
        for n, (category, amount, currency) in enumerate(_BOOKINGS)
    )
    await db.commit()


def _holds_its_lines(total: Decimal, lines: list[Decimal]) -> None:
    """The total is the exact sum of its lines, each read once onto the base's grid as the board
    reads it (`exact_figures.read`: a line the walk still sends as a float sum, 250.92000000000002,
    is 250.92), the float sum the endpoint sent before to the cent, and on the base's grid."""
    assert total == sum((line.quantize(Decimal("0.01"), ROUND_HALF_UP) for line in lines), Decimal(0))
    assert float(total) == round(sum(float(line) for line in lines), 2)
    assert _on_grid(total, 2)


@pytest.mark.asyncio
async def test_the_board_sends_the_exact_totals_it_sent_as_floats(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed_board(db_session)
    resp = await client.get("/api/v1/budgets/envelopes", params={"month_key": _MONTH})
    assert resp.status_code == 200, resp.text
    board = _exact(resp.text)
    assert board["base_currency"] == base_currency.code
    items = board["items"]
    for total, field in (
        ("total_budgeted", "budgeted_amount"),
        ("total_spent", "spent_amount"),
        ("total_available", "available_amount"),
        ("total_to_target", "target_needed"),
    ):
        _holds_its_lines(board[total], [item[field] for item in items])
    overspent = [-item["available_amount"] for item in items if item["available_amount"] < 0]
    assert overspent, "an envelope is in the red"
    _holds_its_lines(board["total_overspent"], overspent)


@pytest.mark.asyncio
async def test_the_close_preview_sends_exact_totals_and_names_its_base(
    client: AsyncClient, db_session: AsyncSession, base_currency: BaseCurrency
) -> None:
    await _seed_board(db_session)
    for category, amount in (("cat_mn_food", 10.01), ("cat_mn_home", 0.07), ("cat_mn_fun", 5.55)):
        allocated = await client.post(
            "/api/v1/budgets/envelopes/allocate",
            json={"month_key": _MONTH, "category_id": category, "amount": amount},
        )
        assert allocated.status_code == 200, allocated.text
    resp = await client.get("/api/v1/budgets/envelopes/close-preview", params={"month_key": _MONTH})
    assert resp.status_code == 200, resp.text
    preview = _exact(resp.text)
    assert preview["items"]
    for total, field in (
        ("total_rollover_out", "rollover_out"),
        ("total_pre_close_balance", "pre_close_balance"),
    ):
        _holds_its_lines(preview[total], [item[field] for item in preview["items"]])
    assert preview["base_currency"] == base_currency.code
