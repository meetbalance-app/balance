"""Point the mutation run at one module, or a few, and every test that imports them (#1789, #1989).

The weekly money mutation run (`.github/workflows/mutmut.yml`) mutates the modules that
`backend/pyproject.toml [tool.mutmut] only_mutate` names, against the test selection listed beside
them. `budget_envelopes` does not fit in that run: 3,371 mutants and about 52,500 s of child
time, against the job's 180 minutes. It has a run of its own, weekly
(`.github/workflows/mutmut-envelopes.yml`), and this is how that run is pointed at it: in the
runner's checkout it rewrites the two lists of `[tool.mutmut]`, `only_mutate` to the one module and
`pytest_add_cli_args_test_selection` to every `test_*.py` under `backend/tests` that imports it.
Computed rather than listed, so a new test of the module is in the next run without anyone adding
it. Every other setting, and every other table of the file, is left as it was, and the result is
read back to prove it; the run stops when it is not.

SEVERAL MODULES (#1989). `net_worth_history` and `budget_rollover` share a weekly run of their own
(`.github/workflows/mutmut-history-rollover.yml`): given more than one module, `only_mutate` is
those modules and the selection every test file that imports any of them, each file once. A module
no test imports stops the run, as a single one does.

Stdlib only. Run from the repository root:
    python3 scripts/mutmut_scope.py backend/pyproject.toml app/services/budget_envelopes.py
    python3 scripts/mutmut_scope.py backend/pyproject.toml app/services/net_worth_history.py \
        app/services/budget_rollover.py
"""

from __future__ import annotations

import ast
import sys
import tomllib
from pathlib import Path

_LISTS = ("only_mutate", "pytest_add_cli_args_test_selection")


def importers(tests_dir: Path, module: str) -> list[str]:
    """Every `test_*.py` under `tests_dir` whose imports reach `module`, relative to its parent."""
    found = []
    for path in sorted(tests_dir.rglob("test_*.py")):
        names: set[str] = set()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                names.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                names.add(node.module)
                names.update(f"{node.module}.{alias.name}" for alias in node.names)
        if any(n == module or n.startswith(module + ".") for n in names):
            found.append(path.relative_to(tests_dir.parent).as_posix())
    return found


def _array_end(text: str, start: int) -> int:
    """The index just past the `]` closing the TOML array that opens at `text[start]`."""
    depth, in_string, in_comment = 0, False, False
    for i in range(start, len(text)):
        ch = text[i]
        if in_comment:
            in_comment = ch != "\n"
        elif in_string:
            in_string = ch != '"'
        elif ch == "#":
            in_comment = True
        elif ch == '"':
            in_string = True
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return i + 1
    raise ValueError("an array in [tool.mutmut] is not closed")


def scope(text: str, only_mutate: list[str], selection: list[str]) -> str:
    """`text` with [tool.mutmut]'s two lists replaced; everything else as it was."""
    table = text.index("\n[tool.mutmut]\n")
    values = {"only_mutate": only_mutate, "pytest_add_cli_args_test_selection": selection}
    for key in _LISTS:
        head = text.index(f"\n{key} = [", table) + 1
        start = head + len(f"{key} = ")
        items = "".join(f'    "{value}",\n' for value in values[key])
        text = text[:start] + "[\n" + items + "]" + text[_array_end(text, start) :]
    table_now = tomllib.loads(text)["tool"]["mutmut"]
    if any(table_now.get(key) != values[key] for key in _LISTS):
        raise ValueError("the rewritten [tool.mutmut] does not hold the lists it was given")
    return text


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(
            "usage: mutmut_scope.py <backend/pyproject.toml> <app/services/<module>.py> [<module>.py ...]",
            file=sys.stderr,
        )
        return 2
    pyproject, only_mutate = Path(argv[1]), argv[2:]
    text = pyproject.read_text(encoding="utf-8")
    selection: list[str] = []
    for path in only_mutate:
        module = path.removesuffix(".py").replace("/", ".")
        found = importers(pyproject.parent / "tests", module)
        if not found:
            print(f"::error::no test under {pyproject.parent / 'tests'} imports {module} (#1789)")
            return 1
        selection += [test for test in found if test not in selection]
    rewritten = scope(text, only_mutate, sorted(selection))
    old, new = tomllib.loads(text), tomllib.loads(rewritten)
    for key in _LISTS:
        del old["tool"]["mutmut"][key], new["tool"]["mutmut"][key]
    if old != new:
        print("::error::rewriting the two lists changed another setting of pyproject.toml (#1789)")
        return 1
    pyproject.write_text(rewritten, encoding="utf-8")
    print(
        f"mutmut now mutates {', '.join(only_mutate)} against the {len(selection)} test files "
        "that import it"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
