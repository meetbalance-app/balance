"""The API description writes every numeric bound as JSON Schema names it (#1918).

Pydantic writes the bound of an OPTIONAL amount (`AmountNumber | None` with `ge=0`) under its own
name, `"ge": 0`, because the bound sits on a function node its schema generator has no keyword for.
The server still refuses the value; only a reader of the document lost the bound: a generated
client, or the API fuzz, which draws its boundary cases from `minimum` and `maximum`. The app
renames them when it builds its document (`app/main.py`); these hold the committed snapshot and the
app's own document to that.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import Query
from pydantic import BaseModel, ConfigDict, Field

from app.main import app
from app.schemas.money import AmountNumber

SNAPSHOT = Path(__file__).resolve().parents[1] / "openapi.snapshot.json"
RAW_BOUNDS = ("ge", "le", "gt", "lt")
#: Keywords whose value is data, not a schema: an example may hold a key named like a bound.
LITERALS = {"default", "example", "examples", "enum", "const"}


def _raw_bounds(node: Any, where: str = "") -> list[str]:
    """Every place in `node` where a schema carries a bound under pydantic's own name; a field
    named like one, and data in an example or a default, are no such place."""
    found: list[str] = []
    if isinstance(node, list):
        for index, item in enumerate(node):
            found += _raw_bounds(item, f"{where}/{index}")
    elif isinstance(node, dict):
        found += [f"{where}/{key}" for key in RAW_BOUNDS if key in node]
        for key, value in node.items():
            if key == "properties" and isinstance(value, dict):
                for name, field in value.items():
                    found += _raw_bounds(field, f"{where}/properties/{name}")
            elif key not in LITERALS:
                found += _raw_bounds(value, f"{where}/{key}")
    return found


def test_the_committed_snapshot_has_no_bound_under_pydantics_own_name() -> None:
    assert _raw_bounds(json.loads(SNAPSHOT.read_text(encoding="utf-8"))) == []


def test_the_apps_document_writes_an_optional_amounts_bound_as_minimum_and_maximum() -> None:
    document = app.openapi()
    schemas = document["components"]["schemas"]

    assert _raw_bounds(document) == []
    threshold = schemas["AccountUpdate"]["properties"]["low_balance_threshold"]["anyOf"]
    assert threshold == [{"maximum": 1_000_000, "minimum": 0, "type": "number"}, {"type": "null"}]
    assert schemas["AccountUpdate"]["properties"]["savings_goal"]["anyOf"][0] == {"minimum": 0, "type": "number"}


class Limits(BaseModel):
    """A body whose fields are named like a bound and like a keyword holding data, each an optional
    bounded amount, and whose example holds keys named like bounds."""

    model_config = ConfigDict(json_schema_extra={"examples": [{"lt": 5, "ge": 1}]})

    lt: AmountNumber | None = Field(None, ge=0, le=10)
    example: AmountNumber | None = Field(None, ge=0)


async def _limits(body: Limits, cap: AmountNumber | None = Query(None, gt=0, lt=100)) -> None:
    """A route taking `Limits` in its body and an optional bounded amount as a query parameter."""


def test_only_a_schemas_bound_is_renamed_never_a_field_or_an_example_named_like_one() -> None:
    api = type(app)()
    api.post("/limits")(_limits)

    document = api.openapi()
    limits = document["components"]["schemas"]["Limits"]
    cap = document["paths"]["/limits"]["post"]["parameters"][0]["schema"]["anyOf"][0]

    assert limits["properties"]["lt"]["anyOf"][0] == {"maximum": 10, "minimum": 0, "type": "number"}
    assert limits["properties"]["example"]["anyOf"][0] == {"minimum": 0, "type": "number"}
    assert limits["examples"] == [{"lt": 5, "ge": 1}]
    assert cap == {"exclusiveMaximum": 100, "exclusiveMinimum": 0, "type": "number"}
    assert _raw_bounds(document) == []


def test_the_walk_finds_a_raw_bound_in_a_schema_and_only_there() -> None:
    document = {
        "paths": {"/x": {"get": {"parameters": [{"name": "lt", "schema": {"anyOf": [{"gt": 0}]}}]}}},
        "components": {"schemas": {"M": {
            "properties": {"ge": {"type": "number"}, "example": {"le": 1}},
            "examples": [{"lt": 1}],
            "default": {"ge": 2},
        }}},
    }

    assert _raw_bounds(document) == [
        "/paths//x/get/parameters/0/schema/anyOf/0/gt",
        "/components/schemas/M/properties/example/le",
    ]
