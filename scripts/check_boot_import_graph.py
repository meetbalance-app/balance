#!/usr/bin/env python3
"""Keep the backend's boot import graph from growing back.

WHY THIS EXISTS, from the maintainer's boot-memory measurements of 16 September 2026:
`import app.main` costs 135.7 MB, 119.4 MB of it import growth. Seven third-party packages pulled by
the services layer account for 29.7 MB of that, and they are reached redundantly: two of our modules
import `numpy` directly and a third reaches it through `openpyxl`. Because the paths overlap,
deferring one importer saves nothing — the measured saving for `receipt_ocr` alone is 0.4 MB, and
18.4 MB only appears when all three importers move together.

That is exactly why this gate watches IMPORTERS rather than a list of module names. A rule like
"report_workbook must not be imported at boot" goes stale the moment the module is renamed, and says
nothing when a brand-new router imports `numpy` directly. The rule here is: **the set of our modules
that reach a watched package at module scope may shrink, never grow.** One new module-scope
`import numpy` in a new endpoint puts a fourth path into the graph, and the whole 18.4 MB becomes
unreachable again — silently, because nothing else in CI measures resident memory.

The baseline below is therefore a ratchet, in the spirit of the coverage floors (ADR-0008): remove
an importer and you must remove its line here; add one and the gate refuses until somebody decides
that the weight is worth it.

Only MODULE-SCOPE imports count. An import inside a function body is the fix, not the problem, and
`if TYPE_CHECKING:` blocks never execute at runtime — both are ignored.

Usage:  python scripts/check_boot_import_graph.py [--root DIR] [--print]
        --print writes the current state in baseline form, for updating it deliberately.
"""

from __future__ import annotations

import argparse
import ast
import pathlib
import sys

# The seven packages measured as the services layer's third-party weight (29.7 MB together).
WATCHED = {
    "numpy",
    "PIL",
    "openpyxl",
    "pytesseract",
    "webauthn",
    "cbor2",
    "httpx",
}

# package -> the app-relative files that import it at module scope. Ratchet: may shrink, never grow.
BASELINE: dict[str, set[str]] = {
    "PIL": set(),
    "cbor2": set(),
    "httpx": {
        "landing_static.py",
        "services/crypto_service.py",
        "services/enable_banking.py",
        "services/fx.py",
        "services/llm_providers.py",
        "services/report_pdf_renderer.py",
    },
    "numpy": set(),
    "openpyxl": {
        "services/report_workbook.py",
    },
    "pytesseract": set(),
    "webauthn": set(),
}


class ModuleScopeImports(ast.NodeVisitor):
    """Collect the top-level packages imported where the module body runs.

    Descends into `if` / `try` / `with` at module level, because those execute; never into a
    function or class body, and never into `if TYPE_CHECKING:`, because those do not.
    """

    def __init__(self) -> None:
        self.roots: set[str] = set()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        return

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        return

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        return

    def visit_If(self, node: ast.If) -> None:
        test = node.test
        name = (
            test.id
            if isinstance(test, ast.Name)
            else test.attr
            if isinstance(test, ast.Attribute)
            else ""
        )
        if name == "TYPE_CHECKING":
            for stmt in node.orelse:  # the else branch DOES run
                self.visit(stmt)
            return
        self.generic_visit(node)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            self.roots.add(alias.name.split(".")[0])

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.level == 0 and node.module:
            self.roots.add(node.module.split(".")[0])


def scan(app_dir: pathlib.Path) -> dict[str, set[str]]:
    found: dict[str, set[str]] = {pkg: set() for pkg in WATCHED}
    for path in sorted(app_dir.rglob("*.py")):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"))
        except SyntaxError as exc:  # a file that cannot be parsed is a different gate's problem
            print(f"[boot-graph] warning: could not parse {path}: {exc}", file=sys.stderr)
            continue
        visitor = ModuleScopeImports()
        for stmt in tree.body:
            visitor.visit(stmt)
        rel = path.relative_to(app_dir).as_posix()
        for pkg in visitor.roots & WATCHED:
            found[pkg].add(rel)
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=None, help="repository root (default: this checkout)")
    parser.add_argument("--print", action="store_true", help="print the current state as a baseline")
    args = parser.parse_args()

    root = pathlib.Path(args.root) if args.root else pathlib.Path(__file__).resolve().parents[1]
    app_dir = root / "backend" / "app"
    if not app_dir.is_dir():
        print(f"[boot-graph] no backend/app under {root}", file=sys.stderr)
        return 2

    found = scan(app_dir)

    if args.print:
        print("BASELINE: dict[str, set[str]] = {")
        for pkg in sorted(found):
            if found[pkg]:
                inner = "".join(f'\n        "{f}",' for f in sorted(found[pkg]))
                print(f'    "{pkg}": {{{inner}\n    }},')
            else:
                print(f'    "{pkg}": set(),')
        print("}")
        return 0

    added: list[tuple[str, str]] = []
    removed: list[tuple[str, str]] = []
    for pkg in sorted(WATCHED):
        base = BASELINE.get(pkg, set())
        for f in sorted(found[pkg] - base):
            added.append((pkg, f))
        for f in sorted(base - found[pkg]):
            removed.append((pkg, f))

    if not added and not removed:
        total = sum(len(v) for v in found.values())
        print(
            f"[boot-graph] OK — {total} module-scope import(s) of {len(WATCHED)} watched packages, "
            "all accounted for."
        )
        return 0

    if added:
        print("[boot-graph] FAILED — a new module reaches a watched package at module scope:\n")
        for pkg, f in added:
            print(f"    backend/app/{f}  imports  {pkg}")
        print(
            "\n  Each of these puts the package back in the boot graph for every install, whether or\n"
            "  not the feature is ever used. Measured: the seven watched packages are 29.7 MB of the\n"
            "  backend's 119.4 MB of import growth, and every extra path makes the others unfixable\n"
            "  too — numpy is already reached three ways, so deferring any one of them saves nothing.\n"
            "\n  Move the import inside the function that needs it, or — if the weight is genuinely\n"
            "  wanted at boot — add the line to BASELINE in this file and say why in the commit."
        )
    if removed:
        if added:
            print()
        print("[boot-graph] FAILED — the baseline claims an importer that no longer exists:\n")
        for pkg, f in removed:
            print(f"    backend/app/{f}  no longer imports  {pkg}")
        print(
            "\n  Good news, but the ratchet has to be tightened in the same commit, or the next\n"
            "  module that adds this import back will pass. Run:\n"
            "      python scripts/check_boot_import_graph.py --print\n"
            "  and replace BASELINE in this file with the output."
        )
    return 1


if __name__ == "__main__":
    sys.exit(main())
