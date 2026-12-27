"""A copilot file calls Balance's services; it never adds money up or groups it itself (#1453).

The owner's rule of 24 September 2026: the copilot uses what the rest of the app has — the same
services, definitions and endpoints — and keeps no version of its own. A total the copilot builds
itself is a second definition of a figure a card, the board, a report or an endpoint already
states, and it drifts from the first the day that one changes; #1453 counted twenty.

The copilot files are read as syntax trees, so a comment or a docstring that names `func.sum` is
not a finding. Four shapes are refused:

- a SQL sum (`func.sum`), the way a per-month or per-category total gets restated;
- a grouping on the category (`group_by` on `category_id` or on `Category`, or the grouped fold
  `money_agg.grouped_in_base` keyed on either), which charges a split to its parent in full and
  loses the subcategories;
- a total of converted amounts: `sum(...)`, `+` or `+=` over a value `fx.to_base` or `fx.to_eur`
  produced, in the expression itself or through a name it was bound to in a loop or a comprehension;
- a total of row amounts: the same over an `.amount` read off a row.

What is left stands in `ALLOWED`, with the number of times it occurs and why no service answers it.
A count that no longer matches fails as well, so an exception can neither outlive what it excuses
nor quietly cover a second one.
"""
from __future__ import annotations

import ast
from pathlib import Path

SERVICES = Path(__file__).resolve().parents[1] / "app" / "services"
COPILOT_FILES = sorted(
    {
        *SERVICES.glob("assistant*.py"),
        SERVICES / "insights.py",
        SERVICES / "copilot_digest.py",
        SERVICES / "llm_providers.py",
        SERVICES / "insight_why.py",
    }
)

SQL_SUM = "a SQL sum"
CATEGORY_GROUPING = "a grouping on the category"
CONVERTED_TOTAL = "a total of converted amounts"
ROW_TOTAL = "a total of row amounts"

#: (file, function, shape) -> (how many times it occurs, why no service answers it).
ALLOWED: dict[tuple[str, str, str], tuple[int, str]] = {
}


def _is_call(node: ast.AST, owner: str, attr: str) -> bool:
    """`owner.attr(...)`: `fx.to_base(...)`, `func.sum(...)`."""
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == attr
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == owner
    )


def _converts(node: ast.AST) -> bool:
    """A conversion of an amount: `fx.to_base(...)`, or the float `fx.to_eur(...)`."""
    return _is_call(node, "fx", "to_base") or _is_call(node, "fx", "to_eur")


def _reads_the_category(node: ast.AST) -> bool:
    """`<anything>.category_id`, or anything on the `Category` model."""
    return any(
        (isinstance(n, ast.Attribute) and n.attr == "category_id")
        or (isinstance(n, ast.Name) and n.id == "Category")
        for n in ast.walk(node)
    )


def _converted_names(function: ast.AST) -> set[str]:
    """The names a function binds to converted amounts it could go on to add up: `in_base =
    fx.to_base(...)` inside a loop, or a comprehension of conversions."""
    names: set[str] = set()

    def visit(node: ast.AST, in_loop: bool) -> None:
        if (
            isinstance(node, ast.Assign)
            and any(_converts(n) for n in ast.walk(node.value))
            and (in_loop or isinstance(node.value, (ast.ListComp, ast.SetComp, ast.GeneratorExp)))
        ):
            names.update(target.id for target in node.targets if isinstance(target, ast.Name))
        looping = in_loop or isinstance(node, (ast.For, ast.AsyncFor, ast.While))
        for child in ast.iter_child_nodes(node):
            visit(child, looping)

    visit(function, False)
    return names


def _amount_in(operand: ast.AST, converted: set[str]) -> str | None:
    """Which kind of amount an operand of a total holds: a converted one, a row's, or neither."""
    bound = {
        n.id
        for comprehension in ast.walk(operand)
        if isinstance(comprehension, ast.comprehension)
        for n in ast.walk(comprehension.target)
        if isinstance(n, ast.Name)
    }
    nodes = list(ast.walk(operand))
    if any(
        _converts(n) or (isinstance(n, ast.Name) and n.id in converted - bound)
        for n in nodes
    ):
        return CONVERTED_TOTAL
    if any(isinstance(n, ast.Attribute) and n.attr == "amount" for n in nodes):
        return ROW_TOTAL
    return None


class _Finder(ast.NodeVisitor):
    """Collects (function, line, shape) for every refused shape in one module."""

    def __init__(self) -> None:
        self.function = "<module>"
        self.converted: set[str] = set()
        self.found: list[tuple[str, int, str]] = []

    def _enter(self, node: ast.FunctionDef | ast.AsyncFunctionDef) -> None:
        outer = (self.function, self.converted)
        self.function, self.converted = node.name, _converted_names(node)
        self.generic_visit(node)
        self.function, self.converted = outer

    visit_FunctionDef = _enter
    visit_AsyncFunctionDef = _enter

    def _total(self, node: ast.expr | ast.stmt, operands: list[ast.expr]) -> None:
        for operand in operands:
            shape = _amount_in(operand, self.converted)
            if shape is not None:
                self.found.append((self.function, node.lineno, shape))
                return

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        called = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", None)
        label = [*node.args[1:2], *(k.value for k in node.keywords if k.arg == "label_col")]
        if _is_call(node, "func", "sum"):
            self.found.append((self.function, node.lineno, SQL_SUM))
        elif called == "group_by" and any(_reads_the_category(arg) for arg in node.args) or called == "grouped_in_base" and any(map(_reads_the_category, label)):
            self.found.append((self.function, node.lineno, CATEGORY_GROUPING))
        elif isinstance(func, ast.Name) and func.id == "sum":
            self._total(node, list(node.args))
        self.generic_visit(node)

    def visit_BinOp(self, node: ast.BinOp) -> None:
        if isinstance(node.op, ast.Add):
            self._total(node, [node.left, node.right])
        self.generic_visit(node)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        if isinstance(node.op, (ast.Add, ast.Sub)):
            self._total(node, [node.value])
        self.generic_visit(node)


def _findings(tree: ast.AST) -> list[tuple[str, int, str]]:
    finder = _Finder()
    finder.visit(tree)
    return finder.found


def test_no_copilot_file_adds_money_up_or_groups_it_by_category_itself() -> None:
    found: dict[tuple[str, str, str], list[int]] = {}
    for path in COPILOT_FILES:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for function, line, shape in _findings(tree):
            found.setdefault((path.name, function, shape), []).append(line)

    unexpected = [
        f"{name}:{line} in {function}(): {shape}"
        for (name, function, shape), lines in sorted(found.items())
        if len(lines) != ALLOWED.get((name, function, shape), (0, ""))[0]
        for line in lines
    ]
    stale = [
        f"{name} {function}(): {shape}: allowed {count}, found "
        f"{len(found.get((name, function, shape), []))}"
        for (name, function, shape), (count, _why) in sorted(ALLOWED.items())
        if len(found.get((name, function, shape), [])) != count
    ]
    assert not unexpected, (
        "a copilot file computes a figure itself; call the service the card, the board, the "
        "report or the endpoint uses, or say in ALLOWED why none exists (#1453):\n  "
        + "\n  ".join(unexpected)
    )
    assert not stale, "ALLOWED no longer matches the code:\n  " + "\n  ".join(stale)


def test_the_guard_sees_every_shape_it_names() -> None:
    """A guard that finds nothing passes on anything, so each shape is shown to it once."""
    source = """
async def restated(db, rows, rates, base, quotes):
    select(Transaction.currency, func.sum(Transaction.amount))
    select(Category.name).group_by(Transaction.category_id)
    await money_agg.grouped_in_base(db, Category.name, Transaction.amount, [], base, quotes)
    await money_agg.grouped_in_base(db, label_col=Transaction.category_id, value_expr=Transaction.amount)
    await money_agg.grouped_in_base(db, func.strftime("%Y-%m", Transaction.booking_date), Transaction.amount)
    per_month = {}
    for amount in rows:
        in_base = fx.to_base(amount, base, quotes)
        per_month["m"] = per_month.get("m", 0) + in_base
    total = 0.0
    for row in rows:
        total += row.amount
    return sum(fx.to_eur(amount, cur, rates) for cur, amount in rows)
"""
    shapes = sorted(shape for _function, _line, shape in _findings(ast.parse(source)))

    assert shapes == sorted(
        [SQL_SUM, CATEGORY_GROUPING, CATEGORY_GROUPING, CATEGORY_GROUPING, CONVERTED_TOTAL,
         ROW_TOTAL, CONVERTED_TOTAL]
    )
