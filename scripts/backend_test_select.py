#!/usr/bin/env python3
"""Which backend test files a pull request's change can reach (#2305).

WHY THIS EXISTS. A pull-request push billed ~136 runner minutes, 75 of them the backend suite run
in full under branch coverage on four shards (#2297). The owner's decision of 12 October 2026: a
pull request runs only the backend tests its change can reach, without coverage; the full suite
with coverage and the floor runs on every push to `main` and nightly, and a red `main` is reported
by ci-health and fixed first. This script is the first half of that sentence. It is stdlib only
and reads the tree as text, so it needs no install and never imports the code it judges (it loads
one stdlib helper of the suite's own: `backend/scripts/shard_tests.py`, the suite's list, #2414).

THE ANSWER is either FULL (with the reason) or a list of the suite's test files — the one list
`backend/scripts/shard_tests.py` splits, every file pytest collects (#2414), so a selection is a
subset of what the full run runs.

THE RULES, fail-closed first. Any one of them answering FULL makes the whole answer FULL:

  1. The diff could not be read, or is empty → FULL.
  2. A path on the always-full list → FULL: `backend/app/core/`, the migrations, every
     `conftest.py`, the test fixtures, the dependency manifests, the shard split and this script
     (see FULL_PREFIXES / FULL_FILES).
  2b. A path under `.github/` → FULL when it is what the suite runs on, not what a test reads:
     `.github/requirements/` and `.github/actions/`, a file the suite's jobs of `ci.yml` name, a
     change to `ci.yml` before `jobs:` or inside the jobs that pick, split or run the suite
     (SUITE_JOBS; the text of each compared with the base's), or a path outside the entries the
     map knows (GITHUB_PLACED). Any other `.github/` path selects its readers (rule e) and what
     rules a-d select. The owner's decision of 14 October 2026: five of six whole-suite pull
     requests before it were a workflow edit that no backend test outside the readers can see.
  3. A path under `backend/` that is not a `.py` file of `app/`, `tests/` or `scripts/` (data the
     app or a test reads at run time, `backend/.env.example`, a model file) → FULL: nothing here
     maps it.
  4. A module every test reaches → FULL: what `tests/conftest.py` imports at module level, and
     what that imports, runs under every test. (`app.main` is the one import of conftest that is
     counted per test instead, see REACH.)
  4b. A module `app.main` imports, changed in what it runs AT IMPORT → FULL. conftest imports
     `app.main` at module level, so the module-level code of everything it reaches — an
     `@event.listens_for(Session, ...)`, a logging setup, a registry filled at import — runs under
     every test, not only under the tests that ask for the client. The module's AST with every
     function body emptied and its docstrings dropped is compared with the base's (HEAD^1); a
     change inside a function keeps the selection, any other change (an import, a decorator, a
     class body, a constant) runs the whole suite, and so does a new module there.
  5. The selection itself failing in any way (a file that does not parse, an exception) → FULL.

REACH — what a test file T can run or read, computed over the tree at HEAD:

  * T's Python imports, transitively, over `app.*`, `tests.*`, `scripts.*` (backend/scripts) and
    the bare names of the repository's other Python scripts (tests put `scripts/` and
    `.claude/hooks/` on `sys.path`). Imports inside functions count; `from a import b` counts `a`
    and `a.b`; a dotted string naming a module (`mock.patch("app.services.fx.x")`,
    `importlib.import_module`) counts as an import; a package's `__init__` counts.
  * conftest's module-level imports except `app.main` (rule 4's set), for every T.
  * `app.main` and everything it imports — the whole app behind the HTTP client — when T, or a
    test helper it reaches, names a conftest fixture that is built on the app object (or names
    `app.main` itself). APP_FIXTURES is computed from conftest's own AST: a fixture whose body
    names `app`, or that takes such a fixture as a parameter. An autouse one would put the whole
    app in rule 4's set.
  * Every tracked file whose basename appears in a reached file outside `backend/app/` — a test
    runs `scripts/check_x.py`, reads `docs/rules/security.md` — and, when that file is code
    (.py .sh .bash .mjs .js .cjs), what it imports and names in turn.

  A test file is SELECTED when, for some changed path P:
  a) P is in T's reach (deleted paths: P's dotted module name, basename or stem is a token of a
     reached file);
  b) P's stem is a word of a reached file outside `backend/app/` (a name assembled at run time,
     `f"{name}.md"` over a list of names);
  c) T is a SCANNER: a reached file outside `backend/app/` lists a directory or the tree
     (`git ls-files`, `glob`, `rglob`, `os.walk`, `iterdir`, `listdir`, `scandir`, `readdir`,
     `find `). It reads files it never names, so it runs on every change; a flat listing only for
     a changed path whose directory its reach spells. A `**` walks only as a pattern (#2410):
     against a `/`, quoted alone, under bash's `globstar`, or handed on as an argument, a path
     part or after a variable; a JSDoc `/**`, `**kwargs` and Markdown bold do not. A glob that is
     not a literal, a lister that calls itself (or through a helper that lists), a loop that grows
     the queue it walks, git asked for the tree, and a tool that reads a tree (`grep -r`, `cp -r`,
     `tar c`, `rg`, ESLint, Vitest, `npm run`, ...) started from a shell or a process walk too;
  d) P is a money module (MONEY_MODULES, the mutation run's list) and T reaches any money module,
     or T is in the mutation run's focused money selection: money code runs its tests in full.
  e) P is under `.github/` and a reached file outside `backend/app/` spells `.github` — the test,
     or a script it runs, reads a workflow, a template or the directory. Every reader runs for
     every `.github/` path: no list of readers to keep, so a new reader is never left out.
A family (FAMILIES: the migration, installer and CI-selection tests that list directories)
narrows (c) for its members: a member skips (c) only when every changed path matches its family's
`unreached` globs and every listing node its run reaches is one its own `scanners` entry names;
(a), (b), (d) and (e) still hold. A file that does not load narrows nothing; the reason says per family why it runs.

WHAT IT CANNOT SEE, stated: a file reached only through a name built from pieces none of which is
the file's stem, by a test that lists no directory; code a non-Python, non-shell runtime loads
(`.ts`) beyond the file a test names; a test that reads the network. Rule 3 keeps the app's own
data out of that hole. The full run on `main` with coverage is the net under all of it, and a red
`main` is fixed first (ci-health pages on it).

Used by `scripts/ci_scope.py` on a pull request (its `pick`, `matrix` and `files` answers). By hand,
from the repository root:
    python3 scripts/backend_test_select.py [--base REF] [--head REF]   # what HEAD^1..HEAD selects
    python3 scripts/backend_test_select.py --worktree   # what the uncommitted change selects
The working-tree mode (`select_worktree`) is what `scripts/run_changed_tests.py` and the Stop hook
run: the same rules over committed, staged, unstaged and untracked paths against the branch's
merge base with origin/main (HEAD when there is none).
    BACKEND_FILES='<json>' BACKEND_SKIP='<json>' python3 scripts/backend_test_select.py --split K/N
                                                                # a CI shard's files
CI TOOLING (scripts/ci_tooling_tests.json): the tests of the workflows and CI scripts leave a pull request's or
merge group's shards when no changed path is CI tooling (ci_tooling_skip, `skip` of ci_scope.py).
"""

from __future__ import annotations

import ast
import fnmatch
import importlib.util
import itertools
import json
import math
import os
import re
import statistics
import subprocess
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parent.parent
BACKEND = "backend/"
WEIGHTS = ROOT / "backend" / "tests" / "shard-weights.json"
PYPROJECT = ROOT / "backend" / "pyproject.toml"
FAMILIES = ROOT / "scripts" / "backend_test_families.json"

FULL_PREFIXES = (
    "backend/app/core/",
    "backend/alembic/",
    "backend/tests/fixtures/",
)
# Rule 2b. `.github/` holds what the suite runs on (the tools its jobs install, an action they
# use, the jobs themselves) and what a test reads (a workflow, a template). The first is FULL.
GITHUB = ".github/"
GITHUB_FULL_PREFIXES = (".github/requirements/", ".github/actions/")
# The entries the map knows; a path under none of them is FULL until it is placed here.
GITHUB_PLACED = (
    ".github/workflows/",
    ".github/ISSUE_TEMPLATE/",
    ".github/PULL_REQUEST_TEMPLATE.md",
    ".github/FUNDING.yml",
    ".github/allowed_signers",
    ".github/copilot-instructions.md",
    ".github/dependabot.yml",
)
SUITE_WORKFLOW = ".github/workflows/ci.yml"
# The jobs of ci.yml that decide, split or run the backend suite, and the required check on it.
SUITE_JOBS = ("scope", "backend-static", "backend-test", "backend-pick", "backend")
GITHUB_TEXT = ".github"
FULL_FILES = frozenset({
    "backend/alembic.ini",
    "backend/pyproject.toml",
    "backend/uv.lock",
    "backend/.python-version",
    ".python-version",
    "scripts/backend_test_select.py",
    "scripts/ci_scope.py",
    "backend/scripts/shard_tests.py",
    "backend/tests/shard-weights.json",
    "scripts/backend_test_families.json",
})
# The mutation run's money modules (backend/pyproject.toml [tool.mutmut] only_mutate), as paths.
# `core/money` is under rule 2 already. Read from pyproject when it parses; this is the floor.
MONEY_MODULES_FLOOR = frozenset({
    "backend/app/services/money_agg.py",
    "backend/app/services/fx.py",
    "backend/app/services/transfer_matcher.py",
    "backend/app/services/forecast.py",
    "backend/app/core/money.py",
})
CODE_SUFFIXES = (".py", ".sh", ".bash", ".mjs", ".js", ".cjs")
# Listing. A RECURSIVE listing (the tree, `rglob`, `os.walk`, `find`, a `**` glob) can reach any
# file; a FLAT one (`iterdir`, `listdir`, `glob("x/*")`) reaches the files of one directory, so it
# counts for a changed path whose directory's name the test's reach spells somewhere. In Python the
# calls and the strings; in shell and JS the uncommented text.
# A `**` is a glob's only where a glob writes it, against a `/` (`src/**/*.ts`, `**/.env`,
# `docs/**`): a JSDoc `/**`, an exponent, `**kwargs` and Markdown bold walk nothing (#2410). On
# doubt it still walks: a quoted `**` alone, a `**` at the edge of a pattern built from a variable
# (`f"{src}/**"`, `os.path.join(root, "**")`, `root / "**"`), bash's `globstar`, a glob whose
# pattern is not a literal (Python and JS), git asked for the whole tree, a recursive grep, ls or
# copy, a tool that reads a source tree (ESLint, tsc, Vite, `npm run build`), a function that calls
# itself in a module that lists, a loop that grows the queue it walks, and in JS a listing that
# tests what it lists for a directory.
TREE_CALLS = frozenset({"rglob", "walk", "fwalk", "copytree", "walk_packages", "make_archive"})
DIR_CALLS = frozenset({"glob", "iglob", "iterdir", "listdir", "scandir", "readdir", "readdirSync",
                       "opendir", "opendirSync"})
GLOB_CALLS = frozenset({"glob", "iglob"})
LIST_CALLS = frozenset({"iterdir", "listdir", "scandir", "glob", "iglob"})
DIR_TEST = frozenset({"is_dir", "isdir"})
QUEUE_CALLS = frozenset({"append", "appendleft", "extend", "extendleft", "insert", "add", "put",
                         "heappush"})
GIT_TREE = frozenset({"ls-files", "ls-tree", "grep", "archive"})
# An argument list (`["grep", "-rn", ...]`) walks by the program it starts (its first word, or any
# word after a launcher or a path that is not a literal) and a flag: a tool that walks whatever it
# is given, one that walks with a flag, and one that reads a whole source tree.
LAUNCHERS = frozenset({"npx", "pnpm", "yarn", "bunx", "exec", "sudo", "env", "time", "xargs"})
ARGV_TREE = frozenset({"rg", "du", "rsync", "find", "eslint", "tsc", "vite", "vitest", "prettier",
                       "playwright", "knip"})
ARGV_FLAG = {"grep": re.compile(r"^-[A-Za-z]*[rR]|^--(?:dereference-)?recursive$"),
             "ls": re.compile(r"^-[A-Za-z]*R|^--recursive$"),
             "cp": re.compile(r"^-[A-Za-z]*[rRa]|^--(?:recursive|archive)$"),
             "zip": re.compile(r"^-[A-Za-z]*r|^--recurse"),
             "tar": re.compile(r"^-[A-Za-z]*c|^[cvzjJf]*c[cvzjJf]*$|^--create$"),
             "npm": re.compile(r"^(?:run|run-script|build|test|exec)$"),
             "next": re.compile(r"^(?:build|lint|dev)$")}
TREE_TEXT = re.compile(
    r"ls-files|ls-tree|\bgit\s(?:[^\n|;&]*\s)?(?:grep|archive)\b|\bgrep\b[^\n|;&]*\s-[A-Za-z]*[rR]"
    r"|\bls\b[^\n|;&]*\s-[A-Za-z]*R|rglob\(|os\.walk\(|copytree\(|(?:^|[\s;|&(`\"'])find\s|recursive"
    r"|(?<!\*)\*\*/|[^\s/*]/\*\*|[\"'`]\*\*[\"'`]|globstar"
)
# A command that reads a source tree, where a command starts: a shell line, a Python string; in
# Python with an argument after it, so a tool's name alone (`"vitest"`, a suite's) is data.
# A flag group runs on past its letter (`tar -czf`, `cp -rf`), and npm or a launcher may take
# options first (`npm --prefix frontend run build`, `npx --yes eslint`). An option is one dash and
# then its word, so a second dash has one reading and a long run of dashes takes linear time.
CMD_TREE = re.compile(
    r"(?:^|[;&|(`{!]|\$\(|\b(?:if|while|until|then|do|else|exec|xargs|time|env|npx|sudo)\b)[ \t]*"
    r"(?:-[\w-]+(?:=\S*)?[ \t]+)*(?:[A-Za-z_]\w*=\S*[ \t]+)*(?:\S*/)?"
    r"(?:rg|du|rsync|eslint|tsc|vite|vitest|prettier|playwright|knip|next[ \t]+(?:build|lint|dev)"
    r"|npm[ \t]+(?:-\S+(?:[ \t]+[^-\s]\S*)?[ \t]+)*(?:run|run-script|build|test|exec)"
    r"|cp(?:[ \t]+-\S+)*?[ \t]+(?:-[A-Za-z]*[rRa][A-Za-z]*|--(?:recursive|archive))"
    r"|tar[ \t]+-?[A-Za-z]*c[A-Za-z]*|zip(?:[ \t]+-\S+)*?[ \t]+-[A-Za-z]*r[A-Za-z]*)(?=[ \t]|$)", re.M)
CMD_TREE_ARGS = re.compile(CMD_TREE.pattern.replace("(?=[ \\t]|$)", "(?=[ \\t]+\\S)"), re.M)
# JS: a listing that stats or types what it lists descends into the directories it finds, and a
# process that starts a tool which reads a whole source tree (ESLint over `src`, a Vite server)
# reads files it never names.
JS_LIST = re.compile(r"\b(?:readdir|opendir)")
JS_DESCEND = re.compile(r"isDirectory|\bl?stat(?:Sync)?\(|withFileTypes|recursive")
JS_SPAWN = re.compile(r"\b(?:spawn|exec|execFile|fork)(?:Sync)?\(")
JS_TREE_TOOL = re.compile(
    r"[\"'`/\s](?:eslint|tsc|vite|vitest|prettier|playwright|knip)[\"'`\s/.]"
    r"|\bnext[\s\"',]+(?:build|lint|dev)\b|\bnpm[\s\"',]+(?:[^\s\"',]+[\s\"',]+)*?(?:run|test)\b")
# A JS glob whose pattern is not one quoted literal (a variable, a template, an array) may walk.
JS_GLOB = re.compile(
    r"\b(?:glob|globSync|globStream|globIterate|globby|globbySync|fg|fastGlob|Glob)"
    r"(?:\.(?:sync|stream|async|globSync|globStream))?\(\s*(?![\"'][^\"'\n]*[\"']\s*[,)])")
# Python joins its string literals without their quotes, so a `**` handed to a process (`rg -g **`,
# `os.path.join(root, "**")`, `f"{src}/**"`) shows as a string edge; prose `**` stays out.
PROC_CALLS = frozenset({"run", "Popen", "check_output", "check_call", "call", "system", "popen",
                        "getoutput", "getstatusoutput", "create_subprocess_exec",
                        "create_subprocess_shell"})
# Calls that take a program's words as their arguments, not as one list.
ARGV_CALLS = frozenset({"create_subprocess_exec", "execl", "execlp", "spawnl", "spawnlp"})
STAR_EDGE = re.compile(r"^\*\*$|^/\*\*|/\*\*$", re.M)
# A `**` handed on as a pattern: alone, or after a directory (`"src/**"`), as an argument, an item
# of a list or a path's part; and `/**` right after a variable in an f-string or a `+`. A bare
# `"/**"` (a JSDoc writer) and `f"**{x}**"` (bold) walk nothing.
STAR_ARG = re.compile(r"^\*\*$|[^\s/*]/\*\*$")
STAR_AFTER = re.compile(r"^/\*\*")
# A path to a tool that reads a source tree (`frontend / "node_modules" / ".bin" / "vitest"`), in a
# module that starts a process: the argument list names it by a variable.
TOOL_PATH = re.compile(r"(?:^|/)(?:rg|eslint|tsc|vite|vitest|prettier|playwright|knip|next)(?:\.[cm]?js)?$")
DIR_TEXT = re.compile(
    r"\.glob\(|\bglob\.i?glob|\.iterdir\(|\blistdir\(|\bscandir\(|\breaddir|\bopendir|/\*|^\*|[\s\"']\*\.",
    re.M,
)
TOKEN = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.\-]*")
WORD = re.compile(r"[A-Za-z0-9_\-]+")
DOTTED = re.compile(r"^(?:app|tests|scripts)(?:\.[A-Za-z_][A-Za-z0-9_]*)+$")
MAX_TEXT = 2_000_000
PER_SHARD = 320  # test files per pull-request shard; four at most (the full run's count)
MAX_SHARDS = 4


class Full(Exception):
    """Raised with the reason the whole suite runs."""


@dataclass
class Node:
    path: str
    text: str
    imports: set[str] = field(default_factory=set)  # dotted / bare module names
    mentions: set[str] = field(default_factory=set)  # tokens of `code`
    idents: set[str] = field(default_factory=set)  # Python: every name, parameter and attribute
    scans_tree: bool = False  # a recursive listing (rule c)
    scans_dir: bool = False  # a flat listing of one directory (rule c)
    code: str = ""  # what can name a file: string literals (Python), uncommented lines (shell, JS)


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True,
                          check=True).stdout


def module_name(path: str) -> str | None:
    """The importable name of a tracked .py file, as tests import it."""
    if not path.endswith(".py"):
        return None
    if path.startswith(BACKEND):
        rel = path[len(BACKEND):-3]
        parts = rel.split("/")
        if parts[0] not in ("app", "tests", "scripts"):
            return parts[-1] if len(parts) == 1 else None
        if parts[-1] == "__init__":
            parts = parts[:-1]
        return ".".join(parts)
    return None


def bare_name(path: str) -> str | None:
    """A script outside backend/, or in backend/scripts/, is imported by its stem once its
    directory is on sys.path (`from check_api_docs import ...`)."""
    if path.endswith(".py") and (not path.startswith(BACKEND) or path.startswith("backend/scripts/")):
        return Path(path).stem
    return None


# ONE SLOT, the last tree walked. Its readers run one after the other per file, so one slot is
# every hit there is; a cache per tree kept all ~1900 parsed modules alive (each walk holds its own
# tree), 929 MB against 278 MB at its peak, under the pytest the runner then starts.
_LAST_WALK: list[tuple[ast.AST, list[ast.AST]]] = []


def _walk(tree: ast.AST) -> list[ast.AST]:
    """`ast.walk(tree)`, once per tree. Five readings of every parsed file each walked it on their
    own, and the walks were four fifths of the selection's 11-13 s (profiled, 14 October 2026):
    the price the Stop hook pays before the first test (`scripts/run_changed_tests.py`)."""
    if not _LAST_WALK or _LAST_WALK[0][0] is not tree:
        _LAST_WALK[:] = [(tree, list(ast.walk(tree)))]
    return _LAST_WALK[0][1]


def _docstrings(tree: ast.AST) -> set[int]:
    out: set[int] = set()
    for node in _walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                out.add(id(body[0].value))
    return out


def _strings(tree: ast.AST) -> str:
    """Every string literal of a module but its docstrings: what code can open or run."""
    skip = _docstrings(tree)
    return "\n".join(n.value for n in _walk(tree)
                     if isinstance(n, ast.Constant) and isinstance(n.value, str)
                     and id(n) not in skip)


def _whole_strings(tree: ast.AST) -> str:
    """`_strings` without an f-string's literal pieces: the `**` of `f"**{label}**"` is Markdown
    bold, and an f-string's glob is `_walks_tree`'s (`f"{src}/**"`)."""
    pieces = {id(v) for n in _walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values}
    skip = _docstrings(tree) | pieces
    return "\n".join(n.value for n in _walk(tree)
                     if isinstance(n, ast.Constant) and isinstance(n.value, str)
                     and id(n) not in skip)


def _idents(tree: ast.AST) -> set[str]:
    out: set[str] = set()
    for n in _walk(tree):
        if isinstance(n, ast.Name):
            out.add(n.id)
        elif isinstance(n, ast.arg):
            out.add(n.arg)
        elif isinstance(n, ast.Attribute):
            out.add(n.attr)
    return out


def _calls(tree: ast.AST) -> set[str]:
    out: set[str] = set()
    for n in _walk(tree):
        if isinstance(n, ast.Call):
            f = n.func
            out.add(f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else "")
    return out


def _own_calls(node: ast.AST) -> set[str]:
    """The names a function or a loop calls, its own subtree only (not `_walk`'s cached tree)."""
    return {c.func.attr if isinstance(c.func, ast.Attribute) else getattr(c.func, "id", "")
            for c in ast.walk(node) if isinstance(c, ast.Call)}


def _star(e: ast.AST, pattern: re.Pattern[str] = STAR_ARG) -> bool:
    return isinstance(e, ast.Constant) and isinstance(e.value, str) and bool(pattern.search(e.value))


_GROWN = (ast.List, ast.Tuple, ast.Set, ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.Call)


def _name(e: ast.AST) -> str | None:
    return e.id if isinstance(e, ast.Name) else e.attr if isinstance(e, ast.Attribute) else None


def _queued(n: ast.AST, queue: str | None = None) -> bool:
    """`n` queues onto `queue` (any name when None): `queue.append(...)`, `queue += [...]`; a counter's
    `i += 1` queues nothing."""
    if isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", "")) == "heappush" and n.args:
        target: ast.AST = n.args[0]
    elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in QUEUE_CALLS:
        target = n.func.value
    elif isinstance(n, ast.AugAssign) and isinstance(n.value, _GROWN):
        target = n.target
    elif (isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.value, ast.BinOp)
          and isinstance(n.value.op, ast.Add) and isinstance(n.value.right, _GROWN)
          and _name(n.targets[0]) is not None and _name(n.targets[0]) == _name(n.value.left)):
        target = n.targets[0]  # `todo = todo + [...]`
    else:
        return False
    # `(out if e.is_file() else todo).append(...)` queues onto either branch; `self.todo` by its name.
    targets = [target.body, target.orelse] if isinstance(target, ast.IfExp) else [target]
    return any(isinstance(t, (ast.Name, ast.Attribute))
               and queue in (None, t.id if isinstance(t, ast.Name) else t.attr) for t in targets)


def _grows(body: list[ast.stmt], queue: str) -> bool:
    return any(_queued(m, queue) for b in body for m in ast.walk(b))


def _argv_walks(elts: list[ast.expr], words_of_module: frozenset[str] = frozenset()) -> bool:
    words = [e.value if isinstance(e, ast.Constant) and isinstance(e.value, str) else None for e in elts]
    head = words[:1]
    if words and (words[0] is None or words[0].rsplit("/", 1)[-1] in LAUNCHERS):
        # `npx --yes eslint`, `env X=1 rg`, `[sys.executable, "-m", ...]`: any word may be the program.
        head = [w for w in words if w and not w.startswith("-") and "=" not in w]
    progs = {w.rsplit("/", 1)[-1] for w in head if w}
    rest = {w for w in words if w}
    if "git" in progs:
        command = _git_command(words)
        # `["git", *args]`: a wrapper walks when the module hands it a whole-tree command.
        if command in GIT_TREE or command is None and words_of_module & GIT_TREE:
            return True
    if progs & ARGV_TREE:
        return True
    return any(tool in progs and any(flag.search(w) for w in rest) for tool, flag in ARGV_FLAG.items())


def _git_command(words: list[str | None]) -> str | None:
    """git's command in an argument list: the first word after `git` that is no option (`-C dir`
    and `-c key=value` take the next word along); None when it is not a literal."""
    at = next(i for i, w in enumerate(words) if w and w.rsplit("/", 1)[-1] == "git")
    skip = False
    for w in words[at + 1:]:
        if skip:
            skip = False
        elif w in ("-C", "-c", "--git-dir", "--work-tree", "--namespace"):
            skip = True
        elif w is None:
            return None
        elif not w.startswith("-"):
            return w
    return ""


def _listers(tree: ast.AST) -> set[str]:
    """The module's functions that list a directory themselves."""
    return {n.name for n in _walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            and _own_calls(n) & LIST_CALLS}


def _walks_tree(tree: ast.AST, calls: set[str]) -> bool:
    """A recursive listing by its calls: `rglob`, `os.walk` (not `ast.walk`), `copytree`, a glob
    with `**` or a pattern that is not a literal, a `**` handed on after a variable, an argument
    list that walks (git's whole-tree commands, `grep -r`, `rg`, ESLint) or a path to such a tool
    in a module that starts a process, a function that calls
    itself in a module that lists, and a loop that grows the queue it walks or lists, tests for a
    directory and queues (a worklist walk)."""
    lists = LIST_CALLS | _listers(tree) if calls & LIST_CALLS else frozenset()
    words = frozenset(n.value for n in _walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str))
    for n in _walk(tree):
        if isinstance(n, ast.Call):
            f = n.func
            name = f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""
            if name in TREE_CALLS and not (
                name == "walk" and isinstance(f, ast.Attribute)
                and isinstance(f.value, ast.Name) and f.value.id == "ast"
            ):
                return True
            if name in GLOB_CALLS:
                pattern = [*n.args[:1], *(k.value for k in n.keywords
                                          if k.arg in ("pattern", "pathname"))]
                if any(not (isinstance(p, ast.Constant) and isinstance(p.value, str))
                       or "**" in p.value for p in pattern):
                    return True
            if any(_star(a) for a in (*n.args, *(k.value for k in n.keywords))):
                return True
            if name in ARGV_CALLS and _argv_walks(list(n.args), words):
                return True
        elif isinstance(n, (ast.List, ast.Tuple, ast.Set)):
            if any(_star(e) for e in n.elts):
                return True
            if _argv_walks(n.elts, words):
                return True
        elif isinstance(n, ast.BinOp):
            if isinstance(n.op, ast.Div) and (_star(n.left) or _star(n.right)):
                return True
            if isinstance(n.op, ast.Div) and calls & PROC_CALLS and _star(n.right, TOOL_PATH):
                return True
            if (isinstance(n.op, ast.Add) and not isinstance(n.left, ast.Constant)
                    and _star(n.right, STAR_AFTER)):
                return True
        elif isinstance(n, ast.JoinedStr):
            if any(isinstance(a, ast.FormattedValue) and _star(b, STAR_AFTER)
                   for a, b in itertools.pairwise(n.values)):
                return True
        elif isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in calls and lists:
            own = _own_calls(n)
            if n.name in own and own & lists:
                return True
        elif isinstance(n, ast.For) and lists and isinstance(n.iter, (ast.Name, ast.Attribute)):
            queue = n.iter.id if isinstance(n.iter, ast.Name) else n.iter.attr
            if _own_calls(n) & lists and _grows(n.body, queue):
                return True
        elif isinstance(n, ast.While) and lists:
            own = _own_calls(n)
            tested = {q.id if isinstance(q, ast.Name) else q.attr for q in ast.walk(n.test)
                      if isinstance(q, (ast.Name, ast.Attribute))}
            if own & lists and any(_grows(n.body, q) for q in tested):
                return True
            if own & lists and own & DIR_TEST and any(_queued(m) for b in n.body for m in ast.walk(b)):
                return True
    return False


_COMMENT = re.compile(r"^\s*(?:#|//).*$", re.M)


def _imports(path: str, tree: ast.AST) -> set[str]:
    pkg = (module_name(path) or "").split(".")
    if not path.endswith("__init__.py"):
        pkg = pkg[:-1]
    out: set[str] = set()
    for node in _walk(tree):
        if isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                up = pkg[: len(pkg) - (node.level - 1)] if node.level > 1 else pkg
                base = ".".join([*up, base] if base else up)
            if base:
                out.add(base)
            for a in node.names:
                out.add(f"{base}.{a.name}" if base else a.name)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if DOTTED.match(node.value):
                out.add(node.value)
            elif re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", node.value):
                out.add(node.value)  # importlib.import_module("check_x") — resolved bare only
    return out


class Repo:
    def __init__(self, files: Iterable[str]) -> None:
        self.nodes: dict[str, Node] = {}
        self.modules: dict[str, str] = {}
        self.bare: dict[str, list[str]] = {}
        self.basenames: dict[str, list[str]] = {}
        for path in files:
            self.basenames.setdefault(path.rsplit("/", 1)[-1], []).append(path)
            mod = module_name(path)
            if mod:
                self.modules[mod] = path
            bare = bare_name(path)
            if bare:
                self.bare.setdefault(bare, []).append(path)
            full = ROOT / path
            try:
                if full.stat().st_size > MAX_TEXT:
                    continue
                raw = full.read_bytes()
            except OSError:
                continue
            if b"\0" in raw[:8192]:
                continue
            text = raw.decode("utf-8", errors="replace")
            node = Node(path, text)
            if path.endswith(".py"):
                try:
                    tree = ast.parse(text, filename=path)
                except SyntaxError as exc:
                    raise Full(f"{path} does not parse ({exc.msg})") from exc
                node.imports = _imports(path, tree)
                node.idents = _idents(tree)
                node.code = _strings(tree)
                calls = _calls(tree)
                node.scans_tree = bool(
                    TREE_TEXT.search(node.code) or _walks_tree(tree, calls)
                    or (calls & PROC_CALLS and (STAR_EDGE.search(_whole_strings(tree)) or CMD_TREE_ARGS.search(node.code))))
                node.scans_dir = bool(calls & DIR_CALLS or DIR_TEXT.search(node.code))
            elif path.endswith(CODE_SUFFIXES):
                node.code = _COMMENT.sub("", text)
                node.scans_tree = bool(
                    TREE_TEXT.search(node.code)
                    or (JS_LIST.search(node.code) and JS_DESCEND.search(node.code))
                    or (JS_SPAWN.search(node.code) and JS_TREE_TOOL.search(node.code))
                    or JS_GLOB.search(node.code)
                    or (path.endswith((".sh", ".bash")) and CMD_TREE.search(node.code)))
                node.scans_dir = bool(DIR_TEXT.search(node.code))
            else:
                node.code = text
            node.mentions = set(TOKEN.findall(node.code))
            self.nodes[path] = node
        self._edges: dict[str, set[str]] = {}

    def resolve(self, name: str) -> set[str]:
        out: set[str] = set()
        parts = name.split(".")
        if parts[0] in ("app", "tests", "scripts"):
            for i in range(len(parts), 0, -1):
                hit = self.modules.get(".".join(parts[:i]))
                if hit:
                    out.add(hit)
                    break
            for i in range(1, len(parts)):  # the packages' __init__ run first
                hit = self.modules.get(".".join(parts[:i]))
                if hit:
                    out.add(hit)
        else:
            out.update(self.bare.get(parts[0], ()))
            hit = self.modules.get(parts[0])  # a top-level backend/*.py
            if hit:
                out.add(hit)
        return out

    def imported(self, path: str) -> set[str]:
        node = self.nodes.get(path)
        out: set[str] = set()
        if node is not None:
            for name in node.imports:
                out |= self.resolve(name)
        out.discard(path)
        return out

    def named(self, path: str) -> set[str]:
        """Tracked files whose basename a file outside backend/app/ names in its code."""
        node = self.nodes.get(path)
        out: set[str] = set()
        if node is not None and not path.startswith("backend/app/"):
            for token in node.mentions:
                out.update(self.basenames.get(token.rsplit("/", 1)[-1], ()))
        out.discard(path)
        return out

    def edges(self, path: str) -> set[str]:
        if path not in self._edges:
            self._edges[path] = self.imported(path) | self.named(path)
        return self._edges[path]

    def closure(self, starts: Iterable[str], *, skip: frozenset[str] = frozenset(),
                read_only: frozenset[str] = frozenset()) -> tuple[set[str], set[str]]:
        """Every file the starts reach. A file in `read_only` contributes its imports, and the
        files it names only as files read: what they run is not followed (conftest, see REACH).
        Returns (the files run or read through the walk, the files only read)."""
        seen: set[str] = set()
        todo = [s for s in starts if s not in skip]
        leaves: set[str] = set()
        while todo:
            path = todo.pop()
            if path in seen:
                continue
            seen.add(path)
            if not path.endswith(CODE_SUFFIXES):
                continue  # read, not run: what it names is not reached
            if path in read_only:
                nxt = self.imported(path)
                leaves |= self.named(path)
            else:
                nxt = self.edges(path)
            todo.extend(e for e in nxt if e not in seen and e not in skip)
        return seen, leaves - skip - seen


def import_time(text: str | None) -> str | None:
    """What a module runs when it is imported: its AST with every function body emptied and every
    docstring dropped, dumped without positions (so a comment or a moved line is no change). None
    for a module that does not exist or does not parse."""
    if text is None:
        return None
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            node.body = [ast.Pass()]
        elif isinstance(node, (ast.Module, ast.ClassDef)) and node.body:
            first = node.body[0]
            if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                    and isinstance(first.value.value, str)):
                node.body = node.body[1:]
    return ast.dump(tree)


def suite_jobs(text: str | None) -> dict[str, str] | None:
    """ci.yml's text before `jobs:` and of each job in SUITE_JOBS, by name. None when the file is
    missing or not of that shape (no `jobs:`, a suite job missing, a YAML anchor or merge key that
    can carry text from one job into another): the caller runs everything."""
    if text is None or re.search(r"<<:|(?:^|\s)[&*][A-Za-z0-9_-]", text, re.M):
        return None
    head, sep, body = text.partition("\njobs:\n")
    if not sep:
        return None
    parts: dict[str, list[str]] = {"": [head], "jobs:": []}
    name = "jobs:"
    for line in body.splitlines(keepends=True):
        m = re.match(r"^  ([A-Za-z0-9_-]+):\s*(?:#.*)?$", line)
        if m:
            name = m.group(1)
        parts.setdefault(name, []).append(line)
    if not set(SUITE_JOBS) <= set(parts):
        return None
    return {k: "".join(parts[k]) for k in ("", "jobs:", *SUITE_JOBS)}


def github_full(path: str, base_text: Callable[[str], str | None]) -> str | None:
    """Rule 2b: why a `.github/` path runs the whole suite, or None when it selects its readers."""
    if path.startswith(GITHUB_FULL_PREFIXES):
        return "is what the suite's jobs run on"
    if not path.startswith(GITHUB_PLACED):
        return "is under .github/ and the map does not place it"
    if path == SUITE_WORKFLOW:
        target = ROOT / path
        now = suite_jobs(target.read_text(encoding="utf-8") if target.is_file() else None)
        was = suite_jobs(base_text(path))
        if now is None or was is None:
            return "could not be split into its suite jobs"
        if now != was:
            return f"changes the jobs that pick, split or run the suite ({', '.join(SUITE_JOBS)})"
        return None
    target = ROOT / SUITE_WORKFLOW
    jobs = suite_jobs(target.read_text(encoding="utf-8") if target.is_file() else None)
    if jobs is None:
        return f"cannot be judged: {SUITE_WORKFLOW} could not be split into its suite jobs"
    if any(path in text or path[len(GITHUB):] in text for text in jobs.values()):
        return f"is named by the suite's jobs in {SUITE_WORKFLOW}"
    return None


def _base_text(path: str, base: str = "HEAD^1") -> str | None:
    try:
        return _git("show", f"{base}:{path}")
    except subprocess.CalledProcessError:
        return None


def app_fixtures(conftest_text: str) -> set[str]:
    """conftest fixtures built on the app object, transitively over fixture parameters."""
    tree = ast.parse(conftest_text)
    fixtures: dict[str, tuple[set[str], set[str], bool]] = {}
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        is_fixture = any("fixture" in ast.unparse(d) for d in node.decorator_list)
        if not is_fixture:
            continue
        params = {a.arg for a in node.args.args + node.args.kwonlyargs}
        names = {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}
        autouse = any("autouse" in ast.unparse(d) and "True" in ast.unparse(d)
                      for d in node.decorator_list)
        fixtures[node.name] = (params, names, autouse)
    hot = {name for name, (_, names, _) in fixtures.items() if "app" in names}
    grew = True
    while grew:
        grew = False
        for name, (params, _, _) in fixtures.items():
            if name not in hot and params & hot:
                hot.add(name)
                grew = True
    return hot


def autouse_fixtures(conftest_text: str) -> set[str]:
    tree = ast.parse(conftest_text)
    return {n.name for n in tree.body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            and any("autouse" in ast.unparse(d) for d in n.decorator_list)}


def money_paths() -> tuple[frozenset[str], frozenset[str]]:
    """(money module paths, the mutation run's focused test files), from pyproject."""
    modules = set(MONEY_MODULES_FLOOR)
    tests: set[str] = set()
    text = PYPROJECT.read_text(encoding="utf-8")
    section = text.partition("[tool.mutmut]")[2].split("\n[", 1)[0]
    for key, into, prefix in (("only_mutate", modules, "backend/"),
                              ("pytest_add_cli_args_test_selection", tests, "")):
        m = re.search(rf"^{key}\s*=\s*\[(.*?)^\]", section, re.S | re.M)
        if m:
            into.update(prefix + s for s in re.findall(r'"([^"]+)"', m.group(1)))
    return frozenset(modules), frozenset(t for t in tests if t.startswith("tests/"))


# What pytest collects by default (`python_files`, which pyproject does not change).
PYTEST_FILE = re.compile(r"^(?:test_.*|.*_test)\.py$")


def _shard_tests() -> ModuleType:
    """backend/scripts/shard_tests.py, which holds the suite's one list (#2414). A file that does
    not load stops this script: CI's scope then fails, and a failed scope runs the whole suite."""
    path = Path(__file__).resolve().parent.parent / "backend" / "scripts" / "shard_tests.py"
    name = "_backend_shard_tests"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # as an import would: a dataclass or a pickle in it then still loads
    spec.loader.exec_module(module)
    return module


SHARD_TESTS = _shard_tests()


def suite_files() -> list[str]:
    """What shard_tests.py splits: every file pytest collects from backend/ (its `python_files`
    under its `testpaths`), as `tests/test_x.py`, nested ones and `*_test.py` included."""
    files: list[str] = SHARD_TESTS.suite_files(ROOT / "backend")
    return files


# Paths no family may call unreached: the app, the tests, the scripts and the install and update
# scripts (a glob such as `*` would otherwise narrow everything).
NEVER_UNREACHED = ("backend/app/x.py", "backend/tests/test_x.py", "scripts/x.py", "scripts/x.sh",
                   "install.sh", "landing/public/install.sh")


@dataclass(frozen=True)
class Family:
    name: str
    tests: frozenset[str]
    unreached: tuple[str, ...]
    scanners: dict[str, frozenset[str]]


def load_families(path: Path | None = None) -> list[Family]:
    """The families file. Raises on anything unexpected; the caller then narrows nothing."""
    data = json.loads((path or FAMILIES).read_text(encoding="utf-8"))
    families: list[Family] = []
    seen: set[str] = set()
    for name, f in data["families"].items():
        tests, unreached, scanners = f["tests"], f["unreached"], f["scanners"]
        if not all(isinstance(v, list) and v and all(isinstance(x, str) and x for x in v)
                   for v in (tests, unreached, *scanners.values())):
            raise ValueError(f"{name}: tests, unreached and each member's scanners must be paths")
        if sorted(scanners) != sorted(tests):
            raise ValueError(f"{name}: scanners must name the listing nodes of each member, no other")
        reaching = [p for p in (*FULL_FILES, *NEVER_UNREACHED)
                    if any(fnmatch.fnmatchcase(p, g) for g in unreached)]
        if reaching:
            raise ValueError(f"{name}: an unreached glob matches {reaching[0]}")
        if any(not t.startswith("tests/test_") for t in tests) or seen & set(tests):
            raise ValueError(f"{name}: a member is not tests/test_*.py or is in two families")
        seen |= set(tests)
        families.append(Family(name, frozenset(tests), tuple(unreached),
                               {t: frozenset(v) for t, v in scanners.items()}))
    return families


def narrowing(changed: list[str], path: Path | None = None) -> tuple[dict[str, Family], list[str]]:
    """The members that may skip rule (c) for `changed`, and a note per family for the log."""
    try:
        families = load_families(path)
    except Exception as exc:  # noqa: BLE001 — any doubt narrows nothing
        return {}, [f"families not used ({type(exc).__name__}: {exc}), the listing rule holds for all"]
    members: dict[str, Family] = {}
    notes: list[str] = []
    for fam in families:
        reach = next((p for p in changed
                      if not any(fnmatch.fnmatchcase(p, g) for g in fam.unreached)), None)
        if reach is None:
            members.update(dict.fromkeys(fam.tests, fam))
        else:
            notes.append(f"{fam.name} runs ({reach} is not on its unreached list)")
    return members, notes


@dataclass(frozen=True)
class Answer:
    full: bool
    reason: str
    files: tuple[str, ...]
    failed: bool = False  # rule 5: the selection itself failed, so nothing about it is certain


# CI TOOLING (16 October 2026). The tests of the workflows and of the CI scripts: ~610 items that
# read `.github/`, `scripts/`, `.claude/` and `backend/scripts/`, and no app code. A pull request or
# merge group that changes none of CI_TOOLING_TRIGGERS and none of these files leaves them out of
# its backend shards, the whole-suite answer of a protected path included; any doubt (the diff
# unknown or empty, the selection failed) runs them. The full run with coverage on `main` and
# nightly runs them always (shard_tests.py, which knows nothing of this list).
CI_TOOLING = ROOT / "scripts" / "ci_tooling_tests.json"


def ci_tooling_tests() -> tuple[str, ...]:
    """The CI-tooling test files, `tests/test_*.py`; empty when the list does not load (then none is
    left out)."""
    try:
        tests = json.loads(CI_TOOLING.read_text(encoding="utf-8"))["tests"]
    except (OSError, ValueError, KeyError, TypeError):
        return ()
    if not isinstance(tests, list) or not all(isinstance(t, str) for t in tests):
        return ()
    return tuple(tests)


# What those tests read beyond themselves, by prefix or by name: a change to any of it runs them.
CI_TOOLING_TRIGGERS = (
    ".github/",
    ".claude/",
    "scripts/",
    "backend/scripts/",
    "backend/tests/conftest.py",
    "backend/tests/shard-weights.json",
    "backend/pyproject.toml",
    "backend/uv.lock",
    "frontend/vitest.config.mts",
)


def ci_tooling_skip(changed: list[str] | None, answer: Answer | None = None) -> tuple[str, ...]:
    """The CI-tooling test files a pull request or merge group may leave out: all of them when its
    diff is known, the selection did not fail, and no changed path is CI tooling; none otherwise."""
    if not changed or (answer is not None and answer.failed):
        return ()
    tooling = ci_tooling_tests()
    own = {f"{BACKEND}{t}" for t in tooling}
    if any(not p or p.startswith(CI_TOOLING_TRIGGERS) or p in own for p in changed):
        return ()
    suite = set(suite_files())
    return tuple(t for t in tooling if t in suite)


def select(changed: list[str] | None, tracked: list[str] | None = None,
           base_text: Callable[[str], str | None] = _base_text) -> Answer:
    """The rules above. `changed` is None when the diff could not be read; `base_text` reads a
    path as the base had it (None: it did not exist)."""
    suite = suite_files()
    try:
        return _select(changed, tracked, suite, base_text)
    except Full as exc:
        return Answer(True, str(exc), tuple(suite))
    except Exception as exc:  # noqa: BLE001 — rule 5: any doubt runs everything
        return Answer(True, f"the selection failed ({type(exc).__name__}: {exc})", tuple(suite),
                      failed=True)


CONFTEST = "backend/tests/conftest.py"


def _outside(repo: Repo, start: str, base_run: set[str]) -> tuple[set[str], set[str], list[Node]]:
    """What a test runs and reads, and the nodes it runs outside the app, which can name or list a
    file. conftest is judged by its fixtures (APP_FIXTURES) and module-level imports, not by every
    string it holds."""
    run, read = repo.closure([start], read_only=frozenset({CONFTEST}))
    run |= base_run
    outside = [repo.nodes[r] for r in run
               if r in repo.nodes and r != CONFTEST and not r.startswith("backend/app/")]
    return run, read, outside


def member_listers(tests: Iterable[str]) -> dict[str, frozenset[str]]:
    """The listing nodes each of `tests` runs, on the checkout: a family's `scanners` per member."""
    repo = Repo([t for t in _git("ls-files", "-z").split("\0") if t])
    main = repo.modules["app.main"]
    base_run, _ = repo.closure([CONFTEST], skip=frozenset({main}), read_only=frozenset({CONFTEST}))
    return {rel: frozenset(n.path for n in _outside(repo, f"{BACKEND}{rel}",
                                                    base_run)[2] if n.scans_tree or n.scans_dir)
            for rel in tests}


def _select(changed: list[str] | None, tracked: list[str] | None, suite: list[str],
            base_text: Callable[[str], str | None]) -> Answer:
    if changed is None:
        raise Full("the diff could not be read")
    changed = sorted({p for p in changed if p})
    if not changed:
        raise Full("the diff is empty")
    for p in changed:
        if p in FULL_FILES or p.startswith(FULL_PREFIXES) or p.rsplit("/", 1)[-1] == "conftest.py":
            raise Full(f"{p} is on the always-full list")
        if p.startswith(GITHUB):
            why = github_full(p, base_text)
            if why:
                raise Full(f"{p} {why}")
        if p.startswith(BACKEND) and not (
            p.endswith(".py") and p.startswith(("backend/app/", "backend/tests/", "backend/scripts/"))
        ):
            raise Full(f"{p} is under backend/ and no rule maps it")
    if tracked is None:
        tracked = _git("ls-files", "-z").split("\0")
    repo = Repo([t for t in tracked if t])
    conftest = CONFTEST
    ctext = repo.nodes[conftest].text
    hot = app_fixtures(ctext)
    if hot & autouse_fixtures(ctext):
        raise Full(f"an autouse conftest fixture uses the app ({sorted(hot & autouse_fixtures(ctext))})")
    main = repo.modules["app.main"]
    hub, _ = repo.closure([main])
    # Rule 4: what conftest runs under every test, app.main counted per test instead.
    base_run, base_read = repo.closure([conftest], skip=frozenset({main}),
                                       read_only=frozenset({conftest}))
    base = base_run | base_read
    for p in changed:
        if p in base:
            raise Full(f"{p} runs under every test (conftest reaches it)")
        if p.endswith(".py") and p.startswith("backend/app/") and (p in hub or p not in repo.nodes):
            now = repo.nodes[p].text if p in repo.nodes else None
            if now is None or import_time(now) != import_time(base_text(p)):
                raise Full(f"{p} changes what runs at import, and conftest imports app.main, "
                           "which reaches it, under every test")
    money, money_tests = money_paths()
    money_changed = any(p in money for p in changed)
    github_changed = any(p.startswith(GITHUB) for p in changed)
    present = set(repo.nodes) | set(tracked)
    narrow, notes = narrowing(changed)
    unlisted: dict[str, list[str]] = {}
    selected: set[str] = set()
    for rel in suite:
        start = f"{BACKEND}{rel}"
        run, read, outside = _outside(repo, start, base_run)
        reach = run | read | base_read
        # A fixture is asked for by a parameter's name, or by a string (`usefixtures`,
        # `getfixturevalue`).
        if any(hot & (n.idents | n.mentions) or "app.main" in n.imports for n in outside):
            reach |= hub
        fam = narrow.get(rel)
        listers = {n.path for n in outside if n.scans_tree or n.scans_dir}
        if fam is not None and not listers <= fam.scanners[rel]:
            unlisted.setdefault(fam.name, []).append(f"{rel} ({min(listers - fam.scanners[rel])})")
            fam = None
        if fam is None and any(n.scans_tree for n in outside):
            selected.add(rel)  # (c), recursive
            continue
        words: set[str] = set()
        for n in outside:
            words.update(WORD.findall(n.code))
        if fam is None and any(n.scans_dir for n in outside) and any(
            p.rsplit("/", 2)[-2] in words if "/" in p else True for p in changed
        ):
            selected.add(rel)  # (c), the directory of a changed path
            continue
        if money_changed and (reach & money or rel in money_tests):
            selected.add(rel)  # (d)
            continue
        if github_changed and any(GITHUB_TEXT in n.code for n in outside):
            selected.add(rel)  # (e)
            continue
        for p in changed:
            name = p.rsplit("/", 1)[-1]
            stem = name.split(".", 1)[0]
            if p in present and p in reach:
                selected.add(rel)  # (a)
                break
            if p not in present:
                mod = module_name(p)
                tokens = {name, stem, mod or name}
                if any(tokens & repo.nodes[r].mentions
                       or (mod and any(i == mod or i.startswith(f"{mod}.")
                                       for i in repo.nodes[r].imports))
                       for r in reach if r in repo.nodes):
                    selected.add(rel)  # (a), deleted
                    break
            if stem in words:
                selected.add(rel)  # (b)
                break
    files = tuple(sorted(selected))
    for name in sorted({f.name for f in narrow.values()}):
        tests = {t for t, f in narrow.items() if f.name == name}
        note = (f"{name} skips the listing rule (every changed path is on its unreached list): "
                f"{len(tests - selected)} of {len(tests)} not selected")
        if name in unlisted:
            note += (f", {len(unlisted[name])} list through a node their own entry does not name and run: "
                     f"{', '.join(unlisted[name])}")
        notes.append(note)
    return Answer(False, f"{len(files)} of {len(suite)} test files reach the change "
                         f"({len(changed)} path(s)); families: {'; '.join(notes)}", files)


def shard_count(answer: Answer) -> int:
    if answer.full:
        return MAX_SHARDS
    return min(MAX_SHARDS, math.ceil(len(answer.files) / PER_SHARD))


def shard_of(files: Iterable[str], total: int, index: int) -> list[str]:
    """The same greedy split by measured weight as shard_tests.py, over the selected files."""
    known: dict[str, float] = {}
    if WEIGHTS.is_file():
        known = json.loads(WEIGHTS.read_text(encoding="utf-8")).get("files", {})
    median = statistics.median(known.values()) if known else 1.0
    bins: list[list[str]] = [[] for _ in range(total)]
    loads = [0.0] * total
    for f in sorted(files, key=lambda f: (-known.get(f, median), f)):
        i = loads.index(min(loads))
        bins[i].append(f)
        loads[i] += known.get(f, median)
    return sorted(bins[index - 1])


def changed_paths(base: str, head: str) -> list[str] | None:
    try:
        return [p for p in _git("-c", "core.quotePath=false", "diff", "--name-only", "-z",
                                "--no-renames", base, head).split("\0") if p]
    except subprocess.CalledProcessError:
        return None


def worktree_base() -> str:
    """What the working-tree mode compares with: where this branch left main
    (`git merge-base HEAD origin/main`), so a change committed earlier in the same turn is still
    measured; HEAD when there is no origin/main to ask. A stale origin/main only widens the diff."""
    try:
        return _git("merge-base", "HEAD", "origin/main").strip() or "HEAD"
    except (subprocess.CalledProcessError, OSError):
        return "HEAD"


def worktree_changes(base: str = "HEAD") -> list[str] | None:
    """THE WORKING-TREE MODE's diff: every path that differs from `base` before anything is
    pushed — committed since `base`, staged, unstaged and untracked (not ignored) — for the Stop
    hook and `scripts/run_changed_tests.py`. None when git cannot answer (rule 1: the whole
    suite)."""
    try:
        diff = _git("-c", "core.quotePath=false", "diff", "--name-only", "-z", "--no-renames", base)
        new = _git("-c", "core.quotePath=false", "ls-files", "-z", "--others", "--exclude-standard")
    except (subprocess.CalledProcessError, OSError):
        return None
    return sorted({p for p in (diff + new).split("\0") if p})


def worktree_files() -> list[str]:
    """The tree the working-tree mode judges: what is on disk now, tracked or untracked but not
    ignored. A new test file or module counts before it is added; a deleted one does not, as a
    deleted file is absent from the head of a pull request."""
    out = _git("ls-files", "-z", "--cached", "--others", "--exclude-standard")
    return sorted({p for p in out.split("\0") if p and os.path.lexists(ROOT / p)})


def select_worktree(base: str = "HEAD", changed: list[str] | None = None) -> Answer:
    """The rules above over the working tree against `base` (`worktree_base()` for the hook):
    rule 4b compares with `base`, where the pull-request mode compares with HEAD^1, because the
    tree is not committed yet. `changed` is `worktree_changes(base)` when the caller already read
    it. Every way this can fail is the whole suite, with the reason."""
    try:
        tracked = worktree_files()
    except Exception as exc:  # noqa: BLE001 — rule 5: any doubt runs everything
        return Answer(True, f"the working tree could not be listed ({type(exc).__name__}: {exc})",
                      tuple(suite_files()))
    if changed is None:
        changed = worktree_changes(base)
    # A TEST FILE THE SUITE LIST DOES NOT NAME would be one no subset ever holds: while one is in
    # the tree, changed or not, every run is the whole suite, or a red test in it ends a turn green.
    # The list is pytest's own collection since #2414 (nested files and `*_test.py` included, held
    # to it by test_shard_tests.py), so this is the backstop for a list that drifts from pytest.
    suite = {f"backend/{t}" for t in suite_files()}
    for p in tracked:
        if p.startswith("backend/tests/") and p not in suite and PYTEST_FILE.match(Path(p).name):
            return Answer(True, f"{p} is a test file outside the suite's list (pytest collects "
                                "it, no selection names it)", tuple(suite_files()))
    return select(changed, tracked, lambda p: _base_text(p, base))


def split(total: int, index: int, files_json: str, skip_json: str = "") -> list[str]:
    """Shard `index` of `total` of the files the scope job selected (`files`, JSON), or of the
    whole suite when it selected the whole suite (empty), less the CI-tooling files it left out
    (`skip`, JSON; empty for none). Refuses a selection or a skip naming a file that is not in the
    suite, so a stale or mangled list fails rather than runs less."""
    suite = suite_files()
    files = json.loads(files_json) if files_json.strip() else suite
    if not isinstance(files, list) or not files or not set(files) <= set(suite):
        raise ValueError("the selection is not a non-empty list of the suite's test files")
    skip = json.loads(skip_json) if skip_json.strip() else []
    if not isinstance(skip, list) or not set(skip) <= set(suite) & set(ci_tooling_tests()):
        raise ValueError("the skip is not a list of the suite's CI-tooling test files")
    files = [f for f in files if f not in set(skip)]
    if not files:
        raise ValueError("the selection less the skip is empty")
    if not 1 <= index <= total or total > MAX_SHARDS:
        raise ValueError(f"shard {index}/{total} is outside 1..{MAX_SHARDS}")
    return shard_of(files, total, index)


def main(argv: list[str]) -> int:
    args = argv[1:]
    if len(args) == 2 and args[0] == "--split":
        k, _, n = args[1].partition("/")
        try:
            files = split(int(n), int(k), os.environ.get("BACKEND_FILES", ""),
                          os.environ.get("BACKEND_SKIP", ""))
        except ValueError as exc:
            print(f"[select] {exc}", file=sys.stderr)
            return 2
        print("\n".join(files))
        return 0
    if args == ["--worktree"]:
        base = worktree_base()
        answer = select_worktree(base)
        print(f"backend tests (working tree against {base[:12]}): {'FULL — ' if answer.full else ''}"
              f"{answer.reason}", file=sys.stderr)
        if not answer.full:
            print("\n".join(answer.files))
        return 0
    base, head = "HEAD^1", "HEAD"
    if "--base" in args:
        base = args[args.index("--base") + 1]
    if "--head" in args:
        head = args[args.index("--head") + 1]
    answer = select(changed_paths(base, head))
    print(f"backend tests: {'FULL — ' if answer.full else ''}{answer.reason}; "
          f"{shard_count(answer)} shard(s)", file=sys.stderr)
    if not answer.full:
        print("\n".join(answer.files))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
