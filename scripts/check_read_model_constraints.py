#!/usr/bin/env python3
"""Fail when a response model constrains a value the database can already hold.

A `ge`/`le`/`max_length` or finite-number bound on a read model is validated against rows
that are ALREADY stored, so one row that violates it makes FastAPI's response validation
raise — and the whole list endpoint 500s, for every request, until the database is edited by
hand. Bounds belong on the `…Create`/`…Update` schemas; the read model reports what is
stored (see docs/rules/config-and-conventions.md).

Checks every Pydantic model with `from_attributes=True` that maps to an ORM class:

  A. a `max_length` shorter than (or absent from) the column it reads
  B. a required field over a nullable column
  C. a numeric bound on a column that has no equivalent DB constraint

`Literal` fields are reported separately as a warning, not a failure: their write schemas
reject a stray value, so only a hand-edited or restored DB can produce one.

A gate that measures nothing must not pass (#1027). The schema→ORM link is a name heuristic,
and on 12 September 2026 it silently skipped two real read models over real tables
(`AttachmentRead`, `MilestoneRead`) while printing "OK (18 read models checked)" — which, in a
green preflight, nobody sees. So: a `from_attributes` model the heuristic cannot place is a
FAILURE unless it is named in `EXPLICIT_ORM` (with the table it reads) or in `NOT_A_TABLE`
(with the reason it reads no table), and the number of models actually checked has a floor
that only ever goes up.

Run from the repo root; exits non-zero on a finding.
"""
from __future__ import annotations

import pathlib
import sys
import typing

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "backend"))

# Fields deliberately exempt: "table.column" that a read model may constrain because no
# write path can produce a violating value. Add an entry only with a reason.
ALLOWLIST: dict[str, str] = {}

# Read models whose name does not spell their table: schema class → ORM class name (lowercase,
# as `Base.registry` knows it). The heuristic strips one suffix and tries singular/plural; these
# three read a table under another name and were unmeasured until they were listed here.
EXPLICIT_ORM: dict[str, str] = {
    "AttachmentRead": "transactionattachment",
    "MilestoneRead": "networthmilestone",
    "ApiKeyCreated": "apikey",  # `ApiKeyRead` plus the plaintext key, built from the same row
}

# `from_attributes=True` models that read NO table — a computed point, never a stored row — with
# the reason. Anything unplaced that is in neither list fails the gate, so a new read model is
# either measured or explained.
NOT_A_TABLE: dict[str, str] = {
    "AccountBalanceTrendPoint": "one point of a computed daily balance series; no row behind it",
    "BankImportStatementTotals": "a statement header's totals beside the rows read from the file; a parse, not a row",
    "BankImportTotalsMiss": "one stated figure the rows read miss, and by how much; a parse, not a row",
    "BankImportScanReport": "what OCR could not give from a statement it read (#1644); a parse, not a row",
    "BankImportDateReading": "how a CSV's dates were read and what decided it (#1831); a parse, not a row",
}

# Ratchet: the number of read models this gate actually checked on the last run that raised it.
# Measured 2026-09-19: 19 by the heuristic + 3 via EXPLICIT_ORM. Raise it when a read model is
# added; never lower it to make a run pass — fewer checked means the link broke somewhere.
# 22 -> 21 on 30 September 2026 (#1560): AccountSummary, a read model nothing returned, was deleted
# as dead code; the link did not break, the model is gone.
# 21 -> 19 on 2 October 2026 (#1392): ScenarioRead and ScenarioEventRead went with scenario planning,
# the owner's decision; their schema module is deleted, so the models are gone, not unlinked.
CHECKED_FLOOR = 19


def main() -> int:
    import importlib
    import pkgutil

    from pydantic import BaseModel
    from pydantic_core import PydanticUndefined
    from sqlalchemy import String

    import app.models
    import app.schemas
    from app.models.base import Base

    for package in (app.models, app.schemas):
        for module in pkgutil.iter_modules(package.__path__):
            importlib.import_module(f"{package.__name__}.{module.name}")

    orm_by_name = {
        mapper.class_.__name__.lower(): mapper for mapper in Base.registry.mappers
    }

    def bound_mapper(schema_name: str):
        if schema_name in EXPLICIT_ORM:
            return orm_by_name[EXPLICIT_ORM[schema_name]]
        name = schema_name.lower()
        for suffix in ("read", "detail", "out", "response", "item", "summary"):
            if name.endswith(suffix):
                name = name[: -len(suffix)]
                break
        for candidate in (name, name.rstrip("s"), name + "s"):
            if candidate in orm_by_name:
                return orm_by_name[candidate]
        return None

    def constraint(field, kind):
        for meta in field.metadata:
            value = getattr(meta, kind, None)
            if value is not None:
                return value
        return None

    failures: list[str] = []
    warnings: list[str] = []
    checked = 0
    seen: set[str] = set()

    for module_name, module in list(sys.modules.items()):
        if not module_name.startswith("app.schemas."):
            continue
        for attr in vars(module).values():
            if not (isinstance(attr, type) and issubclass(attr, BaseModel)):
                continue
            if not attr.model_config.get("from_attributes"):
                continue
            if attr.__name__ in seen:
                continue  # re-exported through another schemas module
            seen.add(attr.__name__)
            mapper = bound_mapper(attr.__name__)
            if mapper is None:
                if attr.__name__ not in NOT_A_TABLE:
                    failures.append(
                        f"{attr.__name__}: from_attributes=True but no ORM class matches its "
                        f"name — add it to EXPLICIT_ORM (with its table) or NOT_A_TABLE (with "
                        f"the reason), so the gate measures it or says why not"
                    )
                continue
            checked += 1
            columns = {column.key: column for column in mapper.columns}
            for field_name, field in attr.model_fields.items():
                column = columns.get(field_name)
                if column is None:
                    continue
                where = f"{mapper.class_.__tablename__}.{field_name}"
                if where in ALLOWLIST:
                    continue
                annotation = field.annotation
                optional = type(None) in typing.get_args(annotation)
                length = (
                    getattr(column.type, "length", None)
                    if isinstance(column.type, String)
                    else None
                )

                max_length = constraint(field, "max_length")
                if max_length is not None and (length is None or length > max_length):
                    failures.append(
                        f"{attr.__name__}.{field_name}: max_length={max_length} but "
                        f"{where} is {type(column.type).__name__}({length}) — a wider stored "
                        f"value 500s the whole endpoint"
                    )

                required = field.is_required() or (
                    field.default is PydanticUndefined and field.default_factory is None
                )
                if required and not optional and column.nullable:
                    failures.append(
                        f"{attr.__name__}.{field_name}: required, but {where} is nullable — "
                        f"a NULL row 500s the whole endpoint"
                    )

                db_constraints = " ".join(
                    str(c.sqltext) for c in getattr(mapper.local_table, "constraints", [])
                    if hasattr(c, "sqltext")
                )
                for kind in ("ge", "gt", "le", "lt"):
                    bound = constraint(field, kind)
                    if bound is not None and field_name not in db_constraints:
                        failures.append(
                            f"{attr.__name__}.{field_name}: {kind}={bound} on a read model, "
                            f"but nothing stops {where} from holding a violating value — "
                            f"put the bound on the write schema instead"
                        )

                literals: list[object] = []
                if typing.get_origin(annotation) is typing.Literal:
                    literals = list(typing.get_args(annotation))
                else:
                    for arg in typing.get_args(annotation):
                        if typing.get_origin(arg) is typing.Literal:
                            literals = list(typing.get_args(arg))
                if (
                    literals
                    and type(column.type).__name__ in ("String", "Text")
                    and field_name not in db_constraints
                ):
                        warnings.append(
                            f"{attr.__name__}.{field_name}: Literal over a free-text column "
                            f"({where}) with no CHECK constraint"
                        )

    for warning in warnings:
        print(f"  warn: {warning}")
    if checked < CHECKED_FLOOR:
        failures.append(
            f"only {checked} read models were checked, below the floor of {CHECKED_FLOOR} — "
            f"the schema→ORM link lost models; a gate that measures nothing must not pass"
        )
    stale = sorted(name for name in (*EXPLICIT_ORM, *NOT_A_TABLE) if name not in seen)
    if stale:
        failures.append(
            "named in EXPLICIT_ORM/NOT_A_TABLE but no such from_attributes model exists: "
            + ", ".join(stale)
        )
    if failures:
        print(f"\nread-model constraint check FAILED ({len(failures)} finding(s)):")
        for failure in failures:
            print(f"  - {failure}")
        print(
            "\nMove the bound to the …Create/…Update schema and re-declare the field "
            "unconstrained on the …Read model."
        )
        return 1
    print(
        f"read-model constraints OK ({checked} read models checked, "
        f"{len(warnings)} warning(s))"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
