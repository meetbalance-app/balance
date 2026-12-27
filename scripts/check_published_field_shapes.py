#!/usr/bin/env python3
"""A field `types.ts` types differently from the server's schema is a floor that only goes down (#1702).

WHY THIS EXISTS. `check_published_fields_named.py` (#713) asks whether the client's contract NAMES
a field; it says itself that it does not look at the shape. So a field the server may send as
`null` that `frontend/src/lib/types.ts` calls a plain `number` passes it, and so does an amount
that turns from a number into a string. The snapshot gate (`export_openapi_snapshot.py --check`)
makes every backend change visible, but it compares nothing with the frontend.

WHAT IT MEASURES. Every object schema in `backend/openapi.snapshot.json` that has a type of the
same name in `types.ts` (an `interface`, or a `type` that is an object literal, a `Partial<…>` of
one or an intersection of those) — or a type named in `MAPPING` below — is laid next to it field
by field, for the fields both sides carry. Per field two things are compared:
  · the KIND: number (integer included), string (enums, dates and literals included), boolean,
    array, object (a `$ref` to an object schema, `Record<…>`, an inline `{…}`, another interface);
  · whether it may be NULL: `anyOf` with `{"type": "null"}` on the server, `| null` in
    `types.ts` (an alias is followed to what it stands for). A `?` is not a null: it says the
    field may be absent, and a response carries every field.
Each difference counts once — a field can carry two, a kind and a null — in both directions: a
null the client does not expect is a crash or a `?? 0`; a null the client allows that the server
never sends is a branch no reader reaches, and on a request type it is a value the server refuses.

The floor is EXACT, the name gate's shape: above it is a new difference (red, with the schema,
the type and the field); below it is good news and still red, because a floor left stale is a
gate that has stopped measuring (ADR-0008's rule for coverage floors). Lower FLOOR to the printed
number in the same commit that closed the differences.

A TYPE NAMED DIFFERENTLY goes in `MAPPING` (schema name → `types.ts` name); without that it is
outside the check, and every schema outside it is printed by name on every run, so the
boundary is read, not assumed.

NOT COVERED, printed on every run: a field only one side carries (the name gate's question); the
kind of an array's items and of a nested object's fields; the values of an enum or a literal
union; `unknown`/`any` and a server field with no type, which have no kind to compare; a type
that lives outside `types.ts`; and a null the server writes under a field its schema calls
non-null (a `None` or a NaN under `float`) while `types.ts` agrees with the schema — both
sides then say the same wrong thing, which is how `DailySpendDay.total` stood until #1708.

Measured on 29 September 2026: 102 differences over 235 schemas laid side by side, 41 of them
through MAPPING. Every one is a null on one side only, none a kind: 95 are a null a request
schema (`…Update`, `…Create`, `…Request`) accepts and the client never sends, 7 a null
`types.ts` allows that the schema does not have — and three of those are the server's own
doing (`InsightsCashflowPoint` holds NaN for a withheld month, which is written as `null`
under a `float` field), so a difference names a pair to reconcile, not which side is wrong.

Runs standalone (stdlib only):
    python3 scripts/check_published_field_shapes.py            # the gate
    python3 scripts/check_published_field_shapes.py --list     # every difference, by schema
"""

from __future__ import annotations

import json
import re
import sys
import textwrap
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = REPO_ROOT / "backend" / "openapi.snapshot.json"
TYPES = REPO_ROOT / "frontend" / "src" / "lib" / "types.ts"

#: The exact number of field differences. Only ever lower it, in the commit that closes them.
FLOOR = 89

#: A schema whose `types.ts` type carries another name: schema name → type name. Each pair is one
#: whose fields match name for name (a few differ by a field only one side carries) and whose
#: type is what `lib/api.ts` reads that schema's route as, or what the type's comment names. A
#: pair whose schema or type is gone is red: a stale line here would drop a type unseen.
MAPPING: dict[str, str] = {
    "AccountBalanceAdjustmentRead": "AccountBalanceAdjustment",
    "AccountMovementRead": "AccountMovement",
    "ActivityEventRead": "ActivityEvent",
    "ActivityOutcomeRead": "ActivityOutcome",
    "ActivityRunningRead": "ActivityRunning",
    "Alert": "DashboardAlert",
    "AspspListRead": "AspspList",
    "AttachmentRead": "TransactionAttachment",
    "BalanceCorrectionRead": "BalanceCorrection",
    "BankSessionRead": "BankSession",
    "BudgetEnvelopeRead": "BudgetEnvelopeItem",
    "ConnectRead": "ConnectStart",
    "CryptoWalletRead": "CryptoWallet",
    "EnvelopeMovementRead": "EnvelopeMovement",
    "EnvelopeTrendMonthRead": "EnvelopeTrendMonth",
    "HiddenEnvelopeRead": "HiddenEnvelope",
    "InsightsSlopeShare": "InsightsYearsSlopeShare",
    "InvestmentRead": "Investment",
    "InvestmentSnapshotRead": "InvestmentSnapshot",
    "LinkedAccountRead": "LinkedAccount",
    "ManualAssetRead": "ManualAsset",
    "ManualAssetValuationRead": "ManualAssetValuation",
    "MilestoneRead": "NetWorthMilestone",
    "NotificationChannelPatch": "NotificationChannelUpdate",
    "PlannedChargeRead": "PlannedCharge",
    "ReportArchiveRead": "ReportArchive",
    "ReportSubscriptionCreate": "ReportSubscriptionCreatePayload",
    "ReportSubscriptionDispatchRead": "ReportSubscriptionDispatchRecord",
    "ReportSubscriptionRead": "ReportSubscriptionRecord",
    "ReportSubscriptionUpdate": "ReportSubscriptionUpdatePayload",
    "ReportTemplateCreate": "ReportTemplateCreatePayload",
    "ReportTemplateRead": "ReportTemplateRecord",
    "ReportTemplateUpdate": "ReportTemplateUpdatePayload",
    "ReportTemplateVersionRead": "ReportTemplateVersionRecord",
    "SalaryPeriodPoint": "SalaryPeriod",
    "SessionsListRead": "BankSessionsList",
    "SubscriptionProfileRead": "SubscriptionProfile",
    "SystemConfigRead": "SystemConfig",
    "TransactionSubscriptionProfileRead": "TransactionSubscriptionProfile",
    "TransferCandidateRead": "TransferCandidate",
    "UnclosedMonthRead": "UnclosedMonth",
}

KINDS = ("number", "string", "boolean", "array", "object")
_UNKNOWN = "unknown"

_INTERFACE = re.compile(
    r"^(?:export\s+)?interface\s+([A-Za-z_]\w*)\s*(?:<[^>{]*>)?\s*(?:extends\s+([^{]+?))?\s*\{",
    re.MULTILINE,
)
_ALIAS = re.compile(r"^(?:export\s+)?type\s+([A-Za-z_]\w*)\s*(?:<[^>=]*>)?\s*=", re.MULTILINE)
_MEMBER = re.compile(r"^(?:readonly\s+)?([A-Za-z_$][\w$]*)\s*(\?)?\s*:\s*(.+)$", re.DOTALL)
_WRAPPER = re.compile(r"^(Partial|Required|Readonly)<(.+)>$", re.DOTALL)
_OBJECT_GENERIC = re.compile(r"^(Record|Pick|Omit|Map)<")
_NUMBER_LITERAL = re.compile(r"^-?\d")
_OPEN, _CLOSE = "{[(<", "}])>"


# ── types.ts ────────────────────────────────────────────────────────────────


def _strip_comments(src: str) -> str:
    """The source with `//` and `/* */` comments blanked; string literals are kept as they are."""
    out: list[str] = []
    i, n = 0, len(src)
    while i < n:
        ch = src[i]
        if ch in "\"'`":
            j = i + 1
            while j < n and src[j] != ch:
                j += 2 if src[j] == "\\" else 1
            out.append(src[i : j + 1])
            i = j + 1
        elif src.startswith("//", i):
            j = src.find("\n", i)
            i = n if j < 0 else j
        elif src.startswith("/*", i):
            j = src.find("*/", i + 2)
            i = n if j < 0 else j + 2
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _split_top(expr: str, sep: str) -> list[str]:
    """`expr` split on `sep` where no bracket, brace, paren, angle or string is open."""
    parts: list[str] = []
    depth, start, i, n = 0, 0, 0, len(expr)
    while i < n:
        ch = expr[i]
        if ch in "\"'`":
            j = i + 1
            while j < n and expr[j] != ch:
                j += 2 if expr[j] == "\\" else 1
            i = j + 1
            continue
        if expr.startswith("=>", i):
            i += 2
            continue
        if ch in _OPEN:
            depth += 1
        elif ch in _CLOSE:
            depth -= 1
        elif ch == sep and depth == 0:
            parts.append(expr[start:i])
            start = i + 1
        i += 1
    parts.append(expr[start:])
    return parts


def _block_end(src: str, open_at: int) -> int:
    """The index of the brace that closes the one at `open_at`."""
    depth = 0
    for i in range(open_at, len(src)):
        if src[i] == "{":
            depth += 1
        elif src[i] == "}":
            depth -= 1
            if depth == 0:
                return i
    return len(src) - 1


def _members(body: str) -> dict[str, str]:
    """Field name → type expression, for the members of an object type's body."""
    fields: dict[str, str] = {}
    for raw in _split_top(body, ";"):
        for piece in _split_top(raw, ","):
            m = _MEMBER.match(piece.strip())
            if m:
                fields[m.group(1)] = " ".join(m.group(3).split())
    return fields


class TypesFile:
    """The interfaces and type aliases `types.ts` declares, read without a TypeScript compiler."""

    def __init__(self, source: str) -> None:
        src = _strip_comments(source)
        self.interfaces: dict[str, tuple[list[str], dict[str, str]]] = {}
        self.aliases: dict[str, str] = {}
        for m in _INTERFACE.finditer(src):
            open_at = m.end() - 1
            bases = [b.strip() for b in _split_top(m.group(2) or "", ",") if b.strip()]
            self.interfaces[m.group(1)] = (bases, _members(src[open_at + 1 : _block_end(src, open_at)]))
        for m in _ALIAS.finditer(src):
            rest = src[m.end() :]
            self.aliases[m.group(1)] = " ".join(_split_top(rest, ";")[0].split())

    def fields(self, name: str, seen: frozenset[str] = frozenset()) -> dict[str, str] | None:
        """The fields of a type by name, bases included; None when it is not an object shape."""
        if name in seen:
            return None
        seen = seen | {name}
        if name in self.interfaces:
            bases, own = self.interfaces[name]
            merged: dict[str, str] = {}
            for base in bases:
                merged.update(self._expr_fields(base, seen) or {})
            merged.update(own)
            return merged
        if name in self.aliases:
            return self._expr_fields(self.aliases[name], seen)
        return None

    def _expr_fields(self, expr: str, seen: frozenset[str]) -> dict[str, str] | None:
        expr = expr.strip()
        if len(_split_top(expr, "|")) > 1:
            return None
        parts = _split_top(expr, "&")
        if len(parts) > 1:
            merged: dict[str, str] = {}
            for part in parts:
                got = self._expr_fields(part, seen)
                if got is None:
                    return None
                merged.update(got)
            return merged
        if expr.startswith("{") and expr.endswith("}"):
            return _members(expr[1:-1])
        wrapped = _WRAPPER.match(expr)
        if wrapped:
            return self._expr_fields(wrapped.group(2), seen)
        if re.fullmatch(r"[A-Za-z_]\w*", expr):
            return self.fields(expr, seen)
        return None

    def kinds(self, expr: str, seen: frozenset[str] = frozenset()) -> tuple[set[str], bool]:
        """The kinds a type expression can take, and whether it may be null."""
        kinds: set[str] = set()
        nullable = False
        for part in (p.strip() for p in _split_top(expr.strip(), "|")):
            if not part:
                continue
            if len(_split_top(part, "&")) > 1:
                sub = [self.kinds(p, seen)[0] for p in _split_top(part, "&")]
                kinds.add("object" if all(k == {"object"} for k in sub) else _UNKNOWN)
            elif part.endswith("[]") or part.startswith(("Array<", "ReadonlyArray<", "[")):
                kinds.add("array")
            elif part.startswith("(") and part.endswith(")"):
                inner_kinds, inner_null = self.kinds(part[1:-1], seen)
                kinds |= inner_kinds
                nullable = nullable or inner_null
            elif part == "null":
                nullable = True
            elif part in ("undefined", "void", "never"):
                continue
            elif part == "number" or _NUMBER_LITERAL.match(part):
                kinds.add("number")
            elif part == "string" or part[0] in "\"'`":
                kinds.add("string")
            elif part in ("boolean", "true", "false"):
                kinds.add("boolean")
            elif (
                part.startswith("{") or part == "object"
                or _OBJECT_GENERIC.match(part) or _WRAPPER.match(part)
            ):
                kinds.add("object")
            elif part in self.aliases and part not in seen:
                alias_kinds, alias_null = self.kinds(self.aliases[part], seen | {part})
                kinds |= alias_kinds
                nullable = nullable or alias_null
            elif part in self.interfaces:
                kinds.add("object")
            else:
                kinds.add(_UNKNOWN)
        return kinds, nullable


# ── the snapshot ────────────────────────────────────────────────────────────


def schema_kinds(prop: dict, schemas: dict, seen: frozenset[str] = frozenset()) -> tuple[set[str], bool]:
    """The kinds an OpenAPI property can take, and whether it may be null."""
    kinds: set[str] = set()
    nullable = False
    ref = prop.get("$ref")
    if isinstance(ref, str):
        name = ref.rsplit("/", 1)[-1]
        target = schemas.get(name) or {}
        if "properties" in target or target.get("type") == "object":
            return {"object"}, False
        if name in seen:
            return {_UNKNOWN}, False
        return schema_kinds(target, schemas, seen | {name})
    for key in ("anyOf", "oneOf", "allOf"):
        for option in prop.get(key) or []:
            got, null = schema_kinds(option, schemas, seen)
            kinds |= got
            nullable = nullable or null
    types = prop.get("type")
    for t in types if isinstance(types, list) else [types] if types else []:
        if t == "null":
            nullable = True
        elif t in ("integer", "number"):
            kinds.add("number")
        elif t in KINDS:
            kinds.add(t)
    if not types and "const" in prop:
        kinds.add(_kind_of_value(prop["const"]))
    if not types and "enum" in prop:
        for value in prop["enum"]:
            if value is None:
                nullable = True
            else:
                kinds.add(_kind_of_value(value))
    if not kinds and not nullable:
        kinds.add(_UNKNOWN)
    return kinds, nullable


def _kind_of_value(value: object) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, (int, float)):
        return "number"
    if isinstance(value, str):
        return "string"
    return "array" if isinstance(value, list) else "object"


# ── the comparison ──────────────────────────────────────────────────────────


def _say(kinds: set[str]) -> str:
    return " | ".join(sorted(kinds)) or "null"


def compare(snapshot: dict, types_source: str) -> dict:
    """Lay each matched schema beside its type. Returns the differences and the boundary."""
    schemas = snapshot.get("components", {}).get("schemas", {})
    ts = TypesFile(types_source)
    differences: list[tuple[str, str, str, str]] = []
    compared: list[str] = []
    no_type: list[str] = []
    not_object: list[str] = []
    one_side = 0
    unknown = 0
    stale = sorted(
        f"{schema} -> {type_name}" for schema, type_name in MAPPING.items()
        if schema not in schemas or (type_name not in ts.interfaces and type_name not in ts.aliases)
    )
    for schema in sorted(schemas):
        properties = (schemas[schema] or {}).get("properties")
        type_name = MAPPING.get(schema, schema)
        if type_name not in ts.interfaces and type_name not in ts.aliases:
            no_type.append(schema)
            continue
        fields = ts.fields(type_name)
        if properties is None or fields is None:
            not_object.append(schema)
            continue
        compared.append(schema)
        one_side += len(set(properties) ^ set(fields))
        for field, prop in properties.items():
            if field not in fields:
                continue
            server_kinds, server_null = schema_kinds(prop, schemas)
            client_kinds, client_null = ts.kinds(fields[field])
            if _UNKNOWN in server_kinds or _UNKNOWN in client_kinds:
                unknown += 1
            elif server_kinds != client_kinds:
                differences.append((schema, type_name, field,
                                    f"kind: the schema says {_say(server_kinds)}, "
                                    f"types.ts says {_say(client_kinds)}"))
            if server_null and not client_null:
                differences.append((schema, type_name, field,
                                    "null: the schema allows null, types.ts does not"))
            elif client_null and not server_null:
                differences.append((schema, type_name, field,
                                    "null: types.ts allows null, the schema does not"))
    return {
        "differences": differences,
        "compared": compared,
        "no_type": no_type,
        "not_object": not_object,
        "one_side": one_side,
        "unknown": unknown,
        "stale": stale,
    }


def _wrapped(label: str, names: list[str]) -> str:
    return textwrap.fill(", ".join(names) or "none", width=100,
                         initial_indent=f"  {label}: ", subsequent_indent="    ")


def main(argv: list[str]) -> int:
    snapshot = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    result = compare(snapshot, TYPES.read_text(encoding="utf-8"))
    differences = result["differences"]
    count = len(differences)

    print(
        f"[field-shapes] {count} difference(s) in kind or null between "
        f"backend/openapi.snapshot.json and frontend/src/lib/types.ts, over "
        f"{len(result['compared'])} schema(s) laid side by side "
        f"({len(MAPPING)} of them through MAPPING)."
    )
    print(f"[field-shapes] OUTSIDE THE CHECK — {len(result['no_type'])} schema(s) with no type of "
          f"that name in types.ts and none in MAPPING, {len(result['not_object'])} whose type "
          "there is not an object shape:")
    print(_wrapped("no type", result["no_type"]))
    print(_wrapped("not an object shape", result["not_object"]))
    print(f"[field-shapes] NOT COVERED: {result['one_side']} field(s) only one side carries (the "
          f"name gate's question); {result['unknown']} field(s) with no kind to compare "
          "(`unknown`, `any`, an untyped server field); array items and nested fields; enum and "
          "literal values; types outside types.ts; a null the server writes under a field both "
          "sides call non-null.")
    if result["stale"]:
        print(f"\n[field-shapes] FAIL — MAPPING names a schema or a type that is gone: "
              f"{', '.join(result['stale'])}. Point the line at the new name, or delete it.",
              file=sys.stderr)
        return 1
    if "--list" in argv or count != FLOOR:
        for schema, type_name, field, what in differences:
            shown = schema if schema == type_name else f"{schema} (types.ts {type_name})"
            print(f"  {shown}.{field} — {what}")
    if count > FLOOR:
        print(f"\n[field-shapes] FAIL — {count} is {count - FLOOR} more than the floor of {FLOOR}. "
              "A field typed one way on the server and another in types.ts is a value the "
              "client reads as something it is not: make types.ts say what the schema says, or "
              "change the schema.", file=sys.stderr)
        return 1
    if count < FLOOR:
        print(f"\n[field-shapes] FAIL — {count} is {FLOOR - count} FEWER than the floor of {FLOOR}: "
              "good news and still red. Lower FLOOR in scripts/check_published_field_shapes.py to "
              f"{count} in this commit, so the floor keeps measuring.", file=sys.stderr)
        return 1
    print(f"[field-shapes] at the floor of {FLOOR}.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
