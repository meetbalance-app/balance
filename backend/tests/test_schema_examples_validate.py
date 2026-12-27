"""Every example a schema publishes is a value that schema accepts (#1371).

The API docs gate checks that an example EXISTS. Four did not validate against their own model:
the task examples named `rematch_all`, a kind removed long ago; the envelope-move example left out
ten required fields of each envelope; the categorisation metrics left out `overview`. The OpenAPI
page showed readers a request or response the API would never produce.

A `MoneyNumber` FIELD (#1850) publishes a JSON number and holds the `Money` it was made from, which
its validator alone accepts. Its example number is read as that `Money`, in the base the example
names, else in the currency it names (a row's figure), else in euros, nested models included, so
the check also says the number lies on that grid. A read model built from its twins gets the base.
"""
from __future__ import annotations

import importlib
import inspect
import pkgutil
from typing import Any, get_args

import pytest
from pydantic import BaseModel

import app.schemas as schemas
from app.core.money import Money, decimal_from_json
from app.schemas.money import base_context


def _examples() -> list[tuple[str, type[BaseModel], dict[str, Any]]]:
    found: list[tuple[str, type[BaseModel], dict[str, Any]]] = []
    for info in pkgutil.iter_modules(schemas.__path__):
        module = importlib.import_module(f"app.schemas.{info.name}")
        for name, cls in inspect.getmembers(module, inspect.isclass):
            if not issubclass(cls, BaseModel) or cls.__module__ != module.__name__:
                continue
            extra = (cls.model_config or {}).get("json_schema_extra")
            if not isinstance(extra, dict):
                continue
            raw: Any = extra.get("examples") or []
            listed = [extra["example"]] if "example" in extra else list(raw)
            found.extend((f"{info.name}.{name}", cls, e) for e in listed if isinstance(e, dict))
    return found


EXAMPLES = _examples()


def _holds_money(annotation: object) -> bool:
    """Whether a field's type is `Money` (a `MoneyNumber`, alone or optional)."""
    return annotation is Money or any(_holds_money(arg) for arg in get_args(annotation))


def _nested(annotation: object) -> type[BaseModel] | None:
    """The model a field holds, alone, optional or in a list; None for any other type."""
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation
    return next((m for m in map(_nested, get_args(annotation)) if m is not None), None)


def _code(example: dict[str, Any], outer: str = "EUR") -> str:
    return str(example.get("base_currency") or example.get("currency") or outer)


def _as_held(model: type[BaseModel], example: dict[str, Any], outer: str = "EUR") -> dict[str, Any]:
    """`example` as the model holds it: each `MoneyNumber` field's number as the `Money` it stands
    for, in the example's `base_currency` (an answer with such a field names its base), else in its
    `currency`, and each nested model's example the same way."""
    held, code = dict(example), _code(example, outer)
    for name, field in model.model_fields.items():
        value = held.get(name)
        inner = _nested(field.annotation)
        if value is None:
            continue
        if _holds_money(field.annotation) and isinstance(value, list):
            held[name] = [None if v is None else Money(decimal_from_json(v), code) for v in value]
        elif _holds_money(field.annotation):
            held[name] = Money(decimal_from_json(value), code)
        elif inner is not None and isinstance(value, dict):
            held[name] = _as_held(inner, value, code)
        elif inner is not None and isinstance(value, list):
            held[name] = [_as_held(inner, v, code) if isinstance(v, dict) else v for v in value]
    return held


def test_there_are_examples_to_check() -> None:
    assert len(EXAMPLES) > 200


@pytest.mark.parametrize(("name", "model", "example"), EXAMPLES, ids=[e[0] for e in EXAMPLES])
def test_the_example_validates(name: str, model: type[BaseModel], example: dict[str, Any]) -> None:
    model.model_validate(_as_held(model, example), context=base_context(_code(example)))
