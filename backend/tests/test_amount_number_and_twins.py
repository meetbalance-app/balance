"""The schema side of the exact-money slices (#1850; wave 0 of the night plan, decisions D1 to D6).

  * `AmountNumber`, for an amount the app SENDS (a request body, a query parameter, a two-way
    `*Base` model): a JSON number read into a `Decimal`, never a float, with the JSON schema of the
    float field it replaces, its bounds included, so the OpenAPI and `types.ts` do not move.
  * `RateNumber`, a rate carried as the exact decimal it is, and the names for numbers that are
    not money (`Ratio`, `Score`, `Quantity`, `TraceValue`, `Mixed`): floats on the wire, as before.
  * `MoneyTwins`, for a read model built from an ORM row: each money field read from its
    whole-minor-unit twin, in its currency, as `Money` for `MoneyNumber`; the float read once where
    a row has no twin yet.
"""

from __future__ import annotations

import inspect
import json
import math
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, Literal

import pytest
from fastapi import FastAPI, Query
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    TypeAdapter,
    ValidationError,
    create_model,
)
from pydantic_core import PydanticSerializationError

from app.core.money import Money, decimal_from_json
from app.models.manual_asset import ManualAsset
from app.schemas.money import (
    AmountNumber,
    Mixed,
    MoneyNumber,
    MoneyTwins,
    Quantity,
    RateNumber,
    Ratio,
    Score,
    TraceValue,
    base_context,
)
from app.services import exact_figures


def _money(text: str, currency: str) -> Money:
    return Money(Decimal(text), currency)


# -- AmountNumber ----------------------------------------------------------------------------------


class Payment(BaseModel):
    amount: AmountNumber
    floor: AmountNumber | None = Field(default=None, ge=0)


@pytest.mark.parametrize(
    "value",
    [
        0.1, 12.34, 0.1 + 0.2, 1 / 3, 1e-7, 1e17, 5e-18, 123456789.123, -0.01,
        7, 2**53 + 1, 0, Decimal("1.10"), Decimal("-0.005"),
        "12.340", " 12.34 ", "-.5", "1.5E+05",
    ],
)
def test_an_amount_is_read_as_decimal_from_json_reads_it(value: object) -> None:
    amount = Payment(amount=value).amount

    assert type(amount) is Decimal
    assert amount == decimal_from_json(value)
    # 12.34 is twelve euros and 34 cents, never the double nearest to it.
    assert str(amount) == str(decimal_from_json(value))


def test_an_amount_from_json_is_the_digits_written() -> None:
    assert Payment.model_validate_json('{"amount": 12.34}').amount == Decimal("12.34")
    assert Payment.model_validate_json('{"amount": 0.1}').amount == Decimal("0.1")
    assert Payment.model_validate_json('{"amount": "0.10"}').amount == Decimal("0.10")
    assert Payment.model_validate_json('{"amount": 120}').amount == Decimal(120)


@pytest.mark.parametrize("value", [True, False, None, math.nan, math.inf, -math.inf, "NaN", "12,34", "€12", "", [1]])
def test_what_is_no_finite_amount_is_refused(value: object) -> None:
    with pytest.raises(ValidationError):
        Payment(amount=value)


def test_a_bound_holds_on_the_exact_amount_required_or_optional() -> None:
    bounded = create_model(
        "Bounded",
        low=(AmountNumber, Field(ge=0)),
        high=(AmountNumber | None, Field(default=None, gt=0, le=1_000_000)),
    )

    assert bounded(low=0, high="0.01").high == Decimal("0.01")
    for low, high in ((-0.01, None), (0, 0), (0, 0.0), (0, "1000000.01"), (0, -5)):
        with pytest.raises(ValidationError):
            bounded(low=low, high=high)


@pytest.mark.parametrize(
    ("amount", "wire"),
    [("12.34", 12.34), ("12.30", 12.3), ("-0.01", -0.01), ("0", 0.0), ("1234", 1234.0), ("9999999999999.99", 9999999999999.99)],
)
def test_an_amount_goes_out_as_the_number_it_is(amount: str, wire: float) -> None:
    payment = Payment(amount=Decimal(amount))

    assert payment.model_dump()["amount"] == wire
    text = payment.model_dump_json()
    assert json.loads(text)["amount"] == wire
    assert json.loads(text, parse_float=Decimal, parse_int=Decimal)["amount"] == Decimal(amount)


def test_an_amount_a_json_number_cannot_carry_is_refused_not_sent() -> None:
    payment = Payment(amount="90071992547409.93")

    assert payment.amount == Decimal("90071992547409.93")
    with pytest.raises(PydanticSerializationError, match="JSON number"):
        payment.model_dump_json()


def test_a_default_written_as_the_float_it_was_is_held_as_a_decimal() -> None:
    # `validate_default=True` keeps the default the OpenAPI shows (0.0) and holds it as a Decimal.
    model = create_model("Defaulted", amount=(AmountNumber, Field(default=0.0, validate_default=True)))

    assert type(model().amount) is Decimal
    assert model().amount == 0


# The float fields an `AmountNumber` replaces, each kind the schemas hold: required, finite, bounded,
# optional and bounded, a float default, and a list.
_KINDS: dict[str, tuple[Any, Any]] = {
    "plain": (float, ...),
    "finite": (FiniteFloat, Field(..., description="An amount.")),
    "bounded": (FiniteFloat, Field(..., ge=0, le=1_000_000)),
    "optional": (float | None, Field(default=None, description="Withheld when unknown.")),
    "optional_bounded": (FiniteFloat | None, Field(default=None, ge=0)),
    "optional_finite": (float | None, Field(default=None, allow_inf_nan=False)),
    "positive": (FiniteFloat, Field(..., gt=0)),
    "defaulted": (FiniteFloat, Field(default=0.0, ge=0, description="Zero when omitted.")),
    "listed": (list[float], Field(default_factory=list)),
}
_AS_AMOUNTS: dict[str, tuple[Any, Any]] = {
    "plain": (AmountNumber, ...),
    "finite": (AmountNumber, Field(..., description="An amount.")),
    "bounded": (AmountNumber, Field(..., ge=0, le=1_000_000)),
    "optional": (AmountNumber | None, Field(default=None, description="Withheld when unknown.")),
    "optional_bounded": (AmountNumber | None, Field(default=None, ge=0)),
    "optional_finite": (AmountNumber | None, Field(default=None, allow_inf_nan=False)),
    "positive": (AmountNumber, Field(..., gt=0)),
    "defaulted": (AmountNumber, Field(default=0.0, ge=0, validate_default=True, description="Zero when omitted.")),
    "listed": (list[AmountNumber], Field(default_factory=list)),
}


@pytest.mark.parametrize("mode", ["validation", "serialization"])
def test_the_json_schema_is_the_float_fields_own(mode: Literal["validation", "serialization"]) -> None:
    floats = create_model("Payload", **_KINDS)  # type: ignore[call-overload]  # field specs built above
    amounts = create_model("Payload", **_AS_AMOUNTS)  # type: ignore[call-overload]  # field specs built above

    written = amounts.model_json_schema(mode=mode)
    _as_the_float_writes_it(written["properties"]["optional_bounded"]["anyOf"][0], {"ge": 0})
    assert written == floats.model_json_schema(mode=mode)
    assert json.dumps(written, sort_keys=True) == json.dumps(floats.model_json_schema(mode=mode), sort_keys=True)


def _as_the_float_writes_it(node: dict[str, Any], bounds: dict[str, int]) -> None:
    """THE ONE DIFFERENCE (#1850): a bound on an OPTIONAL amount lands on the function node of the
    reach check, which pydantic writes under its own name ("ge", not "minimum"). Pinned, then
    written as the float's."""
    assert node == {**bounds, "type": "number"}
    names = {"ge": "minimum", "le": "maximum", "gt": "exclusiveMinimum", "lt": "exclusiveMaximum"}
    node.clear()
    node.update({names[key]: value for key, value in bounds.items()} | {"type": "number"})


def _api(kind: Any, bounded: Any) -> dict[str, Any]:
    """The OpenAPI of one route taking `kind` in its body and `bounded` as a query parameter."""
    app = FastAPI()
    payload = create_model("Payload", amount=(kind, Field(..., ge=0)), note=(str | None, None))

    async def pay(**given: Any) -> Any:
        return given["body"]

    # The parameters' types are built per call, so the signature is written out rather than
    # annotated (this module's annotations are text, which FastAPI would look up by name).
    keyword = inspect.Parameter.KEYWORD_ONLY
    pay.__signature__ = inspect.Signature([  # type: ignore[attr-defined]  # FastAPI reads the signature
        inspect.Parameter("body", keyword, annotation=payload),
        inspect.Parameter("cap", keyword, annotation=bounded, default=Query(default=None, ge=0, le=1_000_000)),
    ])
    app.post("/pay", response_model=payload)(pay)
    return app.openapi()


def test_the_openapi_of_a_body_and_a_query_parameter_does_not_move() -> None:
    written = _api(AmountNumber, AmountNumber | None)
    cap = written["paths"]["/pay"]["post"]["parameters"][0]["schema"]["anyOf"][0]
    _as_the_float_writes_it(cap, {"ge": 0, "le": 1_000_000})
    assert written == _api(FiniteFloat, FiniteFloat | None)
    assert json.dumps(written, sort_keys=True) == json.dumps(_api(FiniteFloat, FiniteFloat | None), sort_keys=True)


# -- RateNumber and the names for numbers that are not money ----------------------------------------


def test_a_rate_is_carried_as_the_exact_decimal_it_is() -> None:
    model = create_model("Exposure", rate=(RateNumber, ...))

    quote = model(rate=Decimal("1.0850"))
    assert quote.rate == Decimal("1.0850")
    assert json.loads(quote.model_dump_json(), parse_float=Decimal)["rate"] == Decimal("1.085")
    assert type(model(rate=1 / 1.085).rate) is Decimal
    assert model(rate=1 / 1.085).model_dump()["rate"] == 1 / 1.085
    assert model.model_json_schema()["properties"]["rate"] == {"title": "Rate", "type": "number"}


@pytest.mark.parametrize("alias", [Ratio, Score, Quantity, TraceValue, Mixed])
def test_a_number_that_is_not_money_is_the_float_it_was(alias: Any) -> None:
    named = create_model("Figure", value=(alias, ...), maybe=(alias | None, None))
    plain = create_model("Figure", value=(float, ...), maybe=(float | None, None))

    assert alias is float
    assert named.model_json_schema() == plain.model_json_schema()
    assert named(value=0.25).model_dump_json() == plain(value=0.25).model_dump_json()


# -- MoneyTwins --------------------------------------------------------------------------------------


class AssetRead(MoneyTwins):
    """A read model as a slice writes one: a twin in the row's currency and one in the base."""

    money_twins = {
        "current_value": ("current_value_minor", "currency"),
        "threshold": ("threshold_minor", None),
    }
    model_config = ConfigDict(from_attributes=True)

    name: str
    currency: str
    current_value: MoneyNumber
    threshold: MoneyNumber | None = None


def _row(**fields: Any) -> SimpleNamespace:
    """A row with the money field in its own currency; the base twin only where a test names it."""
    base = {"name": "Home", "currency": "EUR", "current_value": 0.0, "current_value_minor": None}
    return SimpleNamespace(**{**base, **fields})


def test_a_twin_is_read_in_its_rows_currency() -> None:
    read = AssetRead.model_validate(_row(currency="JPY", current_value=1234.0, current_value_minor=1234))

    assert read.current_value == _money("1234", "JPY")
    assert json.loads(read.model_dump_json())["current_value"] == 1234


def test_the_twin_is_the_figure_where_it_and_the_float_disagree() -> None:
    # The twin holds the cents the trigger wrote; the float column is the old view of them.
    read = AssetRead.model_validate(_row(current_value=12.339999999, current_value_minor=1234))

    assert read.current_value == _money("12.34", "EUR")


@pytest.mark.parametrize(
    ("value", "currency", "expected"),
    [(12.34, "EUR", "12.34"), (0.125, "EUR", "0.13"), (-0.125, "USD", "-0.13"), (1234.5, "JPY", "1235"), (1.2345, "KWD", "1.235")],
)
def test_a_row_without_its_twin_yet_reads_its_float_once(value: float, currency: str, expected: str) -> None:
    read = AssetRead.model_validate(_row(current_value=value, currency=currency))

    assert read.current_value == _money(expected, currency)
    assert read.current_value == exact_figures.stored(None, value, currency)


def test_a_twin_in_the_base_reads_the_base_from_the_context() -> None:
    row = _row(threshold=250.0, threshold_minor=25000)

    assert AssetRead.model_validate(row, context=base_context("USD")).threshold == _money("250", "USD")
    assert AssetRead.model_validate(row, context=base_context("JPY")).threshold == _money("25000", "JPY")
    with pytest.raises(ValidationError, match="base currency"):
        AssetRead.model_validate(row)


def test_no_figure_is_none_and_a_withheld_float_stays_withheld() -> None:
    empty = _row(threshold=None, threshold_minor=None)

    assert AssetRead.model_validate(empty, context=base_context("EUR")).threshold is None
    with pytest.raises(ValidationError, match="base currency"):
        # Loud even where the figure is None: a route that forgets the base fails its first test,
        # not the first reader who sets a threshold.
        AssetRead.model_validate(empty)
    with pytest.raises(ValidationError):
        # A non-null money field cannot be withheld: NaN is no figure, and it does not become 0.
        AssetRead.model_validate(_row(current_value=math.nan))


class LineRead(MoneyTwins):
    """A read model that does not repeat its row's currency."""

    money_twins = {"amount": ("amount_minor", "currency")}
    model_config = ConfigDict(from_attributes=True)

    amount: MoneyNumber


def test_a_currency_is_read_in_capitals_and_a_row_without_one_is_in_the_base() -> None:
    # The triggers' reading (`money_minor_triggers.currency_sql`): the row's code upper-cased, and
    # the base where the row names none.
    assert AssetRead.model_validate(_row(currency="usd", current_value_minor=5)).current_value == _money("0.05", "USD")
    row = SimpleNamespace(amount=1.0, amount_minor=5, currency=None)

    assert LineRead.model_validate(row, context=base_context("KWD")).amount == _money("0.005", "KWD")
    with pytest.raises(ValidationError, match="base currency"):
        # Never read as euros: without the base the figure has no currency.
        LineRead.model_validate(row)


def test_money_handed_in_is_kept_and_a_mapping_reads_like_a_row() -> None:
    given = _money("9.99", "GBP")
    assert AssetRead.model_validate(_row(currency="GBP", current_value=given)).current_value is given

    from_mapping = AssetRead.model_validate(
        {"name": "Car", "currency": "USD", "current_value": 1.0, "current_value_minor": 1999}
    )
    assert from_mapping.current_value == _money("19.99", "USD")
    assert AssetRead(name="Car", currency="USD", current_value=1.5).current_value == _money("1.50", "USD")


def test_a_list_of_rows_and_a_built_model_read_alike() -> None:
    rows = [_row(current_value_minor=n, threshold_minor=n) for n in (1, 20, 300)]

    reads = TypeAdapter(list[AssetRead]).validate_python(rows, context=base_context("EUR"))

    assert [r.current_value for r in reads] == [_money(t, "EUR") for t in ("0.01", "0.20", "3.00")]
    assert AssetRead.model_validate(reads[0]) is reads[0]
    assert TypeAdapter(AssetRead).validate_python(reads[1]).threshold == _money("0.20", "EUR")


def test_a_real_orm_row_reads_through_its_twin() -> None:
    class ManualAssetRead(MoneyTwins):
        money_twins = {"current_value": ("current_value_minor", "currency")}
        model_config = ConfigDict(from_attributes=True)

        name: str
        currency: str
        current_value: MoneyNumber

    unflushed = ManualAsset(name="Flat", kind="property", current_value=425000.5, currency="EUR")
    assert unflushed.current_value_minor is None
    assert ManualAssetRead.model_validate(unflushed).current_value == _money("425000.50", "EUR")

    unflushed.current_value_minor = 42500051
    assert ManualAssetRead.model_validate(unflushed).current_value == _money("425000.51", "EUR")


def test_a_twin_named_for_a_field_the_model_lacks_is_refused_when_the_class_is_made() -> None:
    with pytest.raises(TypeError, match="balance"):

        class Broken(MoneyTwins):
            money_twins = {"balance": ("balance_minor", "currency")}

            currency: str


async def test_an_answer_reads_through_fastapis_response_model() -> None:
    from httpx import ASGITransport, AsyncClient

    app = FastAPI()
    rows = [SimpleNamespace(amount=1.0, amount_minor=n, currency="JPY") for n in (5, 1234)]

    # Rows straight to the response model: a twin in the row's own currency needs no context.
    @app.get("/lines", response_model=list[LineRead])
    async def lines() -> Any:
        return rows

    # A twin in the base: the route builds the models with the base, and they pass as built.
    @app.get("/assets", response_model=list[AssetRead])
    async def assets() -> Any:
        found = [_row(currency="USD", current_value_minor=1999, threshold=None, threshold_minor=250)]
        return TypeAdapter(list[AssetRead]).validate_python(found, context=base_context("KWD"))

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get("/lines")).json() == [{"amount": 5}, {"amount": 1234}]
        answer = (await client.get("/assets")).json()

    assert answer == [{"name": "Home", "currency": "USD", "current_value": 19.99, "threshold": 0.25}]
