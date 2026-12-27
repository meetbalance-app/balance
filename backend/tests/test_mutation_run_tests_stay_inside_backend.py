"""A test the mutation runs select climbs no fixed number of directories out of backend/ (#2258).

mutmut runs the tests it selects from its own copy, `backend/mutants/tests/` (`also_copy` in
`backend/pyproject.toml`), one directory deeper than `backend/tests/`. A test that leaves backend/
by a fixed climb from its own file, `Path(__file__).parents[2] / "docs"`, lands in `backend/`
there instead of the repository root, and the run goes red for a path rather than for a mutant:
the envelopes' run of 11 October 2026 (38120883087) on `docs/`. The normal suite cannot see it,
because from `backend/tests/` the climb is right.

So every file the runs select is read here: the money run's selection
(`[tool.mutmut] pytest_add_cli_args_test_selection`), each scoped run's (every test that imports
the module a workflow hands `scripts/mutmut_scope.py`, as that script computes it), and the
modules under `tests/` those files import. In each, an expression built on `__file__` that ends
up above backend/ by a fixed count (`.parent`, `.parents[n]`, `os.path.dirname`, a `".."`
segment, through a name it was assigned to) is refused. A search upward for a marker,
`next(p for p in Path(__file__).resolve().parents if (p / "docs" / "rules").is_dir())` (#2303),
finds the same root from both places and is not a fixed climb: it passes.

`tests/conftest.py` is not a selected test: its one climb past backend/ is the directory it
hands `git -C`, and `backend/` in the copy is inside the same work tree.
"""

from __future__ import annotations

import ast
import functools
import importlib.util
import re
import tomllib
from pathlib import Path
from types import ModuleType

import pytest

# Static reading of the tree, no line of `app` runs in a test body (#2259).
pytestmark = pytest.mark.no_cover

BACKEND = Path(__file__).resolve().parents[1]
WORKFLOWS = BACKEND.parent / ".github" / "workflows"

# One module or several (#1989): every module named after the pyproject, on the one line.
_SCOPED = re.compile(r"mutmut_scope\.py\s+backend/pyproject\.toml((?:[ \t]+\S+\.py)+)")
_CONFTEST = "tests/conftest.py"  # its climb is the work tree it hands `git -C`, see above
_KEEPS_PLACE = {"resolve", "absolute", "expanduser"}
_SAME_PATH = {"Path", "PurePath", "PosixPath", "abspath", "realpath", "normpath", "str", "fspath"}


def _load_scope() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "mutmut_scope", BACKEND.parent / "scripts" / "mutmut_scope.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@functools.cache  # one walk of tests/ per tree, about five seconds
def selected_tests(backend: Path, workflows: Path) -> tuple[str, ...]:
    """Every file under `tests/` a mutation run executes, relative to `backend`."""
    table = tomllib.loads((backend / "pyproject.toml").read_text(encoding="utf-8"))
    chosen = set(table["tool"]["mutmut"]["pytest_add_cli_args_test_selection"])
    importers = _load_scope().importers
    for wf in sorted(workflows.glob("*.yml")):
        for module in " ".join(_SCOPED.findall(wf.read_text(encoding="utf-8"))).split():
            chosen.update(
                importers(backend / "tests", module.removesuffix(".py").replace("/", "."))
            )
    helpers: set[str] = set()
    for rel in chosen:
        for node in ast.walk(ast.parse((backend / rel).read_text(encoding="utf-8"))):
            names = []
            if isinstance(node, ast.Import):
                names = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module] if node.level == 0 else [f"tests.{node.module}"]
            for name in names:
                if name.startswith("tests."):
                    path = backend / (name.replace(".", "/") + ".py")
                    if path.is_file():
                        helpers.add(path.relative_to(backend).as_posix())
    return tuple(sorted((chosen | helpers) - {_CONFTEST}))


def _segments(node: ast.expr) -> tuple[int, int] | None:
    """How far a joined string segment moves (`..` up one, a name down one) and the highest it
    gets on the way; None if the segment is not a string."""
    if not (isinstance(node, ast.Constant) and isinstance(node.value, str)):
        return None
    move = peak = 0
    for part in node.value.replace("\\", "/").split("/"):
        if part == "..":
            move += 1
        elif part not in ("", "."):
            move -= 1
        peak = max(peak, move)
    return move, peak


def _step(at: tuple[int, int], move: int, peak: int | None = None) -> tuple[int, int]:
    top = at[0] + (move if peak is None else peak)
    return at[0] + move, max(at[1], top)


def _climb(node: ast.AST, names: dict[str, tuple[int, int]]) -> tuple[int, int] | None:
    """(where the path is, the highest it got), in directories above the file; None if the
    expression is not a path built on `__file__` by a fixed count."""
    if isinstance(node, ast.Name):
        return (0, 0) if node.id == "__file__" else names.get(node.id)
    if isinstance(node, ast.Attribute) and node.attr == "parent":
        base = _climb(node.value, names)
        return _step(base, 1) if base else None
    if (
        isinstance(node, ast.Subscript)
        and isinstance(node.value, ast.Attribute)
        and node.value.attr == "parents"
        and isinstance(node.slice, ast.Constant)
        and isinstance(node.slice.value, int)
        and node.slice.value >= 0
    ):
        base = _climb(node.value.value, names)
        return _step(base, node.slice.value + 1) if base else None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
        base = _climb(node.left, names)
        if not base:
            return None
        seg = _segments(node.right)
        return _step(base, *seg) if seg is not None else base
    if isinstance(node, ast.Call):
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        if isinstance(func, ast.Attribute) and name in _KEEPS_PLACE:
            return _climb(func.value, names)
        if isinstance(func, ast.Attribute) and name == "joinpath":
            at = _climb(func.value, names)
            rest = node.args
        elif name in ("join", *_SAME_PATH) and node.args:
            at = _climb(node.args[0], names)
            rest = node.args[1:]
        elif name == "dirname" and len(node.args) == 1:
            at = _climb(node.args[0], names)
            return _step(at, 1) if at else None
        else:
            return None
        for arg in rest:
            if at is None:
                return None
            seg = _segments(arg)
            at = _step(at, *seg) if seg is not None else at
        return at
    return None


def climbs_out(source: str, rel: str) -> list[int]:
    """The lines of `source` (the file `tests/...` at `rel`) that climb above backend/."""
    tree = ast.parse(source)
    depth = len(Path(rel).parts)  # `tests/x.py`: two climbs reach backend/, a third leaves it
    names: dict[str, tuple[int, int]] = {}
    assigns = sorted(
        (n for n in ast.walk(tree) if isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value),
        key=lambda n: n.lineno,
    )
    for node in assigns:
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        at = _climb(node.value, names) if node.value else None
        for target in targets:
            if isinstance(target, ast.Name) and at:
                names[target.id] = at
    return sorted(
        {
            node.lineno
            for node in ast.walk(tree)
            if isinstance(node, ast.expr) and (at := _climb(node, names)) and at[1] > depth
        }
    )


def _offenders(backend: Path, workflows: Path) -> dict[str, list[int]]:
    found = {}
    for rel in selected_tests(backend, workflows):
        lines = climbs_out((backend / rel).read_text(encoding="utf-8"), rel)
        if lines:
            found[rel] = lines
    return found


@pytest.mark.parametrize(
    "line",
    [
        'ROOT = Path(__file__).resolve().parents[2]\nDOC = ROOT / "docs"',
        'DOC = Path(__file__).parent.parent.parent / "docs"',
        "BACKEND = Path(__file__).resolve().parents[1]\nREPO = BACKEND.parent",
        'DOC = Path(__file__).parents[1] / ".." / "docs"',
        'DOC = os.path.join(os.path.dirname(__file__), "..", "..", "docs")',
        "DOC = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))",
        'DOC = Path(__file__).resolve().parent.joinpath("../../docs")',
        'def test_x():\n    assert (Path(__file__).parents[2] / "scripts").is_dir()',
    ],
)
def test_a_fixed_climb_out_of_backend_is_refused(line: str) -> None:
    assert climbs_out(line, "tests/test_x.py")


@pytest.mark.parametrize(
    "line",
    [
        'BACKEND = Path(__file__).resolve().parents[1]\nPY = BACKEND / "pyproject.toml"',
        'FIX = Path(__file__).parent / "fixtures" / "a.csv"',
        'FIX = Path(__file__).parent / "fixtures" / ".." / "data"',
        'ROOT = next(p for p in Path(__file__).resolve().parents if (p / "docs" / "rules").is_dir())',
        "HERE = os.path.dirname(os.path.abspath(__file__))",
        'other = Path("x").parents[3]',
    ],
)
def test_a_climb_that_stays_in_backend_or_searches_passes(line: str) -> None:
    assert climbs_out(line, "tests/test_x.py") == []


def test_one_directory_deeper_moves_the_line() -> None:
    line = "ROOT = Path(__file__).resolve().parents[2]"
    assert climbs_out(line, "tests/test_x.py")
    assert climbs_out(line, "tests/fuzz/test_x.py") == []


def _tree(tmp_path: Path, bad: str | None) -> tuple[Path, Path]:
    """A backend/ with this pyproject.toml, the real tests, one workflow that scopes a module,
    and (when `bad` is given) one more selected test holding `bad`."""
    backend = tmp_path / "backend"
    tests = backend / "tests"
    tests.mkdir(parents=True)
    (backend / "pyproject.toml").write_text(
        (BACKEND / "pyproject.toml").read_text(encoding="utf-8"), encoding="utf-8"
    )
    for rel in selected_tests(BACKEND, WORKFLOWS):
        (backend / rel).parent.mkdir(parents=True, exist_ok=True)
        (backend / rel).write_text((BACKEND / rel).read_text(encoding="utf-8"), encoding="utf-8")
    if bad is not None:
        (tests / "test_planted_reads_the_docs.py").write_text(
            "from pathlib import Path\n\nimport app.services.budget_envelopes  # noqa: F401 — the import selects the module\n\n"
            f"{bad}\n",
            encoding="utf-8",
        )
    workflows = tmp_path / ".github" / "workflows"
    workflows.mkdir(parents=True)
    (workflows / "scoped.yml").write_text(
        "run: python3 scripts/mutmut_scope.py backend/pyproject.toml app/services/budget_envelopes.py\n",
        encoding="utf-8",
    )
    return backend, workflows


def test_a_planted_selected_test_that_climbs_out_is_refused(tmp_path: Path) -> None:
    backend, workflows = _tree(tmp_path, 'DOC = Path(__file__).resolve().parents[2] / "docs"')
    assert "tests/test_planted_reads_the_docs.py" in selected_tests(backend, workflows)
    assert _offenders(backend, workflows) == {"tests/test_planted_reads_the_docs.py": [5]}


def test_the_scoped_runs_and_the_money_selection_are_both_read() -> None:
    chosen = selected_tests(BACKEND, WORKFLOWS)
    assert "tests/test_budget_envelopes.py" in chosen  # the envelopes' run, scoped
    assert "tests/test_budget_rollover_parity.py" in chosen  # the second module of #1989's run
    assert "tests/test_money_agg.py" in chosen  # the money run's list
    assert "tests/test_auto_assign_doc_names_every_strategy.py" in chosen  # #2258's 11 October


def test_no_selected_test_climbs_out_of_backend() -> None:
    assert _offenders(BACKEND, WORKFLOWS) == {}, (
        "a test the mutation runs select reaches above backend/ by a fixed climb from __file__; "
        "in mutmut's copy (backend/mutants/tests/) that lands one directory short. Find the root "
        "by a marker instead, as tests/test_auto_assign_doc_names_every_strategy.py does (#2258)"
    )
