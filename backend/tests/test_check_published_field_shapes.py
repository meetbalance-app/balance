"""`scripts/check_published_field_shapes.py` can fail in both directions and names what differs (#1702).

The gate lays each OpenAPI schema beside the `types.ts` type of the same name (or the one
`MAPPING` names) and counts, per field both carry, a different kind and a null on one side only.
Driven here: each kind of difference on a synthetic pair, what the reader must follow (an alias,
`extends`, `Partial<…>`, a type spread over lines, a comment that is not a field), the exact floor
in both directions, a stale mapping line — and the issue's own proof on the real tree: one
`number | null` turned into `number` in a copy of `types.ts` is red, with the field and the type.
"""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "check_published_field_shapes.py"


def _load():
    spec = importlib.util.spec_from_file_location("check_published_field_shapes", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _snapshot() -> dict:
    return {
        "components": {
            "schemas": {
                "Outer": {
                    "properties": {
                        "same": {"type": "integer"},
                        "maybe": {"anyOf": [{"type": "number"}, {"type": "null"}]},
                        "turned_text": {"type": "number"},
                        "never_null": {"type": "string"},
                        "status": {"type": "string", "enum": ["a", "b"]},
                        "inner": {"$ref": "#/components/schemas/Inner"},
                        "kind": {"$ref": "#/components/schemas/Kind"},
                        "rows": {"type": "array", "items": {"type": "string"}},
                        "server_only": {"type": "string"},
                    }
                },
                "Inner": {"properties": {"flag": {"anyOf": [{"type": "boolean"}, {"type": "null"}]}}},
                "Kind": {"type": "string", "enum": ["x", "y"]},
                "ThingRead": {"properties": {"n": {"type": "number"}}},
                "Orphan": {"properties": {"x": {"type": "string"}}},
            }
        }
    }


TYPES = """
type Status = "a" | "b";
type Kind =
  | "x"
  | "y";

interface Base {
  // same: string;  (a comment is not a field)
  same: number;
}

export interface Outer extends Base {
  /** The value; `null` when it was withheld. */
  maybe: number;
  turned_text: string;
  never_null: string | null;
  status: Status;
  inner: Inner;
  kind:
    Kind;
  rows: (string | null)[];
  client_only: number;
}

export type Inner = Partial<{ flag: boolean | null }>;

export interface Thing {
  n: number;
}
"""


def test_it_counts_a_kind_and_a_null_in_both_directions_and_nothing_else(monkeypatch: pytest.MonkeyPatch) -> None:
    m = _load()
    monkeypatch.setattr(m, "MAPPING", {"ThingRead": "Thing"})
    result = m.compare(_snapshot(), TYPES)
    assert result["differences"] == [
        ("Outer", "Outer", "maybe", "null: the schema allows null, types.ts does not"),
        ("Outer", "Outer", "turned_text", "kind: the schema says number, types.ts says string"),
        ("Outer", "Outer", "never_null", "null: types.ts allows null, the schema does not"),
    ]
    assert result["compared"] == ["Inner", "Outer", "ThingRead"]
    assert result["no_type"] == ["Orphan"]
    assert result["not_object"] == ["Kind"]
    assert result["one_side"] == 2


def test_a_type_named_differently_is_outside_until_mapped(monkeypatch: pytest.MonkeyPatch) -> None:
    m = _load()
    monkeypatch.setattr(m, "MAPPING", {})
    assert "ThingRead" in m.compare(_snapshot(), TYPES)["no_type"]


def _run(m, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, snapshot: dict, types: str) -> int:
    snapshot_file = tmp_path / "snap.json"
    types_file = tmp_path / "types.ts"
    snapshot_file.write_text(json.dumps(snapshot), encoding="utf-8")
    types_file.write_text(types, encoding="utf-8")
    monkeypatch.setattr(m, "SNAPSHOT", snapshot_file)
    monkeypatch.setattr(m, "TYPES", types_file)
    return m.main([])


@pytest.mark.parametrize(
    ("floor", "expected"),
    [(3, 0), (2, 1), (4, 1)],
    ids=["at the floor: green", "one more than the floor: red", "one fewer than the floor: red"],
)
def test_the_floor_is_exact_in_both_directions(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, floor: int, expected: int
) -> None:
    m = _load()
    monkeypatch.setattr(m, "MAPPING", {"ThingRead": "Thing"})
    monkeypatch.setattr(m, "FLOOR", floor)
    assert _run(m, monkeypatch, tmp_path, _snapshot(), TYPES) == expected


def test_a_mapping_line_whose_type_is_gone_is_red(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    m = _load()
    monkeypatch.setattr(m, "MAPPING", {"ThingRead": "Thing", "Orphan": "Renamed"})
    monkeypatch.setattr(m, "FLOOR", 3)
    assert _run(m, monkeypatch, tmp_path, _snapshot(), TYPES) == 1
    assert "Orphan -> Renamed" in capsys.readouterr().err


def test_one_nullable_number_made_plain_in_a_copy_of_the_real_types_is_red_and_named(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The issue's proof, on the real snapshot and a copy of the real `types.ts`."""
    m = _load()
    snapshot = json.loads(m.SNAPSHOT.read_text(encoding="utf-8"))
    source = m.TYPES.read_text(encoding="utf-8")
    schemas = snapshot["components"]["schemas"]
    ts = m.TypesFile(source)
    edited = None
    for schema in m.compare(snapshot, source)["compared"]:
        type_name = m.MAPPING.get(schema, schema)
        if type_name not in ts.interfaces:
            continue
        for field, prop in schemas[schema]["properties"].items():
            if m.schema_kinds(prop, schemas) != ({"number"}, True):
                continue
            block = re.search(rf"interface {type_name}\b[^{{]*\{{(.*?)\n\}}", source, re.DOTALL)
            assert block is not None
            member = f"\n  {field}: number | null;"
            at = source.find(member, block.start(1), block.end(1))
            if at >= 0:
                edited = (schema, type_name, field, source[:at] + f"\n  {field}: number;" + source[at + len(member):])
                break
        if edited:
            break
    assert edited is not None, "no `number | null` field on both sides to turn into `number`"
    schema, type_name, field, copy = edited
    monkeypatch.setattr(m, "FLOOR", len(m.compare(snapshot, source)["differences"]))
    assert _run(m, monkeypatch, tmp_path, snapshot, copy) == 1
    out = capsys.readouterr().out
    shown = schema if schema == type_name else f"{schema} (types.ts {type_name})"
    assert f"  {shown}.{field} — null: the schema allows null, types.ts does not" in out


def test_the_real_tree_sits_on_the_floor() -> None:
    """The floor in the script is today's count, not a number someone remembered."""
    m = _load()
    assert m.main([]) == 0, "run the script: the count moved, and the floor must move with it"


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
