#!/usr/bin/env python3
"""Every httpx client in the backend is judged at the connect, or listed with its reason (#2264).

WHY THIS EXISTS. The process audit hook that judges each `socket.connect` (`connections_judged`)
cannot see httpx's async client: under uvloop the name is resolved and connected in libuv, outside
Python's sockets. An async sender is judged only when its client is given
`outbound_destination.judged_transport(...)`, which connects only to an address it judged. Ollama,
SimpleFIN and the hosted renderer get it (#2241); the other clients go to a fixed destination or to
one the operator names, and nothing recorded that this was on purpose, nor stopped a new sender
from skipping the judge.

WHAT IT CHECKS. Every call under `backend/app` that makes an httpx client or sends through httpx's
own one-shot client — `httpx.AsyncClient(…)`, `httpx.Client(…)`, `httpx.get/post/…/request/stream`,
under any import alias — must pass `transport=judged_transport(…)`, the function imported from
`app.services.outbound_destination` (or `outbound_destination.judged_transport(…)`). Any other
call must be a row of the list in `docs/rules/security.md`, under LIST_HEADING: one row per such
call, keyed `backend/app/<file>.py::<function>` (the enclosing function's qualified name, or
`<module>`), with its destination and the reason it is not judged. A call not on the list fails,
and so does a row that names no such call: the list stays exactly the code.

Fail-closed: a file that does not parse, a missing list or a row that cannot be read fails. A
`transport=` of any other value, a variable included, does not count as judged.

Runs standalone (stdlib only): python3 scripts/check_outbound_clients.py
"""

from __future__ import annotations

import ast
import re
import sys
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
APP_DIR = "backend/app"
DOC = "docs/rules/security.md"
LIST_HEADING = "### Outbound clients the connect judge does not see (#2264)"

_CLIENTS = frozenset({"AsyncClient", "Client"})
_ONE_SHOT = frozenset({"get", "post", "put", "patch", "delete", "head", "options", "request", "stream"})
_JUDGE_MODULE = "outbound_destination"
_PAST_THE_TRANSPORT = frozenset({"proxy", "proxies", "mounts"})
_ROW = re.compile(r"^\|\s*`(backend/app/[\w/]+\.py::[\w.<>]+)`\s*\|")


def _files() -> list[str]:
    return sorted(p.relative_to(REPO_ROOT).as_posix() for p in (REPO_ROOT / APP_DIR).rglob("*.py"))


class _Finder(ast.NodeVisitor):
    def __init__(self, path: str) -> None:
        self.path = path
        self.httpx: set[str] = set()  # names bound to the httpx module
        self.direct: set[str] = set()  # names bound to httpx.AsyncClient, httpx.get, ...
        self.judge_modules: set[str] = set()  # names bound to app.services.outbound_destination
        self.judge_functions: set[str] = set()  # names bound to its judged_transport
        self.scope: list[str] = []
        self.unjudged: list[tuple[str, int]] = []
        self.escapes: list[str] = []  # a spelling this check cannot follow: refused, never listable
        self._seen: set[int] = set()  # the func of each call, and every node of an annotation

    def collect_imports(self, tree: ast.AST) -> None:
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "httpx":
                        self.httpx.add(alias.asname or "httpx")
                    elif alias.name.startswith("httpx."):
                        self.escapes.append(f"{self.path}:{node.lineno}: imports {alias.name}; import httpx itself")
                    elif alias.name.split(".")[-1] == _JUDGE_MODULE and alias.asname:
                        self.judge_modules.add(alias.asname)
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if module.startswith("httpx."):
                    self.escapes.append(f"{self.path}:{node.lineno}: imports from {module}; import httpx itself")
                for alias in node.names:
                    bound = alias.asname or alias.name
                    if module == "httpx" and alias.name in _CLIENTS | _ONE_SHOT:
                        self.direct.add(bound)
                    elif module.split(".")[-1] == _JUDGE_MODULE and alias.name == "judged_transport":
                        self.judge_functions.add(bound)
                    elif alias.name == _JUDGE_MODULE and (module.split(".")[-1] == "services" or (node.level and not module)):
                        self.judge_modules.add(bound)
        # A name this file binds itself is not the judge's, whatever it imported under that name.
        own: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                own.add(node.name)
            elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                own.add(node.id)
            elif isinstance(node, ast.arg):
                own.add(node.arg)
        self.judge_functions -= own
        self.judge_modules -= own
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                self._seen.add(id(node.func))
            annotations: list[ast.expr | None] = []
            if isinstance(node, ast.arg):
                annotations.append(node.annotation)
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                annotations.append(node.returns)
            elif isinstance(node, ast.AnnAssign):
                annotations.append(node.annotation)
            for annotation in annotations:
                if annotation is not None:
                    self._seen.update(id(n) for n in ast.walk(annotation))

    def _makes_client(self, func: ast.expr) -> bool:
        if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
            return func.value.id in self.httpx and func.attr in _CLIENTS | _ONE_SHOT
        return isinstance(func, ast.Name) and func.id in self.direct

    def _names_client(self, node: ast.expr) -> bool:
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            return node.value.id in self.httpx and node.attr in _CLIENTS | _ONE_SHOT
        return isinstance(node, ast.Name) and node.id in self.direct and isinstance(node.ctx, ast.Load)

    def _escape(self, node: ast.expr, what: str) -> None:
        self.escapes.append(f"{self.path}:{node.lineno}: {what}; call httpx.AsyncClient(...) or httpx.Client(...) directly")

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if id(node) not in self._seen and self._names_client(node):
            self._escape(node, f"httpx.{node.attr} is handed on, not called")
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if id(node) not in self._seen and self._names_client(node):
            self._escape(node, f"{node.id} (from httpx) is handed on, not called")

    def _is_judge(self, value: ast.expr) -> bool:
        if not isinstance(value, ast.Call):
            return False
        func = value.func
        if isinstance(func, ast.Name):
            return func.id in self.judge_functions
        return (
            isinstance(func, ast.Attribute)
            and func.attr == "judged_transport"
            and isinstance(func.value, ast.Name)
            and func.value.id in self.judge_modules
        )

    def _scoped(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) -> None:
        self.scope.append(node.name)
        self.generic_visit(node)
        self.scope.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = _scoped

    def visit_Call(self, node: ast.Call) -> None:
        func = node.func
        if isinstance(func, ast.Name) and func.id == "getattr" and node.args:
            first = node.args[0]
            if isinstance(first, ast.Name) and first.id in self.httpx:
                self._escape(node, "getattr on httpx")
        if self._makes_client(func):
            # An explicit proxy or mount takes the requests past the transport, and `**` may carry
            # either: with any of them the client is not judged.
            judged = any(k.arg == "transport" and self._is_judge(k.value) for k in node.keywords) and not any(
                k.arg is None or k.arg in _PAST_THE_TRANSPORT for k in node.keywords
            )
            if not judged:
                self.unjudged.append((f"{self.path}::{'.'.join(self.scope) or '<module>'}", node.lineno))
        self.generic_visit(node)


escapes: list[str] = []  # filled by `unjudged_calls`


def unjudged_calls() -> list[tuple[str, int]]:
    """(`path::function`, line) of each httpx client call under backend/app without the judge."""
    found: list[tuple[str, int]] = []
    escapes.clear()
    for path in _files():
        tree = ast.parse((REPO_ROOT / path).read_text(encoding="utf-8"), filename=path)
        finder = _Finder(path)
        finder.collect_imports(tree)
        finder.visit(tree)
        found.extend(finder.unjudged)
        escapes.extend(finder.escapes)
    return found


def listed() -> list[str]:
    """The keys of the list's rows in docs/rules/security.md, one per row, in order."""
    text = (REPO_ROOT / DOC).read_text(encoding="utf-8")
    if LIST_HEADING not in text:
        raise ValueError(f"{DOC} has no section {LIST_HEADING!r}")
    section = text.split(LIST_HEADING, 1)[1].split("\n#", 1)[0]
    rows = [line for line in section.splitlines() if line.startswith("|")]
    if len(rows) < 2 or not set(rows[1]) <= set("|-: "):
        raise ValueError(f"{DOC}: the section {LIST_HEADING!r} holds no table")
    keys = []
    for row in rows[2:]:
        match = _ROW.match(row)
        if not match:
            raise ValueError(f"{DOC}: a row of the list names no `backend/app/<file>.py::<function>`: {row}")
        keys.append(match.group(1))
    return keys


def findings() -> list[str]:
    calls = unjudged_calls()
    have = Counter(key for key, _ in calls)
    want = Counter(listed())
    problems = list(escapes)
    for key, line in calls:
        if have[key] > want[key]:
            problems.append(
                f"{key.split('::')[0]}:{line}: an httpx client without transport=judged_transport(...), "
                f"not on the list in {DOC} ({key}: {have[key]} in the code, {want[key]} listed)"
            )
    for key in sorted(want):
        if want[key] > have[key]:
            problems.append(f"{DOC}: {key} is listed {want[key]} time(s) and the code makes {have[key]} unjudged client(s)")
    return list(dict.fromkeys(problems))


def main(argv: list[str]) -> int:
    del argv
    try:
        problems = findings()
    except (OSError, SyntaxError, ValueError) as exc:
        print(f"check_outbound_clients: cannot judge the tree: {exc}", file=sys.stderr)
        return 1
    if problems:
        print("check_outbound_clients: an outbound client is neither judged nor listed (#2264):", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        print(
            f"Give the client transport=outbound_destination.judged_transport(...), or add a row to the list in "
            f"{DOC} with its destination and why it is not judged.",
            file=sys.stderr,
        )
        return 1
    print(f"check_outbound_clients: every httpx client under {APP_DIR} is judged or listed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
