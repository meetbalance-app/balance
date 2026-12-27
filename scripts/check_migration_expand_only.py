#!/usr/bin/env python3
"""Enforce **expand-only** Alembic migrations so a code-only deploy rollback is always safe.

Balance's deploy (`scripts/apply_update.sh`) rolls the *code* back to the previous commit on a
failed smoke check but leaves the *schema* at head. If a deploy shipped a **contracting**
migration (drop/rename a column or table, add NOT NULL, add a unique constraint, narrow a type) in
the same step as the code that stopped using it, a code-only rollback leaves **old code vs new
schema** and breaks.

The fix is a discipline, not a runtime restore: a migration must be **expand-only** (additive)
unless the change was split across two deploys — first ship the code that stops using the column,
then, in a *later* deploy, contract. To take a contraction consciously, mark the offending line:

    op.drop_column("accounts", "legacy_flag")  # balance:allow-contract readers removed in v0.4.0

A MARKER COUNTS ONLY BESIDE A FLOOR (#1933). An update fetches `main`, so an installation can jump
from before the release that removed the readers straight to the contraction, with those readers as
its rollback target. The marker is accepted only in a revision that defines ``upgrade_floor``, one of
its ancestors through ``down_revision``, and ``upgrade_floor_refusal``: ``backend/alembic/env.py``
refuses such a jump with them before the run's first migration (see ``0e946cf7605d``).

The scanner reads each migration's ``upgrade()`` and every module-level function it uses, however
far down (a ``drop_*`` in ``downgrade()`` is normal and ignored). SQL is followed from
``execute``, ``exec_driver_sql``, ``text()`` and ``DDL()`` through names, f-strings, ``%``,
``.format`` and ``.replace`` with their arguments, concatenation, loops and the helpers that build
it; SQL it cannot follow to a string is refused unless marked, and so is a part of an f-string,
``.format`` or ``%`` it cannot follow, unless it stands where a name or a value goes. Revisions
that predate the rule are grandfathered in GRANDFATHERED below. Stdlib only, so it runs in the
release preflight and in pytest. Exit non-zero on any violation.

Usage:
  python3 scripts/check_migration_expand_only.py           # check
  python3 scripts/check_migration_expand_only.py --list     # list every upgrade-contraction found
"""

from __future__ import annotations

import ast
import re
import string
import sys
import warnings
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
VERSIONS_DIR = REPO_ROOT / "backend" / "alembic" / "versions"

ALLOW_MARKER = "balance:allow-contract"

# Contracting Alembic ops called on `op` or a batch `batch_op` inside upgrade(). A unique
# constraint refuses a row the previous code may still write (#1732), and so do a check
# constraint and a foreign key (#1784).
_CONTRACTING_ATTRS = frozenset(
    {
        "drop_column",
        "drop_table",
        "drop_constraint",
        "rename_table",
        "create_unique_constraint",
        "create_check_constraint",
        "create_foreign_key",
    }
)

# A destructive verb in raw SQL, wherever it sits: mid-line, at the start of the string, or after a
# newline (#1732 — it had to follow a space, so a statement that began with DROP passed). A unique
# index refuses a row as its Alembic form does (#1933).
_DESTRUCTIVE_SQL = re.compile(
    r"\bDROP\s+(?:COLUMN|TABLE|CONSTRAINT|VIEW)\b|\bRENAME\b|\bCREATE\s+UNIQUE\s+INDEX\b", re.IGNORECASE
)
# A trigger that refuses a write (or drops it without a word) refuses the previous code's rows the
# way a check constraint does (#1995); a trigger that only keeps a twin in step does not.
_REFUSING_TRIGGER = re.compile(
    r"\bCREATE\s+(?:TEMP(?:ORARY)?\s+)?TRIGGER\b.*?\bRAISE\s*\(\s*(?:ABORT|FAIL|ROLLBACK|IGNORE)\b",
    re.IGNORECASE | re.DOTALL,
)
# The same contractions spelled through SQLAlchemy's own objects rather than `op` (#1995): a table
# dropped with `Table(...).drop(bind)`, a unique index created with `Index(..., unique=True)
# .create(bind)`, and a constraint a batch recreate adds through `table_args`.
_REFUSING_CONSTRAINTS = frozenset({"UniqueConstraint", "CheckConstraint", "ForeignKeyConstraint"})
# A NOT NULL column added to an existing table with no DEFAULT refuses the previous code's inserts;
# NOT NULL in a new table or in `IS NOT NULL` does not (#1933).
_ADDS_TO_A_TABLE = re.compile(r"^\s*ALTER\s+TABLE\b.*\bADD\b", re.IGNORECASE | re.DOTALL)
_NOT_NULL = re.compile(r"\bNOT\s+NULL\b", re.IGNORECASE)
_DEFAULT = re.compile(r"\bDEFAULT\b", re.IGNORECASE)

# The calls whose first argument (or the keyword that names it) is SQL text, those of them that
# make a statement of it, and the TextClause methods that hand it on.
_TEXT_SINKS = frozenset({"text", "DDL"})
_SQL_SINKS = _TEXT_SINKS | {"execute", "exec_driver_sql"}
_SQL_KEYWORDS = ("sqltext", "text", "statement")
_PASSES_SQL_ON = frozenset({"bindparams", "columns", "execution_options"})
# Methods whose result is read through their receiver: string methods, a TextClause's, a dict's.
_READ_THROUGH = _PASSES_SQL_ON | {"strip", "lstrip", "rstrip", "upper", "lower", "values", "items"}
# A part of an f-string, `.format` or `%` the gate cannot follow stands as a character of its own
# from the private-use range, which neither `\s` nor `\w` matches; alternatives of one value are kept
# apart by a NUL, so two of them never read as one statement.
_FIRST_HOLE, _LAST_HOLE = 0xE000, 0xF8FF
_HOLE = re.compile(f"[{chr(_FIRST_HOLE)}-{chr(_LAST_HOLE)}]")
_APART = "\x00"
# Such a part is read as a name or a value only where one stands: inside a quoted literal, joined to
# a word, after an operator or an opening bracket, or after a keyword that names one. Anywhere else,
# at a statement's start or after a table's name, it could be the verb or the clause (#1933), and so
# could one that ends an ALTER TABLE right after TABLE or COLUMN: the clause, or a NOT NULL column.
_NAME_BEFORE = re.compile(
    rf"(?:[\w.\"`\[{chr(_FIRST_HOLE)}-{chr(_LAST_HOLE)}]|[(,=<>+\-*/|]\s*"
    r"|\b(?:TABLE|COLUMN|INDEX|TRIGGER|VIEW|EXISTS|ON|OF|FROM|INTO|UPDATE|JOIN|SET|WHERE|AND|OR|IN"
    r"|IS|LIKE|BY|SELECT|VALUES|AS|CASE|WHEN|THEN|ELSE|LIMIT|OFFSET|REFERENCES|DEFAULT)\s+)$",
    re.IGNORECASE,
)
_A_DEFINITION_BEFORE = re.compile(r"^\s*ALTER\s+TABLE\s+(?:.*\bCOLUMN\s+)?$", re.IGNORECASE | re.DOTALL)
_PERCENT_FIELD = re.compile(
    r"%(?:\((?P<key>[^)]*)\))?[#0\- +]*(?:\*|\d+)?(?:\.(?:\*|\d+))?[hlL]?(?P<kind>[diouxXeEfFgGcrsa%])"
)
_MOST_ALTERNATIVES = 64
_DEEPEST = 60

_Function = ast.FunctionDef | ast.AsyncFunctionDef

# Revisions that already contained an upgrade-contraction when this rule was adopted (2026-07-15).
# Grandfathered so the rule enforces going FORWARD only; never add new revisions here — use the
# `# balance:allow-contract` marker on the specific line instead (it documents the two-phase intent
# next to the change). Populated by running this script with --list at adoption time.
GRANDFATHERED: frozenset[str] = frozenset(
    {
        "023",                       # 023_fix_crypto_timestamp_defaults — 4× alter nullable=False
        "038_receipt_ocr_pipeline",  # 038 — nullable=False + 2× drop_column
        "07e9ac1f0624",              # 20260624 drop_merchant_logo_columns — 4× drop_column
        "f360e5fa75c5",              # 20260625 report_subscriptions — drop_constraint (recreated)
        # Predates the rule as well; its contraction became visible when the unique constraint
        # was added to the contracting ops (#1732).
        "a1b2c3d4e5f6",              # 20260615 prune_categorization_decisions — create_unique_constraint
        # Already released when a check constraint, a foreign key and a unique index were added to
        # the contracting ops (#1784). A marker would mean editing a shipped migration, so these are
        # listed here instead; a NEW revision still takes the marker.
        "037_feedback_quarantine_and_user_locks",  # 037 — create_check_constraint
        "044_subscription_profile_start_date",     # 044 — create_check_constraint
        "d5c9a2f71e84",              # 20260908 envelope_targets_and_note — create_check_constraint
        "c8e2d4a91f36",              # 20260909 order_and_weekly_refill — create_check_constraint
        "d4b7c0e2591a",              # 20260910 snooze_a_target — create_check_constraint
        "a9c1e7f30d2b",              # 20260912 archive_prints — create_foreign_key + create_check_constraint
        "e7a1c0d4b9f2",              # 20260905 source_line_hash — create_index(unique=True)
        # Marked, and released before a marker needed an upgrade floor (#1933); a floor added now
        # would edit a shipped migration.
        "waitlist_drop_user_agent",  # 20260717 waitlist_drop_user_agent — marked drop_column
    }
)


def _module_value(tree: ast.Module, name: str) -> ast.expr | None:
    """The value a module-level assignment (plain or annotated) gives `name`, or None."""
    for node in tree.body:
        targets: list[ast.expr] = []
        value: ast.expr | None = None
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign):
            targets, value = ([node.target] if node.target else []), node.value
        if value is not None and any(isinstance(target, ast.Name) and target.id == name for target in targets):
            return value
    return None


def _module_string(tree: ast.Module, name: str) -> str | None:
    value = _module_value(tree, name)
    return value.value if isinstance(value, ast.Constant) and isinstance(value.value, str) else None


def _revision_id(tree: ast.Module, path: Path) -> str:
    """Extract the module-level ``revision`` id (plain or annotated); fall back to filename stem."""
    return _module_string(tree, "revision") or path.stem


def _down_revisions(tree: ast.Module) -> tuple[str, ...]:
    value = _module_value(tree, "down_revision")
    parts = value.elts if isinstance(value, (ast.Tuple, ast.List)) else [value]
    return tuple(p.value for p in parts if isinstance(p, ast.Constant) and isinstance(p.value, str))


def _parse(path: Path) -> tuple[str, ast.Module]:
    src = path.read_text(encoding="utf-8")
    with warnings.catch_warnings():
        # Some legacy migrations contain non-raw regex strings (e.g. "\s"); their SyntaxWarning is
        # pre-existing and unrelated to this check — don't let it pollute the gate output.
        warnings.simplefilter("ignore", SyntaxWarning)
        return src, ast.parse(src, filename=str(path))


def revision_chain(versions_dir: Path) -> dict[str, tuple[str, ...]]:
    """Every revision in `versions_dir` and the revisions it comes down from."""
    chain: dict[str, tuple[str, ...]] = {}
    for path in versions_dir.glob("*.py"):
        if path.name != "__init__.py":
            tree = _parse(path)[1]
            chain[_revision_id(tree, path)] = _down_revisions(tree)
    return chain


def _floor_problem(tree: ast.Module, rev: str, chain: dict[str, tuple[str, ...]]) -> str | None:
    """Why the marker does not count in this revision, or None when its upgrade floor holds."""
    floor = _module_string(tree, "upgrade_floor")
    if floor is None:
        return (
            "the revision defines no upgrade_floor: add upgrade_floor = '<the first revision written "
            "after the code that read it was gone>' and upgrade_floor_refusal"
        )
    if _module_value(tree, "upgrade_floor_refusal") is None:
        return f"upgrade_floor {floor!r} comes without upgrade_floor_refusal, the message the refusal shows"
    ancestors: set[str] = set()
    todo = list(_down_revisions(tree))
    while todo:
        parent = todo.pop()
        if parent not in ancestors:
            ancestors.add(parent)
            todo.extend(chain.get(parent, ()))
    if floor not in ancestors:
        return f"upgrade_floor {floor!r} is not an ancestor of {rev!r} through down_revision"
    return None


def _reached(functions: dict[str, _Function]) -> list[_Function]:
    """`upgrade()` and every module-level function it names, called or passed on, however far down
    (#1933: a contraction in a helper passed unread)."""
    order = ["upgrade"]
    for name in order:
        for node in ast.walk(functions[name]):
            if isinstance(node, ast.Name) and node.id in functions and node.id not in order:
                order.append(node.id)
    return [functions[name] for name in order]


def _line_has_marker(source_lines: list[str], node: ast.AST) -> bool:
    """True if the ALLOW_MARKER appears anywhere on the call's source line range."""
    start = getattr(node, "lineno", 1)
    end = getattr(node, "end_lineno", start) or start
    return any(
        ALLOW_MARKER in source_lines[i - 1]
        for i in range(start, end + 1)
        if 0 < i <= len(source_lines)
    )


def _sql_contraction(sql: str) -> str | None:
    """What a piece of raw SQL contracts, or None."""
    found = _DESTRUCTIVE_SQL.search(sql)
    if found:
        return " ".join(found.group(0).upper().split())
    if _REFUSING_TRIGGER.search(sql):
        return "CREATE TRIGGER … RAISE, which refuses a write"
    for statement in re.split(f"[;{_APART}]", sql):
        if _ADDS_TO_A_TABLE.match(statement) and _NOT_NULL.search(statement) and not _DEFAULT.search(statement):
            return "ADD … NOT NULL without a DEFAULT"
    return None


def _sql_argument(call: ast.Call) -> ast.expr | None:
    """The SQL a call is handed: its first argument, or the keyword that names it."""
    if call.args:
        return call.args[0]
    return next((kw.value for kw in call.keywords if kw.arg in _SQL_KEYWORDS), None)


def _joined(parts: list[list[str]]) -> list[str]:
    """Every concatenation of one alternative per part; past the cap, each side's alternatives
    are kept apart in one string instead."""
    result = [""]
    for options in parts:
        if len(result) * len(options) > _MOST_ALTERNATIVES:
            result, options = [_APART.join(result)], [_APART.join(options)]
        result = [head + tail for head in result for tail in options]
    return result


class _Unreadable(Exception):
    """SQL the gate cannot follow to a string."""


class _Scope:
    """Where a name is looked up: a module-level function (None: the module), and the call that
    entered it when one did, so its parameters read that call's arguments."""

    def __init__(
        self,
        function: _Function | None = None,
        call: ast.Call | None = None,
        caller: _Scope | None = None,
    ) -> None:
        self.function, self.call, self.caller = function, call, caller


class _SqlReader:
    """Follows the SQL a migration hands to `execute`, `exec_driver_sql`, `text()` or `DDL()` to the
    strings it is made of (#1933: SQL in a variable, built in a helper or sent through `exec_driver_sql`
    passed unread). `texts` returns the alternatives a value can hold, or None for a value that is
    no SQL text (a SQLAlchemy statement, a number); what it cannot follow raises `_Unreadable`."""

    def __init__(self, tree: ast.Module, functions: dict[str, _Function]) -> None:
        self.tree = tree
        self.functions = functions
        self.reached = _reached(functions)
        self.sqlalchemy: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                self.sqlalchemy.update(
                    (a.asname or a.name).split(".")[0] for a in node.names if a.name.split(".")[0] == "sqlalchemy"
                )
            elif isinstance(node, ast.ImportFrom) and (node.module or "").split(".")[0] == "sqlalchemy":
                self.sqlalchemy.update(a.asname or a.name for a in node.names)
        self.depth = 0
        self.reading: set[tuple[int, str, int]] = set()
        self.holes: list[str] = []

    def label(self, node: ast.Call, scope: _Scope) -> str | None:
        """A label when `node` hands SQL on that contracts or cannot be read, else None."""
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
        arg = _sql_argument(node) if name in _SQL_SINKS else None
        if arg is None:
            return None
        if name not in _TEXT_SINKS:
            while isinstance(arg, ast.Call) and isinstance(arg.func, ast.Attribute):
                if arg.func.attr not in _PASSES_SQL_ON:
                    break
                arg = arg.func.value
            inner = arg.func if isinstance(arg, ast.Call) else None
            if (isinstance(inner, ast.Attribute) and inner.attr in _TEXT_SINKS) or (
                isinstance(inner, ast.Name) and inner.id in _TEXT_SINKS
            ):
                return None  # judged where text() or DDL() itself is called
        try:
            found = self.texts(arg, scope) or []
            for sql in found:
                what = _sql_contraction(sql)
                if what:
                    return f"{name}(SQL: {what})"
            for sql in found:
                self._judge_holes(sql)
        except _Unreadable as gap:
            return f"{name}(SQL the gate cannot read: {gap})"
        return None

    def _judge_holes(self, sql: str) -> None:
        """Raise `_Unreadable` when the parts the gate could not follow leave no SQL of its own, or
        one of them stands where a statement or a clause would go (#1933: `f"{SQL}"` passed)."""
        holes = list(_HOLE.finditer(sql))
        if holes and not re.search("[A-Za-z]", _HOLE.sub("", sql)):
            raise _Unreadable(f"`{self.holes[ord(holes[0].group()) - _FIRST_HOLE]}` is all the SQL there is")
        for hole in holes:
            before = sql[: hole.start()].rsplit(_APART, 1)[-1]
            statement = re.split(f"[;{_APART}]", sql[: hole.start()])[-1]
            rest = re.split(f"[;{_APART}]", sql[hole.end() :], maxsplit=1)[0]
            if before.count("'") % 2 == 0 and (
                not _NAME_BEFORE.search(before) or (_A_DEFINITION_BEFORE.match(statement) and not rest.strip())
            ):
                source = self.holes[ord(hole.group()) - _FIRST_HOLE]
                raise _Unreadable(f"`{source}` stands where a statement or a clause would go")

    def texts(self, node: ast.expr, scope: _Scope) -> list[str] | None:
        self.depth += 1
        try:
            if self.depth > _DEEPEST:
                raise _Unreadable(f"`{ast.unparse(node)}` is built too deep to follow")
            return self._texts(node, scope)
        finally:
            self.depth -= 1

    def _texts(self, node: ast.expr, scope: _Scope) -> list[str] | None:
        if isinstance(node, ast.Constant):
            return [node.value] if isinstance(node.value, str) else None
        if isinstance(node, ast.JoinedStr):
            return _joined([
                self._filled(part.value, ast.unparse(part.value), scope)
                if isinstance(part, ast.FormattedValue)
                else [str(getattr(part, "value", ""))]
                for part in node.values
            ])
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
            return self._percent(node, scope)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left, right = self.texts(node.left, scope), self.texts(node.right, scope)
            return None if left is None or right is None else _joined([left, right])
        if isinstance(node, ast.IfExp):
            return self._either([node.body, node.orelse], scope)
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            return self._either(node.elts, scope)
        if isinstance(node, ast.Dict):
            return self._either(node.values, scope)
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp)):
            return self.texts(node.elt, scope)
        if isinstance(node, ast.DictComp):
            return self.texts(node.value, scope)
        if isinstance(node, (ast.Subscript, ast.Starred)):
            return self.texts(node.value, scope)
        if isinstance(node, ast.Name):
            return self._name(node.id, scope)
        if isinstance(node, ast.Call):
            return self._call(node, scope)
        raise _Unreadable(f"`{ast.unparse(node)}`")

    def _filled(self, value: ast.expr | None, source: str, scope: _Scope) -> list[str]:
        """What fills a hole of an f-string, `.format` or `%`: the texts of `value`, a number as
        written, or, for a value the gate cannot follow (most often a table or column name), a hole
        character that `_judge_holes` reads where it stands, while the SQL around it is still read."""
        if isinstance(value, ast.Constant) and not isinstance(value.value, str):
            return [str(value.value)]
        try:
            found = self.texts(value, scope) if value is not None else None
        except _Unreadable:
            found = None
        if found:
            return found
        if source not in self.holes:
            self.holes.append(source)
        return [chr(min(_FIRST_HOLE + self.holes.index(source), _LAST_HOLE))]

    def _formatted(self, node: ast.Call, receiver: ast.expr, scope: _Scope) -> list[str] | None:
        """`template.format(…)`, each field filled with the argument it names."""
        templates = self.texts(receiver, scope)
        if templates is None:
            return None
        positional: list[ast.expr] = []
        for arg in node.args:
            if isinstance(arg, ast.Starred):
                break
            positional.append(arg)
        keywords = {kw.arg: kw.value for kw in node.keywords if kw.arg}
        found: list[str] = []
        for template in templates:
            parts: list[list[str]] = []
            auto = 0
            try:
                fields = list(string.Formatter().parse(template))
            except ValueError as error:
                raise _Unreadable(f"`{ast.unparse(node)}`: {error}") from None
            for literal, field, _spec, _conversion in fields:
                parts.append([literal])
                if field is None:
                    continue
                key = re.split(r"[.\[]", field, maxsplit=1)[0]
                if key == "":
                    key, auto = str(auto), auto + 1
                value = positional[int(key)] if key.isdigit() and int(key) < len(positional) else keywords.get(key)
                parts.append(self._filled(value, ast.unparse(value) if value else f"{{{field}}}", scope))
            found.extend(_joined(parts))
        return found

    def _percent(self, node: ast.BinOp, scope: _Scope) -> list[str] | None:
        """`template % values`, each field filled with the value it takes."""
        templates = self.texts(node.left, scope)
        if templates is None:
            return None
        right = node.right
        keyed = (
            {k.value: v for k, v in zip(right.keys, right.values, strict=True) if isinstance(k, ast.Constant)}
            if isinstance(right, ast.Dict)
            else None
        )
        found: list[str] = []
        for template in templates:
            parts: list[list[str]] = []
            at, index = 0, 0
            for field in _PERCENT_FIELD.finditer(template):
                parts.append([template[at : field.start()]])
                at = field.end()
                if field["kind"] == "%":
                    parts.append(["%"])
                    continue
                value: ast.expr | None = right
                if field["key"] is not None and keyed is not None:
                    value = keyed.get(field["key"])
                elif isinstance(right, ast.Tuple):
                    value = right.elts[index] if index < len(right.elts) else None
                    index += 1
                parts.append(self._filled(value, ast.unparse(value) if value else field.group(), scope))
            parts.append([template[at:]])
            found.extend(_joined(parts))
        return found

    def _replaced(self, node: ast.Call, receiver: ast.expr, scope: _Scope) -> list[str] | None:
        """`text.replace(old, new)`; what it puts in is read like the rest."""
        texts = self.texts(receiver, scope)
        if texts is None:
            return None
        if len(node.args) < 2:
            raise _Unreadable(f"`{ast.unparse(node)}`")
        old, new = self.texts(node.args[0], scope), self.texts(node.args[1], scope)
        if not old or not new or len(texts) * len(old) * len(new) > _MOST_ALTERNATIVES:
            raise _Unreadable(f"`{ast.unparse(node)}`")
        return [text.replace(o, n) for text in texts for o in old for n in new]

    def _either(self, nodes: list[ast.expr], scope: _Scope) -> list[str] | None:
        """The alternatives of several values; None only when every one of them is no SQL text."""
        found = [self.texts(node, scope) for node in nodes]
        if found and all(texts is None for texts in found):
            return None
        return [text for texts in found if texts is not None for text in texts]

    def _call(self, node: ast.Call, scope: _Scope) -> list[str] | None:
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else None
        if name in _TEXT_SINKS or name == "dedent":
            sql = _sql_argument(node)
            return self.texts(sql, scope) if sql is not None else None
        if isinstance(func, ast.Attribute) and name == "format":
            return self._formatted(node, func.value, scope)
        if isinstance(func, ast.Attribute) and name == "replace":
            return self._replaced(node, func.value, scope)
        if isinstance(func, ast.Attribute) and name == "join" and node.args:
            items = self.texts(node.args[0], scope) or []
            separator = self.texts(func.value, scope) or [" "]
            return [separator[0].join(items)]
        if isinstance(func, ast.Attribute) and name in _READ_THROUGH:
            return self.texts(func.value, scope)
        if isinstance(func, ast.Name) and name in self.functions:
            function = self.functions[func.id]
            returned = [r.value for r in ast.walk(function) if isinstance(r, ast.Return) and r.value is not None]
            return self._either(returned, _Scope(function, node, scope)) if returned else None
        if self._from_sqlalchemy(func, scope):
            return None
        raise _Unreadable(f"`{ast.unparse(node)}`")

    def _from_sqlalchemy(self, node: ast.expr, scope: _Scope) -> bool:
        """True for a SQLAlchemy statement: a chain rooted in the sqlalchemy module or in a name
        assigned from one (`accounts = sa.table(…)`, then `accounts.update()…`)."""
        while isinstance(node, (ast.Attribute, ast.Call, ast.Subscript)):
            node = node.func if isinstance(node, ast.Call) else node.value
        if not isinstance(node, ast.Name):
            return False
        if node.id in self.sqlalchemy:
            return True
        key = (id(scope.function), node.id, -1)
        if key in self.reading:
            return False
        self.reading.add(key)
        try:
            found = self._assignments(scope.function, node.id) or self._assignments(None, node.id)
            return bool(found) and all(self._from_sqlalchemy(value, scope) for _, value in found)
        finally:
            self.reading.discard(key)

    def _name(self, name: str, scope: _Scope) -> list[str] | None:
        function = scope.function
        if function is not None and name in _parameters(function):
            return self._parameter(function, name, scope)
        found = self._assignments(function, name) if function is not None else []
        where = scope
        if not found:
            found, where = self._assignments(None, name), _Scope()
        if not found:
            if name in self.functions:
                return None
            raise _Unreadable(f"`{name}` is assigned neither in this function nor at module level")
        key = (id(where.function), name, id(where.call))
        if key in self.reading:
            return [""]  # `sql = sql + …`: the name's other assignments carry its text
        self.reading.add(key)
        try:
            alternatives: list[str] = []
            appended: list[str] = []
            statement = False
            for kind, value in found:
                texts = self.texts(value, where)
                if texts is None:
                    statement = True
                else:
                    (appended if kind == "+=" else alternatives).extend(texts)
            if appended:
                alternatives.extend(_joined([alternatives or [""], ["".join(appended)]]))
            return None if statement and not alternatives else alternatives
        finally:
            self.reading.discard(key)

    def _parameter(self, function: _Function, name: str, scope: _Scope) -> list[str] | None:
        """A parameter reads the argument of the call that entered the function, or, read where it
        stands, the argument of every call to it in what `upgrade()` runs."""
        defaults = _defaults(function)
        if scope.call is not None and scope.caller is not None:
            given = _arguments(function, scope.call)
            if name in given:
                return self.texts(given[name], scope.caller)
            if name in defaults:
                return self.texts(defaults[name], _Scope())
            raise _Unreadable(f"`{name}` of {function.name}() is not passed by name or position")
        key = (id(function), name, 0)
        if key in self.reading:
            return [""]
        self.reading.add(key)
        try:
            passed = [
                (argument, _Scope(caller))
                for caller in self.reached
                for node in ast.walk(caller)
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == function.name
                for argument in [_arguments(function, node).get(name, defaults.get(name))]
                if argument is not None
            ]
            if not passed:
                raise _Unreadable(f"`{name}` of {function.name}(): no call in what upgrade() runs passes it")
            found = [self.texts(argument, where) for argument, where in passed]
            if all(texts is None for texts in found):
                return None
            return [text for texts in found if texts is not None for text in texts]
        finally:
            self.reading.discard(key)

    def _assignments(self, function: _Function | None, name: str) -> list[tuple[str, ast.expr]]:
        """Every value `name` is given in a function (None: at module level): assigned, appended,
        stored under a key, or taken from what a loop or comprehension runs over."""
        if function is not None:
            nodes = list(ast.walk(function))
        else:
            nodes = [
                node
                for statement in self.tree.body
                if not isinstance(statement, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
                for node in ast.walk(statement)
            ]
        found: list[tuple[str, ast.expr]] = []
        for node in nodes:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    found.extend(_unpacked(target, node.value, name))
            elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value is not None:
                found.extend(_unpacked(node.target, node.value, name))
            elif (
                isinstance(node, ast.AugAssign)
                and isinstance(node.op, ast.Add)
                and isinstance(node.target, ast.Name)
                and node.target.id == name
            ):
                found.append(("+=", node.value))
            elif isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)) and _names(node.target, name):
                rows = node.iter.elts if isinstance(node.iter, (ast.List, ast.Tuple)) else []
                if isinstance(node.target, ast.Tuple) and rows:
                    found.extend(value for row in rows for value in _unpacked(node.target, row, name))
                else:
                    found.append(("=", node.iter))
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr in ("append", "extend", "add", "insert", "update")
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == name
                and node.args
            ):
                found.append(("=", node.args[-1]))
        return found


def _names(target: ast.expr, name: str) -> bool:
    return any(isinstance(node, ast.Name) and node.id == name for node in ast.walk(target))


def _unpacked(target: ast.expr, value: ast.expr, name: str) -> list[tuple[str, ast.expr]]:
    """The value an assignment gives `name`: itself, its element when both sides unpack alike, or
    what is stored under a key of `name`."""
    if isinstance(target, ast.Name):
        return [("=", value)] if target.id == name else []
    if isinstance(target, ast.Subscript):
        return [("=", value)] if isinstance(target.value, ast.Name) and target.value.id == name else []
    if isinstance(target, (ast.Tuple, ast.List)) and _names(target, name):
        if isinstance(value, (ast.Tuple, ast.List)) and len(value.elts) == len(target.elts):
            return [found for t, v in zip(target.elts, value.elts, strict=True) for found in _unpacked(t, v, name)]
        return [("=", value)]
    return []


def _parameters(function: _Function) -> set[str]:
    args = function.args
    names = {a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs)}
    names.update(a.arg for a in (args.vararg, args.kwarg) if a is not None)
    return names


def _defaults(function: _Function) -> dict[str, ast.expr]:
    args = function.args
    positional = [*args.posonlyargs, *args.args]
    with_default = positional[len(positional) - len(args.defaults) :]
    defaults = {a.arg: d for a, d in zip(with_default, args.defaults, strict=True)}
    defaults.update({a.arg: d for a, d in zip(args.kwonlyargs, args.kw_defaults, strict=True) if d is not None})
    return defaults


def _arguments(function: _Function, call: ast.Call) -> dict[str, ast.expr]:
    """The argument a call passes for each parameter it fills."""
    positional = [a.arg for a in (*function.args.posonlyargs, *function.args.args)]
    given: dict[str, ast.expr] = {}
    for parameter, value in zip(positional, call.args, strict=False):
        if isinstance(value, ast.Starred):
            break
        given[parameter] = value
    given.update({kw.arg: kw.value for kw in call.keywords if kw.arg})
    return given


def _not_null_without_default(node: ast.Call) -> bool:
    """True when an `add_column` adds `Column(…, nullable=False)` with no server default: the
    previous code inserts rows without the column, and NOT NULL refuses them (#1732)."""
    for arg in [*node.args, *(kw.value for kw in node.keywords)]:
        if not isinstance(arg, ast.Call):
            continue
        func = arg.func
        if (func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)) != "Column":
            continue
        kwargs = {kw.arg: kw.value for kw in arg.keywords if kw.arg}
        nullable = kwargs.get("nullable")
        default = kwargs.get("server_default")
        if (
            isinstance(nullable, ast.Constant)
            and nullable.value is False
            and (default is None or (isinstance(default, ast.Constant) and default.value is None))
        ):
            return True
    return False


def _called(node: ast.expr | None) -> str | None:
    """The name a call calls: `Index` for `sa.Index(...)` and for `Index(...)`."""
    if not isinstance(node, ast.Call):
        return None
    func = node.func
    return func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)


def _built(node: ast.expr, function: _Function | None) -> ast.Call | None:
    """The constructor call an object comes from: the call itself, or what a name in the same
    function was last assigned from."""
    if isinstance(node, ast.Call):
        return node
    if not (isinstance(node, ast.Name) and function is not None):
        return None
    found = None
    for statement in ast.walk(function):
        if (
            isinstance(statement, ast.Assign)
            and isinstance(statement.value, ast.Call)
            and any(isinstance(target, ast.Name) and target.id == node.id for target in statement.targets)
        ):
            found = statement.value
    return found


def _unique(call: ast.Call) -> bool:
    return any(
        kw.arg == "unique" and not (isinstance(kw.value, ast.Constant) and not kw.value.value)
        for kw in call.keywords
    )


def _describe(node: ast.Call, function: _Function | None = None) -> str | None:
    """Return a human label if `node` is a contracting op, else None."""
    func = node.func
    if not isinstance(func, ast.Attribute):
        return None
    attr = func.attr
    if attr in _CONTRACTING_ATTRS:
        return attr
    if attr in {"drop", "create"}:
        built = _built(func.value, function)
        if attr == "drop" and _called(built) == "Table":
            return "Table.drop()"
        if attr == "create" and built is not None and _called(built) == "Index" and _unique(built):
            return "Index(unique=True).create()"
    if attr == "batch_alter_table":
        for kw in node.keywords:
            if kw.arg == "table_args":
                refusing = sorted({_called(n) for n in ast.walk(kw.value)} & _REFUSING_CONSTRAINTS)
                if refusing:
                    return f"batch_alter_table(table_args={refusing[0]})"
    if attr == "alter_column":
        kwargs = {kw.arg for kw in node.keywords if kw.arg}
        if "new_column_name" in kwargs:
            return "alter_column(rename)"
        if "type_" in kwargs:
            return "alter_column(type change)"
        for kw in node.keywords:
            if kw.arg == "nullable" and isinstance(kw.value, ast.Constant) and kw.value.value is False:
                return "alter_column(nullable=False)"
            # A default taken away refuses the previous code's insert that left the column out.
            if kw.arg == "server_default" and isinstance(kw.value, ast.Constant) and kw.value.value is None:
                return "alter_column(server_default=None)"
    if attr == "add_column" and _not_null_without_default(node):
        return "add_column(nullable=False, no server_default)"
    # A unique index refuses a duplicate the way a unique constraint does (#1784).
    if attr == "create_index" and _unique(node):
        return "create_index(unique=True)"
    return None


def scan_file(path: Path, chain: dict[str, tuple[str, ...]] | None = None) -> tuple[str, list[str]]:
    """Return (revision_id, [violation messages]) for one migration file. `chain` maps each revision
    to its `down_revision`s; without it the file's own directory is read when a marker needs it."""
    src, tree = _parse(path)
    rev = _revision_id(tree, path)
    functions = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    if "upgrade" not in functions:
        return rev, []
    reader = _SqlReader(tree, functions)
    source_lines = src.splitlines()
    floor_problem: str | None = None
    floor_read = False
    problems: list[str] = []
    for function in reader.reached:
        where = "upgrade()" if function.name == "upgrade" else f"{function.name}(), which upgrade() uses"
        for node in ast.walk(function):
            if not isinstance(node, ast.Call):
                continue
            label = _describe(node, function) or reader.label(node, _Scope(function))
            if not label:
                continue
            if not _line_has_marker(source_lines, node):
                problems.append(f"{path.name}:{node.lineno} — {label} in {where}")
                continue
            if not floor_read:
                floor_problem = _floor_problem(tree, rev, revision_chain(path.parent) if chain is None else chain)
                floor_read = True
            if floor_problem:
                problems.append(
                    f"{path.name}:{node.lineno} — {label} in {where}, marked {ALLOW_MARKER}, but {floor_problem}"
                )
    return rev, problems


def main(argv: list[str]) -> int:
    list_mode = "--list" in argv
    if not VERSIONS_DIR.is_dir():
        print(f"ERROR: {VERSIONS_DIR} not found")
        return 1

    all_contractions: list[str] = []
    violations: list[str] = []
    chain = revision_chain(VERSIONS_DIR)
    for path in sorted(VERSIONS_DIR.glob("*.py")):
        if path.name == "__init__.py":
            continue
        rev, problems = scan_file(path, chain)
        for msg in problems:
            all_contractions.append(f"{rev}  {msg}")
            if rev not in GRANDFATHERED:
                violations.append(f"{rev}  {msg}")

    if list_mode:
        print(f"All upgrade-contractions found ({len(all_contractions)}):")
        for line in all_contractions:
            print(f"  {line}")
        return 0

    if violations:
        print("Expand-only migration check FAILED — new contracting migration(s) found:")
        for v in violations:
            print(f"  ✗ {v}")
        print(
            f"\nA deploy must be expand-only so a code-only rollback stays safe. Either split the\n"
            f"change across two deploys (ship the code that stops using it first, contract later),\n"
            f"or mark the line with `# {ALLOW_MARKER}: <reason>` if the readers were removed in an\n"
            f"already-released deploy, and give the revision `upgrade_floor` (the first revision written\n"
            f"after that release, an ancestor of this one) and `upgrade_floor_refusal`, as 0e946cf7605d\n"
            f"does. SQL the gate cannot read: write it where a name, an f-string or a helper's return\n"
            f"leads to the string, or mark it the same way. See docs/rules/backend-architecture.md\n"
            f"(Migrations) and docs/decisions.md."
        )
        return 1

    print("Expand-only migration check passed (no new contracting migrations).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
