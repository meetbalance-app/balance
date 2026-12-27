#!/usr/bin/env python3
"""A field the server publishes that the client's contract does not name is a floor that only goes down (#713).

WHY THIS EXISTS. `accounts_balance_savings` (#262) was published on every summary and stood in
no TypeScript type, so nothing could read it — and the phone counted for itself and printed a
confident zero over savings nobody had computed. It went unseen for eight months because there
was no list on the client side for it to be missing from: a translation key without a reader is
caught by #452's gate because the list of keys exists; a field without a name fell on no list.

WHAT IT MEASURES, and the scope rule is the decision (owner, 19 September 2026, inventory
point 12): every response schema reachable from a 2xx response in `backend/openapi.snapshot.json`,
closed over one level of nested `$ref`, excluding names that start with `_` (a private result
class is the author saying "not a contract") and FastAPI's own `ValidationError` /
`HTTPValidationError`. Every property name of those schemas is looked for among the property
names of `frontend/src/lib/types.ts`. What is not there is counted, and the count may only fall.

The floor is EXACT, the shape the i18n key-usage gate carries: above it is a new unnamed field
(red, with the name); below it is good news and still red, because a floor left stale is a gate
that has stopped measuring (ADR-0008's rule for coverage floors). Lower FLOOR to the printed
number in the same commit that named the fields.

NOT COVERED, printed on every run: a name that exists in `types.ts` on a DIFFERENT type than the
one the server publishes it on counts as named (this is a name check, not a shape check — the
snapshot gate and the response-model gate own shapes); fields reached only through a `$ref`
deeper than one level; and whether a named field is read by any screen.

Measured on 19 September 2026: 71 names over 23 schemas under this rule. The issue's headline of
twenty was August's count under a wider question (named anywhere in `frontend/src`, 38 today);
the rule above is the one the owner chose, because a field the typed contract does not carry is
one no typed code can read.

Runs standalone (stdlib only):
    python3 scripts/check_published_fields_named.py            # the gate
    python3 scripts/check_published_fields_named.py --list     # every unnamed field, by schema
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = REPO_ROOT / "backend" / "openapi.snapshot.json"
TYPES = REPO_ROOT / "frontend" / "src" / "lib" / "types.ts"

#: The exact number of published names `types.ts` does not carry. Only ever lower it, in the
#: commit that names the fields (or removes them from the response).
#: 70 since #1068 (20 September 2026): the recovery-codes types carry a name another schema
#: published unnamed, and a name carried by a different type counts as named (see NOT COVERED).
#: 69 since #1795 (30 September 2026): the SimpleFIN status type names `errors`, which the statement
#: import's result published unnamed.
#: 54 since #1850 (1 October 2026): the internal-transfer reconciliation's answer is typed, so its
#: renamed `_base` fields and their one-release `_eur` names are named, and its other fields with them.
#: 53 since #1930 (4 October 2026): the update card reads the update status, so `previous_commit` is named.
#: 51 since #2604 (27 October 2026): the founding checkout was removed, and its config and status
#: answers with it.
FLOOR = 51

FRAMEWORK_SCHEMAS = frozenset({"ValidationError", "HTTPValidationError"})
_PROPERTY_NAME = re.compile(r"^\s*(?:readonly\s+)?([A-Za-z_][A-Za-z0-9_]*)\??\s*:", re.MULTILINE)


def _refs(node: object, out: set[str]) -> None:
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str):
            out.add(ref.rsplit("/", 1)[-1])
        for value in node.values():
            _refs(value, out)
    elif isinstance(node, list):
        for value in node:
            _refs(value, out)


def published_schemas(snapshot: dict) -> set[str]:
    """Schemas reachable from a 2xx response, plus one level of nested `$ref`, minus the exclusions."""
    schemas = snapshot.get("components", {}).get("schemas", {})
    top: set[str] = set()
    for operations in snapshot.get("paths", {}).values():
        for operation in operations.values():
            if not isinstance(operation, dict):
                continue
            for code, response in (operation.get("responses") or {}).items():
                if str(code).startswith("2"):
                    _refs(response, top)
    reach = set(top)
    for name in top:
        _refs(schemas.get(name, {}), reach)
    return {n for n in reach if not n.startswith("_") and n not in FRAMEWORK_SCHEMAS}


def unnamed_fields(snapshot: dict, types_source: str) -> dict[str, list[str]]:
    """Per published schema, the property names `types.ts` never names. Empty when all are named."""
    schemas = snapshot.get("components", {}).get("schemas", {})
    named = set(_PROPERTY_NAME.findall(types_source))
    found: dict[str, list[str]] = {}
    for schema in sorted(published_schemas(snapshot)):
        properties = (schemas.get(schema) or {}).get("properties") or {}
        missing = [name for name in properties if name not in named]
        if missing:
            found[schema] = missing
    return found


def main(argv: list[str]) -> int:
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    found = unnamed_fields(snapshot, TYPES.read_text(encoding="utf-8"))
    count = sum(len(v) for v in found.values())
    reach = len(published_schemas(snapshot))

    print(
        f"[published-fields] {count} published name(s) over {len(found)} schema(s) that "
        f"frontend/src/lib/types.ts does not name; {reach} schema(s) reachable from a 2xx "
        f"response (one level of nesting, `_`-prefixed and FastAPI's own excluded)."
    )
    print("[published-fields] NOT COVERED: a name carried by a different type counts as named; "
          "refs deeper than one level; whether a named field is read by any screen.")
    if "--list" in argv or count != FLOOR:
        for schema, names in found.items():
            print(f"  {schema}: {', '.join(names)}")
    if count > FLOOR:
        print(f"\n[published-fields] FAIL — {count} is {count - FLOOR} more than the floor of {FLOOR}. "
              "A response field the client's contract does not name is a figure nothing typed can "
              "read: add it to types.ts (and a reader), or take it out of the response.", file=sys.stderr)
        return 1
    if count < FLOOR:
        print(f"\n[published-fields] FAIL — {count} is {FLOOR - count} FEWER than the floor of {FLOOR}: "
              "good news and still red. Lower FLOOR in scripts/check_published_fields_named.py to "
              f"{count} in this commit, so the floor keeps measuring.", file=sys.stderr)
        return 1
    print(f"[published-fields] at the floor of {FLOOR}.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
