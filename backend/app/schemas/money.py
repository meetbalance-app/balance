"""How `Money` goes on the wire: the owner's choice 2 on plan #1811 (#1846).

  * `MoneyNumber`, for the app: a JSON number whose value is the exact amount. The screens and the
    phone shortcuts read numbers, and a double carries every amount of up to fifteen significant
    digits exactly; one it cannot carry is refused, never sent as a neighbour.
  * `MoneyText`, for export and the accounting links: a JSON string with exactly the currency's
    decimals ("12.30", "1234", "1.200"), so no float sits anywhere on the way.

The currency travels in a field of its own. The data export and both CSV exports write their
amounts with `money_text` (#1850, `services/export_amounts.py`); `MoneyNumber` goes on a field once
the path behind it hands its schema a `Money`. Below them, the types the schemas move onto
(#1850): `AmountNumber` for what the app sends, `MoneyTwins` for read models, `RateNumber` and the
names of the numbers that are not money (docs/rules/backend-architecture.md, "The wire types").
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated, Any, ClassVar, TypeAlias, cast

from pydantic import (
    BaseModel,
    GetCoreSchemaHandler,
    GetJsonSchemaHandler,
    PlainSerializer,
    PlainValidator,
    ValidationInfo,
    WithJsonSchema,
    model_validator,
)
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import core_schema

from app.core.money import Money, decimal_from_json, from_minor, round_money


def _only_money(value: object) -> Money:
    if not isinstance(value, Money):
        raise ValueError(f"a money field holds Money, not {type(value).__name__}")
    return value


def _exact_number(amount: Decimal) -> float:
    number = float(amount)
    if Decimal(repr(number)) != amount:
        raise ValueError("this amount has more digits than a JSON number carries exactly")
    return number


def money_number(money: Money) -> float:
    """`money` as `MoneyNumber` sends it (and `exact_figures.json_numbers`): the JSON number whose
    value is its exact amount, refused (`ValueError`) where a double cannot carry it."""
    return _exact_number(money.amount)


def money_text(money: Money) -> str:
    """`money` as `MoneyText` writes it: its amount with exactly its currency's decimals. The data
    export and the CSV exports write their amounts with this too (#1850)."""
    return format(money.amount, "f")


MoneyNumber = Annotated[
    Money,
    PlainValidator(_only_money),
    PlainSerializer(money_number, return_type=float),
    WithJsonSchema({"type": "number"}),
]
MoneyText = Annotated[
    Money,
    PlainValidator(_only_money),
    PlainSerializer(money_text, return_type=str),
    WithJsonSchema({"type": "string", "pattern": r"^-?[0-9]+(\.[0-9]+)?$"}),
]



_BOUNDS = ("gt", "ge", "lt", "le", "multiple_of")
#: Eighteen digits either side of the point: past them no twin holds an amount, and grid work grows.
_REACH_DIGITS = 18


def _within_reach(amount: Decimal) -> Decimal:
    if amount.is_zero():
        return amount
    _, digits, exponent = amount.as_tuple()
    last = cast(int, exponent) + len(digits) - len(bytes(digits).rstrip(b"\0"))
    if amount.adjusted() >= _REACH_DIGITS or last < -_REACH_DIGITS:
        raise ValueError("an amount has at most eighteen digits before the point and eighteen after it")
    return amount


def _amount_number(value: Decimal | float) -> float:
    # A float is a default not validated, which the JSON schema generation hands in as written.
    return _exact_number(value) if isinstance(value, Decimal) else float(value)


def _rate_number(value: Decimal | float) -> float:
    return float(value)


@dataclass(frozen=True)
class _DecimalNumber:
    """A `Decimal` sent as a JSON number, its JSON schema the float field's, bounds included.

    PYDANTIC'S OWN DECIMAL NODE, and around an amount's only the reach check (its digit count reads
    a value past the context's exponents as zero): a bound on an OPTIONAL amount lands on that
    function node and renders as `"ge": 0`, not `"minimum": 0`. It reads every number as
    `decimal_from_json` does, and text as `Decimal` does, "1_000" included, as the float fields."""

    send: Callable[[Decimal | float], float]
    reach: bool = False

    def __get_pydantic_core_schema__(self, source: Any, handler: GetCoreSchemaHandler) -> core_schema.CoreSchema:
        # The decimal node, with a required field's bounds; an optional field's land around it later.
        schema = cast(dict[str, Any], handler(source))
        if schema.get("type") != "decimal":
            raise TypeError(f"a JSON number of this kind is a Decimal, not {source}")
        serialization = core_schema.plain_serializer_function_ser_schema(
            self.send, return_schema=core_schema.float_schema()
        )
        node = cast(core_schema.CoreSchema, {**schema, "allow_inf_nan": False, "serialization": serialization})
        if not self.reach:
            return node
        return core_schema.no_info_after_validator_function(_within_reach, node, serialization=serialization)

    def __get_pydantic_json_schema__(
        self, schema: core_schema.CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        node = cast(dict[str, Any], schema)
        node = node["schema"] if node.get("type") == "function-after" else node
        return handler(core_schema.float_schema(**{key: node[key] for key in _BOUNDS if key in node}))


#: AN AMOUNT THE APP SENDS (D1: a request body, a query parameter, a two-way `*Base` model): the
#: digits the JSON number carried as a `Decimal`, sent back as that number (refused where a double
#: cannot carry it), with the float field's JSON schema. Write a bound as a whole number and a
#: default as `Field(default=0.0, validate_default=True)`: a `Decimal` default shows as "0" where it
#: is read and 0.0 where it is sent, and FastAPI splits the model. The route puts it on its grid.
AmountNumber = Annotated[Decimal, _DecimalNumber(_amount_number, reach=True)]
#: AN EXCHANGE RATE (D6) as the exact decimal it is, sent as a number (the nearest double where
#: it has more digits than one carries: it is no amount).
RateNumber = Annotated[Decimal, _DecimalNumber(_rate_number)]

#: NUMBERS ON THE WIRE THAT ARE NOT MONEY (D2, D3): the float they were, under a name that says so
#: (a `FiniteFloat` stays finite with `Field(allow_inf_nan=False)`). A share or a confidence; a
#: score; a holding's units; a trace's value in its `unit`; a figure whose unit varies by row.
Ratio: TypeAlias = float
Score: TypeAlias = float
Quantity: TypeAlias = float
TraceValue: TypeAlias = float
Mixed: TypeAlias = float



BASE_CONTEXT_KEY = "base_currency"


def base_context(base: str) -> dict[str, str]:
    """The context a read model with a twin in the base is built with (`fx.get_base_currency`)."""
    return {BASE_CONTEXT_KEY: base}


_ABSENT = object()


def _attribute(data: object, name: str) -> object:
    if isinstance(data, Mapping):
        return data.get(name, _ABSENT)
    return getattr(data, name, _ABSENT)


def _stored(minor: object, value: object, currency: str) -> Money | None:
    """`exact_figures.stored`'s rule (a schema imports no service): the twin, else the float read
    once onto the grid as the triggers read it; None where withheld."""
    if minor is not None and minor is not _ABSENT:
        if isinstance(minor, bool) or not isinstance(minor, int):
            raise ValueError(f"a money twin holds whole minor units, not {type(minor).__name__}")
        return from_minor(minor, currency)
    try:
        return round_money(decimal_from_json(value), currency)
    except (TypeError, ValueError):
        return None


class _Overlay:
    """A row with its twins' figures laid over its money attributes, for `from_attributes`."""

    __slots__ = ("_figures", "_row")

    def __init__(self, row: object, figures: Mapping[str, Money | None]) -> None:
        self._row = row
        self._figures = figures

    def __getattr__(self, name: str) -> Any:
        if name in self._figures:
            return self._figures[name]
        return getattr(self._row, name)


class MoneyTwins(BaseModel):
    """A read model whose money fields are their whole-minor-unit twins (#1847), as the `Money` a
    `MoneyNumber` takes: `money_twins = {"balance": ("balance_minor", "currency")}`, the field (as
    the row names it) to its twin's and its currency's attributes. A currency of None is the base
    (a budget, a goal, a threshold), and so is a row that names none: build the model with
    `model_validate(row, context=base_context(base))`; a missing base is refused, never the euro.
    The figure is the twin, else the float read once (a row not flushed), None where withheld; a
    `Money` handed in is kept, a mapping reads like a row."""

    money_twins: ClassVar[Mapping[str, tuple[str, str | None]]] = {}

    @classmethod
    def __pydantic_init_subclass__(cls, **kwargs: Any) -> None:
        super().__pydantic_init_subclass__(**kwargs)
        unknown = sorted(set(cls.money_twins) - set(cls.model_fields))
        if unknown:
            raise TypeError(f"{cls.__name__}.money_twins names no field of it: {', '.join(unknown)}")

    @model_validator(mode="before")
    @classmethod
    def _read_money_twins(cls, data: Any, info: ValidationInfo) -> Any:
        if isinstance(data, cls):
            return data
        figures: dict[str, Money | None] = {}
        for name, (minor_name, currency_name) in cls.money_twins.items():
            value = _attribute(data, name)
            minor = _attribute(data, minor_name)
            if isinstance(value, Money) or (value is _ABSENT and minor is _ABSENT):
                continue
            currency = None if currency_name is None else _attribute(data, currency_name)
            if not isinstance(currency, str):
                currency = (info.context or {}).get(BASE_CONTEXT_KEY)
                if not isinstance(currency, str):
                    raise ValueError(
                        f"{cls.__name__}.{name} is kept in the installation's base currency: build "
                        "it with context=base_context(base)"
                    )
            figures[name] = _stored(minor, None if value is _ABSENT else value, currency.upper())
        if not figures:
            return data
        if isinstance(data, Mapping):
            return {**data, **figures}
        return _Overlay(data, figures)
