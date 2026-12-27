"""`scripts/check_published_fields_named.py` can fail in both directions, and its scope rule holds (#713).

The gate counts response fields the client's contract does not name and holds the count at an
exact floor. A gate that only ever passes is the defect #713 exists to close, so both edges are
driven here on a synthetic snapshot: one field more than the floor is red, one fewer is red, the
floor itself is green. And the scope rule is pinned — a `_Private` result class, FastAPI's
`ValidationError` and a schema reachable only from a 4xx response are outside it.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_published_fields_named.py"


def _load():
    spec = importlib.util.spec_from_file_location("check_published_fields_named", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _snapshot() -> dict:
    return {
        "paths": {
            "/a": {"get": {"responses": {"200": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Outer"}}}}}}},
            "/b": {"get": {"responses": {"404": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/OnlyOnError"}}}}}}},
            "/c": {"post": {"responses": {"200": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/_Private"}}}}}}},
            "/d": {"get": {"responses": {"422": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/HTTPValidationError"}}}}}}},
        },
        "components": {
            "schemas": {
                "Outer": {"properties": {"named": {}, "inner": {"$ref": "#/components/schemas/Inner"}}},
                "Inner": {"properties": {"also_named": {}, "unnamed_one": {}}},
                "OnlyOnError": {"properties": {"error_only": {}}},
                "_Private": {"properties": {"private_field": {}}},
                "HTTPValidationError": {"properties": {"detail": {}}},
            }
        },
    }


TYPES = "export interface Outer {\n  named: string;\n  inner: Inner;\n  also_named?: number;\n}\n"


def test_the_scope_rule_reaches_2xx_and_one_level_of_nesting_and_nothing_else() -> None:
    m = _load()
    assert m.published_schemas(_snapshot()) == {"Outer", "Inner"}


def test_it_names_exactly_the_fields_the_contract_lacks() -> None:
    m = _load()
    assert m.unnamed_fields(_snapshot(), TYPES) == {"Inner": ["unnamed_one"]}


@pytest.mark.parametrize(
    ("floor", "expected"),
    [(1, 0), (0, 1), (2, 1)],
    ids=["at the floor: green", "one more than the floor: red", "one fewer than the floor: red"],
)
def test_the_floor_is_exact_in_both_directions(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, floor: int, expected: int
) -> None:
    m = _load()
    snapshot = tmp_path / "snap.json"
    types = tmp_path / "types.ts"
    import json

    snapshot.write_text(json.dumps(_snapshot()), encoding="utf-8")
    types.write_text(TYPES, encoding="utf-8")
    monkeypatch.setattr(m, "SNAPSHOT", snapshot)
    monkeypatch.setattr(m, "TYPES", types)
    monkeypatch.setattr(m, "FLOOR", floor)
    assert m.main([]) == expected


def test_the_real_tree_sits_on_the_floor() -> None:
    """The floor in the script is today's count, not a number someone remembered."""
    m = _load()
    assert m.main([]) == 0, "run the script: the count moved, and the floor must move with it"


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
