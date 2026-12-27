"""The two ways `Money` goes on the wire (#1846; the owner's choice 2 on plan #1811).

The app gets a JSON NUMBER whose value is the exact amount (`MoneyNumber`), so the screens, the
phone shortcuts and the data export keep reading numbers. Export and the accounting links get a
JSON STRING with exactly the currency's decimals (`MoneyText`), so no float sits anywhere on the
way. Nothing uses either yet; #1850 puts them on the schemas.
"""

from __future__ import annotations

import json
from decimal import Decimal

import pytest
from pydantic import BaseModel, ValidationError
from pydantic_core import PydanticSerializationError

from app.core.money import Money
from app.schemas.money import MoneyNumber, MoneyText


class Figure(BaseModel):
    app: MoneyNumber
    export: MoneyText


def _both(amount: str, currency: str) -> Figure:
    money = Money(Decimal(amount), currency)
    return Figure(app=money, export=money)


@pytest.mark.parametrize(
    ("amount", "currency", "text"),
    [
        ("12.34", "EUR", "12.34"),
        ("12.3", "EUR", "12.30"),
        ("-0.5", "USD", "-0.50"),
        ("0", "EUR", "0.00"),
        ("-0", "EUR", "0.00"),
        ("1234", "JPY", "1234"),
        ("-7", "JPY", "-7"),
        ("1.2", "KWD", "1.200"),
        ("0.001", "KWD", "0.001"),
        ("123456789012345678901234567.89", "EUR", "123456789012345678901234567.89"),
    ],
)
def test_export_gets_a_string_with_exactly_the_currencys_decimals(
    amount: str, currency: str, text: str
) -> None:
    figure = _both(amount, currency)

    assert json.loads(figure.model_dump_json(include={"export"}))["export"] == text
    assert figure.model_dump(include={"export"})["export"] == text


@pytest.mark.parametrize(
    ("amount", "currency"),
    [
        ("12.34", "EUR"),
        ("0.10", "EUR"),
        ("-0.01", "USD"),
        ("0.29", "EUR"),
        ("1.15", "USD"),
        ("9999999999999.99", "EUR"),
        ("1234", "JPY"),
        ("-1.234", "KWD"),
        ("0", "EUR"),
    ],
)
def test_the_app_gets_a_number_whose_value_is_the_exact_amount(amount: str, currency: str) -> None:
    text = _both(amount, currency).model_dump_json()

    assert isinstance(json.loads(text)["app"], int | float)
    # Read back as a decimal, the number on the wire IS the amount, not a double near it.
    assert json.loads(text, parse_float=Decimal, parse_int=Decimal)["app"] == Decimal(amount)
    assert _both(amount, currency).model_dump()["app"] == float(Decimal(amount))


def test_an_amount_a_double_cannot_carry_exactly_is_refused_not_sent() -> None:
    # Sixteen significant digits: the nearest double is 90071992547409.94, another amount.
    figure = _both("90071992547409.93", "EUR")

    with pytest.raises(PydanticSerializationError, match="JSON number"):
        figure.model_dump_json()
    with pytest.raises(PydanticSerializationError, match="JSON number"):
        _both("9007199254740993", "JPY").model_dump_json()
    assert json.loads(figure.model_dump_json(exclude={"app"}))["export"] == "90071992547409.93"


@pytest.mark.parametrize("value", [12.34, "12.34", Decimal("12.34"), None])
def test_only_money_goes_into_a_money_field(value: object) -> None:
    with pytest.raises(ValidationError):
        Figure(app=value, export=Money(Decimal("1"), "EUR"))
    with pytest.raises(ValidationError):
        Figure(app=Money(Decimal("1"), "EUR"), export=value)


def test_the_schema_says_number_for_the_app_and_string_for_export() -> None:
    for mode in ("validation", "serialization"):
        properties = Figure.model_json_schema(mode=mode)["properties"]

        assert properties["app"]["type"] == "number"
        assert properties["export"]["type"] == "string"
