#!/usr/bin/env python3
"""Which of a workflow's jobs an event needs to run: the Actions bill of September 2026 (#1854).

WHY THIS EXISTS. September billed 73,273 Linux minutes against the 50,000 the plan includes.
Measured per run over the 30 days before: a third of them went to pushes to `main` that ran every
workflow again on a tree the pull request had just run green, and a pull request that touched
only Markdown ran the build, the E2E suite, the install test and CodeQL like any other.

THE ANSWERS, written to `$GITHUB_OUTPUT` as `light`, `tests`, `heavy`, `r2`, `backend`, `cover`,
`pick` and the areas (`true`/`false`), the backend selection as `matrix`, `files` and `skip`,
and the tree as `tree`:

  light  — the checks that read the repository as text: the secret scans, the preflight's repo
           checks. A Markdown change can break them.
  tests  — the unit suites and the frontend build. About forty tests read a document beside the
           code (`docs/rules`, `docs/self-hosting`, the README, SECURITY.md), so a Markdown change
           runs them too.
  heavy  — everything else: E2E, the landing, the migration round trip, the restore drill,
           Semgrep, the licence gate, the install test, the build ceiling, CodeQL.
  r2     — R2 alone, the internal-name check of the tree, on a push that runs nothing else
           (rule 1).
  cover  — the WHOLE backend suite under branch coverage, and the coverage floor (#2305): every
           push to `main` that runs (not one whose tree a pull request or merge group already
           passed, rule 1), the nightly run, a dispatch, any event this script does not know.
           Never a pull request or a merge group.
  pick   — the backend suite WITHOUT coverage, on a pull request and in a merge group: the tests
           its change can reach (`scripts/backend_test_select.py`), in a merge group read on the
           group's combined diff against main, and the whole suite there when that diff is
           unknown or touches a protected path. `matrix` is the
           shard list (`[1, 2, 3, 4]` for the whole suite, fewer for a small selection) and
           `files` the selected test files as JSON, empty for the whole suite. A selection of no
           file answers `pick` false. `skip` (JSON, empty for none) is the CI-tooling tests
           (scripts/ci_tooling_tests.json) that a change touching no CI tooling leaves out
           of either answer; an unknown or empty diff or a failed selection keeps them, and
           `cover` runs them always.
  backend — `tests` or `cover`: the required `backend` check gathers its jobs.
  the areas — `frontend`, `landing`, `app` (the E2E suite), `migrations`, `drill`, `ceiling`,
           `codeql` and `zap` (the ZAP scan): whether a change can reach that area's jobs (see
           UNREACHED and area_scope). In ci.yml each is ANDed with the answer its jobs read before
           (`tests` for the frontend, `heavy` for the rest), so it can only skip more. Fail-closed:
           any event but a pull request or a merge group, an unknown diff, or a path the area's
           list does not name runs it. A protected path (the hook's list, the workflows, this
           script, the selection, manifests and lockfiles, and code that names auth, a session,
           money, a tenant or the cloud) runs every area on a pull request; in a merge group it
           runs `migrations`, `drill`, `codeql` and the whole backend, and the other areas read
           their own reach (QUEUE_REACH), the night running them whole.

THE RULES, in order:

  1. A push to `main` whose tree a pull-request run of this same workflow already passed runs
     nothing. The pull-request run's scope job uploads an artefact named
     `tested-tree-<workflow>-<tree>` at its start; the push looks it up by name, and counts it only
     when its run was a `pull_request` or `merge_group` run of the same workflow file that
     concluded `success` —
     the conclusion of every job, so no job has to wait for them all to upload it. A squash merge
     of a pull request that was tested on the `main` it lands on has exactly the tree its merge ref
     had; when `main` moved in between, the trees differ and the push runs in full. A fork's run
     counts for nothing: it runs the workflow file of its own head, so it could leave any marker.
     A Dependabot run gets no secret, so it passes R2 unchecked and still leaves its tree (#1996):
     the push counts R2 as checked only beside an `r2-checked-<workflow>-<tree>` marker, which the
     job that checks R2 leaves once it passed with the wordlist, and answers `r2` without one.
     Such a push runs no `cover` either: a pull request ran its selection without coverage, and
     the coverage floor is held by the nightly run (rule 5) and by every push to `main` that runs
     (an untested tree, any doubt), not once per merged pull request — that cost about 66
     job-minutes per merge, a fifth of the bill.
  2. A change made of Markdown files only (outside `docs/help/`, the source of the app's help)
     runs light and tests, not heavy. On a push it applies only when the push is one commit, since
     the diff is read against the first parent. Renames are read as a deletion and an addition, so
     a source file renamed to `.md` is not Markdown only (#1996).
  3. A DRAFT pull request runs light only: no suite and no heavy job (#2305). Marking it ready
     for review (`ready_for_review`) runs it in full, and a draft cannot merge, so the required
     checks its skipped jobs report gate nothing. Its run leaves no tested-tree marker.
  4. A merge group runs what its combined diff can reach, the backend selection without
     coverage: the nightly run (rule 5) holds the coverage floor. Rule 2, the areas and the
     `install` list apply there as on a pull request, read on every entry not yet on main
     (MERGE_GROUP_BASE_REF, see changed_paths); without that ref the areas and the backend suite
     run whole. In the queue six answers read the combined diff more finely than on a pull
     request (`frontend`, `landing`, `app`, `install`, `ceiling`, `zap`; see QUEUE_REACH): a
     workflow file reaches only its own jobs (the install test excepted), the install test skips
     the backend's services, routes and schemas unless install-relevant, the ceiling runs on the
     build's configuration and the ZAP scan on the headers' sources only. A selective
     group still leaves its tested-tree marker: what it skipped no path of the tree can reach, and
     the nightly run (rule 5) executes every job whole.
  4a. THE PROVEN HEAD (#2488), in `ci.yml` only: the areas and the backend selection read the group from
     the tree its pull request's run already passed, not from main. Most groups differ from that
     tree only because main moved, and re-ran every job the pull request had passed. The entry's
     pull request is the `pr-<N>` of the queue ref; its head P (`refs/pull/<N>/head`) counts only
     when `git merge-tree` of the commit before this one and P gives this commit's tree, so P is
     this entry (the queue squashes). A successful `pull_request` run of this workflow file for
     head P left `proven-pull-<key>-<N>-<B>-<T>`, written while it ran: its own number N, the
     base B it merged onto and its tree T. T's tested-tree marker is checked again as in rule 1
     (a fork's run counts for nothing), B must be in main's first-parent history (the last 50),
     and `git merge-tree` of B and P must give T. The diff is then T..HEAD, its base for the
     selection T, and an EMPTY diff there means the group's tree is the tree that run passed: no
     backend test and no area runs. Protected paths in that diff still run everything, the
     queue's finer reach (QUEUE_REACH) included. A pull
     request that changes a protected path itself, whose base ever changed, whose head another
     pull request also holds, whose branch another pull request ever had (closed ones too:
     its run used its own base's workflow file), whose run was on another branch, or whose run
     names another pull request or base reads main, as
     does any doubt at any step, which reads the group against main as above and says why in a
     notice. `light`, `tests`, `heavy` (the secret scans, Semgrep, the licences), the install
     answer and every other workflow keep reading main.
  5. The nightly schedule runs everything, the backend suite under coverage: the backstop of
     every selective answer, and what holds the coverage floor for the merged pull requests.
  6. Everything else runs everything, and so does every doubt: a failed lookup, a missing parent,
     an event this script does not know. The workflows read the answers fail-closed too: a job is
     skipped only when this job SUCCEEDED and said so.

THE `install` ANSWER, for `install-test.yml` (#2297): its two jobs cost about 21 minutes per
pull-request push. A pull request never runs them (the owner, 15 October 2026): the merge queue
does, the last gate before `main`, and an entry that cannot reach the installer skips them. The
list is of what CANNOT reach it, so a path nobody thought of runs the test (#1154 changed
config.py, on no list of installer files, and broke every fresh install): the backend's tests, the frontend's unit
tests and its E2E suite except the helpers the job's TLS spec imports, `.claude/`, `.github/` but
that workflow, the Markdown at the root (not a README below it: backend/README.md is the
package's readme), and `docs/` except the release notes
install.sh reads (`docs/releases/v*.md`) and the help source. The job copies the whole checkout
into its container, but reads none of those (measured 12 October 2026 against install.sh,
apply_update.sh, the scripts they run, the two builds and the job's own steps). A schedule, a run
by hand, and a merge group with an unreadable diff, an empty one or a path not on the list run it;
a pull request does not. In the queue a change to the backend's services, routes or schemas runs
it only when install-relevant (_INSTALL_WORDS, or a hook rule but a money rule; the owner,
16 October 2026). Its jobs keep their names, so the required check reports on every pull
request: a job skipped by its condition is a success to the ruleset.

Used by `ci.yml`, `install-test.yml`, and in the merge queue by `build-ceiling.yml` and
`zap-baseline.yml`, and on a pull request by `codeql.yml`; those scope jobs run on the self-hosted
runner where it is on, so they cost no billed minute. Stdlib only, so the job needs no install; run
as `python3 -I scripts/ci_scope.py <key>` (#2503).
`GITHUB_TOKEN` needs `actions: read`, and for rule 4a `pull-requests: read`; rule 4a fetches `refs/pull/<N>/head` with the checkout's
token, which `contents: read` allows.
"""

from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import dataclass

# The workflows run this as `python3 -I` (#2503), which leaves this directory off sys.path: a PR
# that adds `scripts/json.py` must not run inside the decision of which checks run on it. The one
# sibling it imports is found AFTER the standard library, so no stdlib name here can shadow it.
sys.path.append(os.path.dirname(os.path.abspath(__file__)))
import backend_test_select  # noqa: E402 — found through the line above under -I

MARKER_PREFIX = "tested-tree"
R2_PREFIX = "r2-checked"
HELP_SOURCE = "docs/help/"
# The runs whose tested-tree marker a push to main counts: a pull request's, and the merge queue's,
# whose tree is the one the queue then lands (#2305).
MARKER_EVENTS = ("pull_request", "merge_group")


@dataclass(frozen=True)
class Scope:
    light: bool
    tests: bool
    heavy: bool
    reason: str
    r2: bool = False
    cover: bool = False  # the whole backend suite under coverage
    pick: bool = False  # the backend suite without coverage: selected on a PR and in a queue
    select: bool = False  # `pick` reads the selection rather than everything
    group: bool = False  # a merge group: the selection reads the group's diff against main

    @property
    def backend(self) -> bool:
        return self.tests or self.cover


EVERYTHING = "runs everything"


def marker_name(workflow_key: str, tree: str, prefix: str = MARKER_PREFIX) -> str:
    return f"{prefix}-{workflow_key}-{tree}"


def markdown_only(paths: Iterable[str]) -> bool:
    """True when every changed path is a Markdown file outside the help source. An empty diff is
    not "Markdown only": nothing is known about it."""
    paths = [p for p in paths if p]
    return bool(paths) and all(
        p.lower().endswith(".md") and not p.startswith(HELP_SOURCE) for p in paths
    )


INSTALL_WORKFLOW = ".github/workflows/install-test.yml"
# Under these, nothing the install test runs reads a file, except what _INSTALLER_READS names.
_INSTALLER_UNREACHED = ("backend/tests/", ".claude/", ".github/", "docs/", "frontend/e2e/")
_INSTALLER_READS = (
    INSTALL_WORKFLOW,
    "docs/releases/",  # install.sh lists the notes and prints one (`docs/releases/v<x.y.z>.md`)
    HELP_SOURCE,
    "frontend/e2e/helpers/",  # imported by frontend/e2e-tls/local-ca.spec.ts, which the job runs
)


def reaches_installer(path: str) -> bool:
    """False only for a path nothing in `install-test.yml` reads; every other path is True."""
    if path.startswith(_INSTALLER_READS):
        return True
    if path.startswith(_INSTALLER_UNREACHED):
        return False
    if "/" not in path and path.lower().endswith(".md"):
        return False
    # A README below the root is not on the list: backend/README.md is the package's readme, which
    # `uv sync` builds the project with.
    return not (path.startswith("frontend/") and path.endswith((".test.ts", ".test.tsx")))


def install_scope(*, event: str, changed: list[str] | None, draft: bool = False,
                  added: Callable[[list[str]], list[str] | None] | None = None) -> tuple[bool, str]:
    """The `install` answer: never on a pull request, draft or not (the owner, 15 October 2026:
    the install test runs in the queue); in a merge group skip only an entry whose every changed
    path cannot reach it, and whose services, routes and schemas import nothing new from outside
    the app and the standard library. `added(paths)` returns the lines the group adds to those
    paths, or None when it cannot read them (and the install test runs, as it does without it)."""
    if event == "pull_request":
        if draft:
            return False, "a draft: no install test (it runs in the merge queue)"
        return False, "a pull request: no install test (it runs in the merge queue)"
    if event != "merge_group" or changed is None:
        return True, f"{event or 'an unknown event'}: the install test runs"
    paths = [p for p in changed if p]
    if not paths:
        return True, "the diff is empty: the install test runs"
    runs, why = _queue_answer("install", paths, _install_queue_reach)
    narrowed = [p for p in paths if p.startswith(_INSTALL_NARROWED)]
    if not runs and narrowed:
        # The backend's tests and the E2E install the dev extras; only the install test runs the
        # app on its runtime packages, so an import a fresh install may lack is install-relevant.
        lines = added(narrowed) if added else None
        if lines is None:
            return True, "install: the diff of its services, routes and schemas is unread: the install test"
        if hit := _new_outside_import(lines):
            return True, f"install: {hit.strip()[:80]!r} imports from outside the app: the install test"
    return runs, f"{why}: {'the' if runs else 'no'} install test"


# An import of a module the standard library does not hold (without the list: every import).
_STDLIB = frozenset(getattr(sys, "stdlib_module_names", ()))
_IMPORT = re.compile(r"\bfrom\s+(\.*)([\w.]*)\s+import\b"
                     r"|\bimport\s+([\w.]+(?:\s+as\s+\w+)?(?:\s*,\s*[\w.]+(?:\s+as\s+\w+)?)*)")


def _new_outside_import(lines: list[str]) -> str | None:
    """The first added line that imports, or may import, a module from outside the app and the
    standard library: a dynamic import counts, a relative one does not; in doubt broadly (an import
    in a comment or a string counts too). A line that ends in a backslash is read with the next."""
    for line in re.sub(r"\\\n", " ", "\n".join(lines)).split("\n"):
        if re.search(r"__import__|import_module|importlib", line):
            return line
        for m in _IMPORT.finditer(line):
            if m[1]:
                continue
            names = [m[2]] if m[2] else [n.split()[0] for n in m[3].split(",") if n.strip()]
            if any(n.split(".")[0] not in _STDLIB | {"app"} for n in names):
                return line
    return None


def _added_lines(base: str | None, paths: list[str]) -> list[str] | None:
    """The lines the combined diff adds to these paths, or None when it cannot be read: also when
    Git treats one of them as binary (`-diff` in a .gitattributes, a NUL byte; #2444), since a
    binary diff has no added lines to read, and when the diff is not UTF-8."""
    if base is None:
        return None
    try:
        args = ("--no-renames", "--no-ext-diff", "--no-textconv", base, "HEAD", "--", *paths)
        # --numstat answers `-<tab>-<tab><path>` for a binary file, in every locale.
        if any(row.startswith("-\t-\t") for row in _git("diff", "--numstat", *args).splitlines()):
            return None
        out = _git("-c", "core.quotePath=false", "diff", "-U0", "--no-color", *args)
    except (subprocess.CalledProcessError, UnicodeDecodeError):
        return None
    lines, in_hunk = [], False
    for line in out.splitlines():
        if line.startswith("diff --git "):
            in_hunk = False
        elif line.startswith("@@"):
            in_hunk = True
        elif in_hunk and line.startswith("+"):
            lines.append(line[1:])
    return lines


# The backend's services, routes and schemas: in the queue the install test skips a change there
# unless it is install-relevant (the owner, 16 October 2026; the backend's selection tests them).
_INSTALL_NARROWED = ("backend/app/services/", "backend/app/api/", "backend/app/schemas/")
# Install-relevant there, in doubt broadly: what the installed app reaches at boot, in its first
# request, in the TLS and passkey run, in the PDF probe and the bank callback install.sh wires.
_INSTALL_WORDS = re.compile(
    r"(?:^|/)__init__\.py$|auth|passkey|webauthn|totp|2fa|tenant|cloud|permission|crypto|session"
    r"|secret|key|install|update|backup|restore|migrat|system|config|setting|setup|health|version"
    r"|deps|gate|tls|cert|proxy|host|render|report|pdf|sync|callback|bank|demo|upload|outbound"
    r"|env|boot|start|lifespan|schedul|task|notif|user|account|admin|security|redact|password"
    r"|router|background|seed|shipped|local_file|disk|retention|erase"
    # What the install test's own probes reach (smoke_check.sh: the landing page's founding/survey
    # and waitlist/signups, and what they import); test_ci_scope_queue.py holds this list to them.
    r"|founding|waitlist|brand_colors|palette|connection_status|app_lock",
    re.IGNORECASE)


def _install_relevant(path: str) -> bool:
    """For a path under _INSTALL_NARROWED: whether the install test can still see it. True for the
    words above, for a module the install runs (_install_run_files) and for a path the hook
    protects under any rule but a money rule; True for every path when either cannot be read."""
    if _INSTALL_WORDS.search(path):
        return True
    run = _install_run_files()
    if run is None or path in run:
        return True
    rules = _hook_labelled_rules()
    if rules is None:
        return True
    return any(rx.search(path) for label, rx in rules if not label.lower().startswith("money"))


# The backend scripts an install, an update and the service run (`python -m scripts.<name>` in
# these files) and every module of the app they import: a fresh install runs them before the first
# request, so the install test is the check of each.
_INSTALL_RUNNERS = ("install.sh", "scripts/apply_update.sh", "backend/balance.service")
_REPO = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir)
_INSTALL_RUN: list = []


def _install_run_files() -> frozenset[str] | None:
    """The repository paths of what the install runs, or None when they cannot be read."""
    if not _INSTALL_RUN:
        try:
            _INSTALL_RUN.append(_walk_install_run())
        except Exception:  # noqa: BLE001 - fail closed: nothing read is every path relevant
            _INSTALL_RUN.append(None)
    return _INSTALL_RUN[0]


def _module_path(module: str) -> str | None:
    base = os.path.join("backend", *module.split("."))
    for rel in (base + ".py", os.path.join(base, "__init__.py")):
        if os.path.isfile(os.path.join(_REPO, rel)):
            return rel.replace(os.sep, "/")
    return None


def _walk_install_run() -> frozenset[str]:
    roots = set()
    for runner in _INSTALL_RUNNERS:
        with open(os.path.join(_REPO, runner), encoding="utf-8") as f:
            roots.update(re.findall(r"python3? -m (scripts\.\w+)", f.read()))
    if "scripts.init_db" not in roots or any(_module_path(r) is None for r in roots):
        raise ValueError(f"the install's scripts are not where they were: {sorted(roots)}")
    todo, seen, files = sorted(roots), set(), set()
    while todo:
        module = todo.pop()
        if module in seen:
            continue
        seen.add(module)
        rel = _module_path(module)
        if rel is None:  # a name a module defines, not a module
            continue
        files.add(rel)
        package = module if rel.endswith("/__init__.py") else module.rpartition(".")[0]
        with open(os.path.join(_REPO, rel), encoding="utf-8") as f:
            tree = ast.parse(f.read())
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                parts = package.split(".")[: len(package.split(".")) - node.level + 1]
                base = (".".join([*parts, node.module] if node.module else parts)
                        if node.level else node.module or "")
                names = [base, *(f"{base}.{a.name}" for a in node.names)]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            else:
                continue
            todo += [n for n in names if n.split(".")[0] in ("app", "scripts")]
    return frozenset(files)


_LABELLED: list = []


def _hook_labelled_rules() -> list | None:
    """The hook's rules with their labels, or None when they cannot be read."""
    if not _LABELLED:
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location("guard_protected_paths", _HOOK)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            _LABELLED.append([(str(label), rx) for label, rx in module._RULES])
        except Exception:  # noqa: BLE001 - fail closed: no rules read is every path relevant
            _LABELLED.append(None)
    return _LABELLED[0]


def _install_queue_reach(path: str) -> bool:
    """In the queue, whether a path reaches the install test: the backend's services, routes and
    schemas when install-relevant, every other path as before (a protected path, `.github/`
    among them, or one `reaches_installer` cannot rule out)."""
    if path.startswith(_INSTALL_NARROWED):
        return _install_relevant(path)
    return protected(path) or reaches_installer(path)


# -- the areas -------------------------------------------------------------------------------------
# Which jobs a change can reach, per area, answered fail-closed: an area is skipped only on a pull
# request or in a merge group whose diff is known and not empty, touches no protected path, and
# every path of which is on that area's list of what CANNOT reach it. A path nobody listed reaches
# every area. Each list was measured against the jobs' steps and the files they read on
# 16 October 2026; the nightly run executes every job whole, so a list that is wrong costs at most
# a day.

_HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir, ".claude", "hooks",
                     "guard_protected_paths.py")
# What the queue and the areas treat as protected beside the hook's list: the workflows, this
# script and the selection it trusts, the list of tests that selection may leave out, the
# manifests and lockfiles, the deploy tree and the migrations, and any code path that names auth,
# a session, a key, money, a tenant or the cloud.
_PROTECTED_EXTRA = re.compile(
    r"^(?:\.github/|\.claude/hooks/guard_protected_paths\.py$"
    r"|scripts/(?:(?:ci_scope|backend_test_select)\.py|ci_tooling_tests\.json)$|deploy/"
    r"|backend/alembic(?:/|\.ini$))"
    r"|(?:^|/)(?:package(?:-lock)?\.json|pyproject\.toml|uv\.lock|requirements[^/]*\.txt"
    r"|Dockerfile[^/]*|\.npmrc|\.nvmrc|\.python-version)$"
)
_PROTECTED_WORDS = re.compile(
    r"^(?:backend/app|backend/scripts|frontend/src|frontend/lib|landing/src|scripts)/.*"
    r"(?:auth|passkey|webauthn|totp|2fa|tenant|cloud|permission|money|crypto|session|secret"
    r"|api.?key)"
    r"|^(?:backend/scripts|scripts)/.*(?:install|update|backup|restore|migrat)", re.IGNORECASE)


def _hook_rules() -> list | None:
    """The protected-path rules of `.claude/hooks/guard_protected_paths.py`, or None when they
    cannot be read (every path is then protected)."""
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location("guard_protected_paths", _HOOK)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return [rx for _label, rx in module._RULES]
    except Exception:  # noqa: BLE001 - fail closed: no rules read is everything protected
        return None


_RULES_READ: list = []


def protected(path: str) -> bool:
    """True for a path on the protected list; True for every path when the list cannot be read."""
    if not _RULES_READ:
        _RULES_READ.append(_hook_rules())
    rules = _RULES_READ[0]
    if rules is None:
        return True
    return bool(_PROTECTED_EXTRA.search(path) or _PROTECTED_WORDS.search(path)
                or any(rx.search(path) for rx in rules))


def _root_markdown(path: str) -> bool:
    return "/" not in path and path.lower().endswith(".md")


def _backend_test(path: str) -> bool:
    # The fixtures are JSON the frontend's tests read too.
    return path.startswith("backend/tests/") and not path.startswith("backend/tests/fixtures/")


def _docs_but_help(path: str) -> bool:
    return path.startswith("docs/") and not path.startswith(HELP_SOURCE)


# A code-free file for CodeQL: no extractor reads it. An SVG is not on it (it can hold script).
_NOT_CODE = (".md", ".txt", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".woff",
             ".woff2", ".ttf", ".otf")

# Per area: True for a path that cannot reach it.
UNREACHED: dict[str, Callable[[str], bool]] = {
    # The frontend's checks read the backend's code and fixtures, the help and self-hosting docs,
    # the landing's copy, the scripts, and through `help:check` any file a help page links to.
    "frontend": lambda p: p.startswith(".claude/") or _backend_test(p),
    # The landing's checks read the frontend's messages and its Playwright, three backend modules,
    # SECURITY.md and the landing; never the docs or the E2E suite.
    "landing": lambda p: (p.startswith((".claude/", "docs/", "frontend/e2e/")) or _backend_test(p)
                          or (_root_markdown(p) and p != "SECURITY.md")),
    # The E2E suite and the ZAP scan run the built app: backend, frontend and the help.
    "app": lambda p: (p.startswith((".claude/", "landing/")) or _backend_test(p)
                      or _docs_but_help(p) or _root_markdown(p)),
    # The migration round trip and the restore drill run the backend and Alembic only.
    "migrations": lambda p: (p.startswith((".claude/", "docs/", "frontend/", "landing/"))
                             or _backend_test(p) or _root_markdown(p)),
    "drill": lambda p: (p.startswith((".claude/", "docs/", "frontend/", "landing/"))
                        or _backend_test(p) or _root_markdown(p)),
    # The build ceiling builds the frontend cold.
    "ceiling": lambda p: (p.startswith((".claude/", "landing/", "frontend/e2e/"))
                          or _backend_test(p) or _docs_but_help(p) or _root_markdown(p)),
    "codeql": lambda p: p.lower().endswith(_NOT_CODE),
    # The ZAP scan runs on no pull request; outside the queue (QUEUE_REACH) it reads the app's list.
    "zap": lambda p: (p.startswith((".claude/", "landing/")) or _backend_test(p)
                      or _docs_but_help(p) or _root_markdown(p)),
}
AREAS = tuple(UNREACHED)


def area_scope(area: str, *, event: str, changed: list[str] | None,
               group_known: bool = True, proven: bool = False) -> tuple[bool, str]:
    """Whether `area`'s jobs run. Every event but a pull request and a merge group runs them, and
    so does every doubt: an unreadable or empty diff, a merge group whose diff against main is
    unknown, a protected path, a path the area's list does not name. `proven`: a merge group's
    diff read from the tree its pull request's run passed (rule 4a), where an empty diff is that
    tree itself and reaches nothing."""
    if event not in ("pull_request", "merge_group"):
        return True, f"{area}: {event or 'an unknown event'} runs it"
    if event == "merge_group" and proven and changed == []:
        return False, f"{area}: the group's tree is the one its pull request's run passed"
    paths = [p for p in changed or [] if p]
    if changed is None or not paths:
        return True, f"{area}: the diff is unknown"
    if event == "merge_group" and not group_known:
        return True, f"{area}: the group's diff against main is unknown"
    # Rule 4a: a protected path in the diff from the proven tree changed what that run proved
    # under, so it runs everything before the queue's finer reach is asked.
    if event == "merge_group" and proven and (hit := next((p for p in paths if protected(p)),
                                                           None)):
        return True, f"{area}: {hit} is protected, in the diff from the proven tree"
    if event == "merge_group" and area in QUEUE_REACH:
        return _queue_answer(area, paths, QUEUE_REACH[area])
    if hit := next((p for p in paths if protected(p)), None):
        return True, f"{area}: {hit} is protected"
    if hit := next((p for p in paths if not UNREACHED[area](p)), None):
        return True, f"{area}: {hit} can reach it"
    return False, f"{area}: no path of {len(paths)} reaches it"


# -- the merge queue's finer reach (CI step 1, the owner's decisions of 16 October 2026) -----------
# A merge group repeats what each entry's pull request already ran on its own diff; what it adds is
# the combination. So in the queue, and only there, six answers read the combined diff by what
# their jobs actually read, rather than through the blanket protected list:
#
#   * `.github/` is no longer one protected block for the five areas (for `install` it stays
#     one: the owner narrowed the install test on the backend alone). A workflow file reaches only
#     the answers whose jobs it holds (AREA_WORKFLOWS); a job cannot read another workflow's file,
#     and no area's workflow calls a local workflow or action (backend/tests/test_ci_scope_queue.py
#     holds both). GitHub's own forms and Dependabot's config reach none of them (_GITHUB_INERT);
#     every other file there (the hashed requirements the jobs install from, anything new)
#     reaches every answer.
#   * What decides the skips (DECIDERS: this script, the selection it imports, the hook's list)
#     reaches every answer: a change to the judge is never judged by itself, since a group's head
#     entry answers for every entry before it.
#   * `frontend`, `landing` and `app` (the E2E suite) keep their lists, and a path not on a list
#     still reaches them; a protected path reaches them only when their list does not name it.
#   * `install` (see install_scope) skips the backend's services, routes and schemas unless the
#     path is install-relevant; every other protected path still runs it.
#   * `ceiling` runs in the queue on the build's configuration only, and on every path this list
#     cannot place: the source the cold build compiles is built in the same queue run by the
#     frontend job, and the night runs the ceiling whole.
#   * `zap` runs in the queue on a change to what a browser's headers, cookies, proxy or network
#     answer come from, and on every path outside the trees it can place; the night runs it whole.
#
# `migrations`, `drill` and `codeql`, the backend selection and its protected escalation are not
# on this list: they read the combined diff exactly as before. Every doubt still runs: an unknown,
# empty or unreadable diff, a group whose base is unknown (area_scope, above), a failed or
# cancelled scope job (the workflows' conditions).

DECIDERS = frozenset({"scripts/ci_scope.py", "scripts/backend_test_select.py",
                      ".claude/hooks/guard_protected_paths.py"})
# The workflow files that hold each queue answer's jobs.
AREA_WORKFLOWS: dict[str, tuple[str, ...]] = {
    "frontend": (".github/workflows/ci.yml",),
    "landing": (".github/workflows/ci.yml",),
    "app": (".github/workflows/ci.yml",),
    "ceiling": (".github/workflows/build-ceiling.yml",),
    "zap": (".github/workflows/zap-baseline.yml",),
}
# Under .github/, what no job of any workflow reads (checked 16 October 2026: no workflow, script
# or app file names them but tests and docs).
# Exact names, and one directory.
_GITHUB_INERT = frozenset({".github/PULL_REQUEST_TEMPLATE.md", ".github/copilot-instructions.md",
                           ".github/dependabot.yml", ".github/allowed_signers", ".github/FUNDING.yml"})
_GITHUB_INERT_DIRS = (".github/ISSUE_TEMPLATE/",)


def _github_reach(answer: str, path: str) -> bool | None:
    """In the queue, whether a path under `.github/` reaches `answer`'s jobs; None for any other
    path. A workflow file reaches the answers whose jobs it holds; a file no job reads reaches
    none; every other file reaches every answer."""
    if not path.startswith(".github/"):
        return None
    if path.startswith(".github/workflows/"):
        return path in AREA_WORKFLOWS[answer]
    return not (path in _GITHUB_INERT or path.startswith(_GITHUB_INERT_DIRS))


def _listed_reach(area: str) -> Callable[[str], bool]:
    """The queue's reach of an area that keeps its list: `.github/` by workflow, a protected path
    as any other (the list decides), every path the list does not name reaches it."""
    def reach(path: str) -> bool:
        github = _github_reach(area, path)
        return github if github is not None else not UNREACHED[area](path)
    return reach


# What the cold build compiles and nothing else configures, and the paths it never reads: in the
# queue these leave the ceiling to the night. The frontend job (`frontend` above) builds every
# change to the source in the same run. Every path not here reaches it: the frontend's own
# top-level files (package.json and its lock, next.config.js, tsconfig.json, PostCSS, Tailwind,
# .npmrc), frontend/scripts/ (the build runs pack-standalone.mjs), frontend/lib/, a root file
# that is not Markdown, deploy/, a new directory.
_CEILING_NOT_CONFIG = (".claude/", "backend/", "docs/", "landing/", "scripts/", "frontend/src/",
                       "frontend/e2e/", "frontend/e2e-tls/", "frontend/public/",
                       "frontend/harness/")


def _ceiling_reach(path: str) -> bool:
    github = _github_reach("ceiling", path)
    if github is not None:
        return github
    return not (path.startswith(_CEILING_NOT_CONFIG) or _root_markdown(path))


# What the ZAP scan's answer comes from: the scan reads the security headers, the CSP, the cookie
# flags, caching, the TLS listener and the known-vulnerable libraries of the stack the E2E job
# runs. Its rules, its runner's shim and seed, the deploy tree, every manifest and lockfile, the
# frontend's top-level files (next.config.js sets the headers, server.mjs serves them), its
# server-side lib/, root layout and route handlers, the backend's entry point, settings and
# landing proxy, and code that names auth, a session, a header, a proxy, a cookie (deps), the
# client's address, the CSP, CORS, TLS, a host, a cache or a report (its Cache-Control).
_ZAP_REACH = re.compile(
    r"^(?:\.zap/|deploy/|frontend/lib/|frontend/[^/]+$|frontend/src/app/layout\.tsx$"
    r"|frontend/src/app/(?:.*/)?route\.tsx?$"
    r"|backend/app/(?:main|config|core/config|landing_static)\.py$|scripts/e2e_host_shim\.sh$"
    r"|backend/scripts/(?:seed_demo_db|init_db)\.py$)"
    r"|(?:^|/)(?:package(?:-lock)?\.json|pyproject\.toml|uv\.lock|\.npmrc|\.nvmrc"
    r"|\.python-version)$"
    r"|^(?:backend/app|backend/scripts|frontend/src|scripts)/.*"
    r"(?:auth|passkey|webauthn|totp|2fa|session|csrf|cors|header|proxy|csp|cookie|secur"
    r"|middleware|tls|cert|origin|host|nonce|redirect|cache|outbound|gate|deps|client_ip"
    r"|forward|trust|report|waitlist)", re.IGNORECASE)


# The trees whose other paths the scan's answer cannot come from; a path outside them (a root file
# that is not Markdown, a new directory) reaches it.
_ZAP_PLACED = (".claude/", "backend/", "docs/", "frontend/", "landing/", "scripts/")


def _zap_reach(path: str) -> bool:
    github = _github_reach("zap", path)
    if github is not None:
        return github
    return bool(_ZAP_REACH.search(path)) or not (path.startswith(_ZAP_PLACED)
                                                 or _root_markdown(path))


QUEUE_REACH: dict[str, Callable[[str], bool]] = {
    "frontend": _listed_reach("frontend"),
    "landing": _listed_reach("landing"),
    "app": _listed_reach("app"),
    "ceiling": _ceiling_reach,
    "zap": _zap_reach,
}


def _queue_answer(answer: str, paths: list[str],
                  reach: Callable[[str], bool]) -> tuple[bool, str]:
    """The queue's answer on a known, non-empty combined diff: a decider or a reaching path runs."""
    if hit := next((p for p in paths if p in DECIDERS), None):
        return True, f"{answer}: {hit} decides what the queue skips"
    if hit := next((p for p in paths if reach(p)), None):
        return True, f"{answer}: {hit} can reach it in the queue"
    return False, f"{answer}: no path of {len(paths)} reaches it in the queue"


def decide(
    *,
    event: str,
    ref: str,
    changed: list[str] | None,
    single_commit: bool,
    tree_tested: Callable[[], bool],
    r2_checked: Callable[[], bool],
    draft: bool = False,
) -> Scope:
    """The rules above. `changed` is None when the diff could not be read."""
    if event == "pull_request" and draft:
        return Scope(True, False, False, "a draft: light only, the rest when it is ready for review")
    if event == "merge_group":
        # The queue's commit for one pull request sits on the one before it, so HEAD^1..HEAD is
        # this entry's own change; a workflow that passes MERGE_GROUP_BASE_REF reads every entry
        # not yet on main instead (see changed_paths). The backend suite is the selection of that
        # combined diff, and whole when the diff is unknown or touches a protected path
        # (backend_pick).
        if changed is not None and markdown_only(changed):
            return Scope(True, True, False, f"a merge group of Markdown only ({len(changed)} "
                         "file(s)): no heavy job, the backend selection", pick=True, select=True,
                         group=True)
        return Scope(True, True, True, f"a merge group {EVERYTHING} its areas reach, the backend "
                     "selection", pick=True, select=True, group=True)
    if event == "schedule":
        # The backstop of every selective answer: each job, the whole backend suite under coverage.
        return Scope(True, True, True, f"the nightly run {EVERYTHING}, the backend suite under "
                     "coverage", cover=True)
    if event == "push" and ref == "refs/heads/main":
        try:
            tested = tree_tested()
            r2 = tested and not r2_checked()
        except Exception as exc:  # noqa: BLE001 - any doubt runs everything (rule 6)
            print(f"::warning::a marker lookup failed ({type(exc).__name__}); {EVERYTHING}")
            tested = r2 = False
        if r2:
            return Scope(False, False, False, "a pull request ran this tree green without R2's "
                         "wordlist: R2 only", r2=True)
        if tested:
            return Scope(False, False, False, "a pull request already ran this tree green: "
                         "nothing (the nightly run holds the coverage floor)")
    pr = event == "pull_request"
    if event in ("push", "pull_request") and changed is not None:
        if event == "push" and not single_commit:
            return Scope(True, True, True, f"a push of more than one commit {EVERYTHING}",
                         cover=True)
        if markdown_only(changed):
            return Scope(True, True, False, f"Markdown only ({len(changed)} file(s)): no heavy job",
                         cover=not pr, pick=pr, select=pr)
    return Scope(True, True, True, EVERYTHING, cover=not pr, pick=pr, select=pr)


FULL_MATRIX = "[1, 2, 3, 4]"


def backend_pick(scope: Scope, changed: list[str] | None, base: str | None = None,
                 proven: bool = False) -> tuple[bool, str, str, str, str]:
    """(`pick`, `matrix`, `files`, `skip`, what it says) for the backend suite without coverage.
    `files` is empty for the whole suite; `skip` is the CI-tooling test files left out (JSON, empty
    for none; backend_test_select.ci_tooling_skip): a change that touches no CI tooling leaves them
    out of the selection and of the whole suite alike, and a doubt about the diff or the selection
    keeps them. On a pull request and in a merge group the selection decides, fail-closed: a
    selection that fails is the whole suite (backend_test_select.py's rule 5). A merge group reads
    its combined diff against `base`, where HEAD leaves main; without that base, or with a
    protected path in the group, it runs the whole suite. `proven`: `base` is the tree the entry's
    pull request's run passed (rule 4a), and an empty diff from it runs no backend test."""
    if not scope.pick:
        return False, FULL_MATRIX, "", "", "no backend run without coverage"
    if not scope.select:
        return True, FULL_MATRIX, "", "", "the whole backend suite, without coverage"
    if scope.group:
        if proven and base is not None and changed == []:
            return (False, FULL_MATRIX, "", "",
                    "no backend test: the group's tree is the one its pull request's run passed")
        if base is None or not changed:
            return True, FULL_MATRIX, "", "", "the whole backend suite: the group's diff is unknown"
        if hit := next((p for p in changed if p and protected(p)), None):
            skip = backend_test_select.ci_tooling_skip(changed)
            return (True, FULL_MATRIX, "", json.dumps(list(skip)) if skip else "",
                    f"the whole backend suite: {hit} is protected{_left_out(skip)}")
        answer = backend_test_select.select(
            changed, base_text=lambda p: backend_test_select._base_text(p, base))
    else:
        answer = backend_test_select.select(changed)
    skip = backend_test_select.ci_tooling_skip(changed, answer)
    skipped = json.dumps(list(skip)) if skip else ""
    if answer.full:
        return (True, FULL_MATRIX, "", skipped,
                f"the whole backend suite without coverage: {answer.reason}{_left_out(skip)}")
    answer = backend_test_select.Answer(False, answer.reason,
                                        tuple(f for f in answer.files if f not in skip))
    shards = backend_test_select.shard_count(answer)
    if shards == 0:
        return False, FULL_MATRIX, "", "", f"no backend test: {answer.reason}{_left_out(skip)}"
    matrix = "[" + ", ".join(str(i) for i in range(1, shards + 1)) + "]"
    return (True, matrix, json.dumps(list(answer.files)), skipped,
            f"{answer.reason}{_left_out(skip)}, {shards} shard(s)")


def _left_out(skip: tuple[str, ...]) -> str:
    return (f"; {len(skip)} CI-tooling test file(s) left out, no CI tooling changed" if skip
            else "")


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout.strip()


def _api(path: str) -> dict:
    url = f"{os.environ.get('GITHUB_API_URL', 'https://api.github.com')}{path}"
    if not url.startswith("https://"):
        raise ValueError("the GitHub API is reached over https only")
    request = urllib.request.Request(  # noqa: S310 — https only, checked on the line above
        url,
        headers={
            "Authorization": f"Bearer {os.environ['GITHUB_TOKEN']}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    with urllib.request.urlopen(request, timeout=20) as response:  # noqa: S310 — https only
        return json.load(response)


def tree_tested_on_github(
    workflow_key: str, tree: str, workflow_path: str, prefix: str = MARKER_PREFIX
) -> bool:
    """Rule 1: a live marker whose run was a successful pull-request or merge-group run of this
    workflow file."""
    repo = os.environ["GITHUB_REPOSITORY"]
    name = marker_name(workflow_key, tree, prefix)
    found = _api(f"/repos/{repo}/actions/artifacts?name={name}&per_page=10")
    for artefact in found.get("artifacts", []):
        run_id = (artefact.get("workflow_run") or {}).get("id")
        if artefact.get("expired") or not run_id:
            continue
        run = _api(f"/repos/{repo}/actions/runs/{run_id}")
        if (run.get("event") in MARKER_EVENTS and run.get("conclusion") == "success"
                and run.get("path", "").split("@")[0] == workflow_path
                and (run.get("head_repository") or {}).get("full_name") == repo):
            print(f"{name}: run {run_id} passed ({run.get('html_url', '')})")
            return True
    return False


def changed_paths(event: str) -> list[str] | None:
    """The paths this run changed, or None (see _diff)."""
    return _diff(event)[0]


def _diff(event: str) -> tuple[list[str] | None, str | None, str | None]:
    """(the paths this run changed, the merge base it read them against in a merge group, the tip
    of the base branch as fetched there).

    The paths this run changed, or None when the diff cannot be read (which runs everything).

    Read against the first parent, HEAD^1. In a merge group whose workflow passes
    MERGE_GROUP_BASE_REF (`github.event.merge_group.base_ref`; every queue workflow), read against
    where HEAD leaves that branch instead: the queue merges a group when its head entry passes
    (HEADGREEN), so the head's answer has to cover every entry not yet on main. The group's
    `base_sha` is no answer: it can be the queue commit of the entry before it. So the branch is
    fetched and the diff starts at its merge base with HEAD; a fetch or a merge base that fails
    returns None, and everything runs. So does a merge group without the ref: HEAD^1 alone would
    miss every entry before the head. The merge base and the tip are None outside a merge
    group."""
    base, group, tip = "HEAD^1", None, None
    group_ref = os.environ.get("MERGE_GROUP_BASE_REF", "")
    if event == "merge_group":
        if not re.fullmatch(r"refs/heads/[A-Za-z0-9._/-]+", group_ref) or ".." in group_ref:
            return None, None, None
        try:
            _git("fetch", "--quiet", "--no-tags", "--depth=50", "origin", group_ref)
            tip = _git("rev-parse", "--verify", "FETCH_HEAD^{commit}")
            base = group = _git("merge-base", tip, "HEAD")
        except subprocess.CalledProcessError:
            return None, None, None
    try:
        return _paths(base), group, tip
    except subprocess.CalledProcessError:
        return None, None, None


def _paths(base: str) -> list[str]:
    """The paths that differ between `base` (a commit or a tree) and HEAD."""
    # NUL-separated and unquoted: a non-ASCII path comes back as itself, not C-quoted.
    return [p for p in _git(
        "-c", "core.quotePath=false", "diff", "--name-only", "-z", "--no-renames", base, "HEAD"
    ).split("\0") if p]


# -- rule 4a, the proven head ----------------------------------------------------------------------
# The queue's branch for one entry: `gh-readonly-queue/main/pr-<number>-<the commit it sits on>`.
QUEUE_ENTRY = re.compile(r"refs/heads/gh-readonly-queue/main/pr-([1-9][0-9]{0,9})-[0-9a-f]{40}")
# How far back the pull request's head is fetched, and how many commits of main's first-parent
# history its run may have been merged onto.
PROVEN_DEPTH = 50
_OID = re.compile(r"[0-9a-f]{40}")


def _merge_tree(ours: str, theirs: str) -> str:
    """The tree `git merge-tree --write-tree` makes of two commits (git 2.38 or later). Raises on
    a conflict, on no merge base within the fetched history, and on an older git."""
    lines = _git("merge-tree", "--write-tree", "--no-messages", ours, theirs).splitlines()
    if not lines or not _OID.fullmatch(lines[0]):
        raise ValueError("git merge-tree wrote no tree")
    return lines[0]


PROOF_PREFIX = "proven-pull"


def proof_pattern(workflow_key: str, number: str) -> re.Pattern[str]:
    """The name a pull request's run of `workflow_key` gives its proof: its own number, then the
    base it merged onto and the tree it tested (ci.yml's "Leave the tree" step writes it)."""
    return re.compile(rf"{re.escape(PROOF_PREFIX)}-{re.escape(workflow_key)}-{re.escape(number)}"
                      r"-([0-9a-f]{40})-([0-9a-f]{40})")


BASE_CHANGES = {"base_ref_changed", "automatic_base_change_succeeded",
                "automatic_base_change_failed"}


def _run_of(run: dict, number: int, repo: str) -> bool:
    """The run names pull request `number` alone, against main of `repo`."""
    pulls = run.get("pull_requests")
    if not isinstance(pulls, list) or not pulls:
        return False
    for pull in pulls:
        base = pull.get("base") if isinstance(pull, dict) else None
        if not (isinstance(base, dict) and pull.get("number") == number
                and base.get("ref") == "main"
                and str((base.get("repo") or {}).get("url", "")).endswith(f"/repos/{repo}")):
            return False
    return True


def proven_tree(workflow_key: str, workflow_path: str, ref: str, main_tip: str,
                tested: Callable[[str, str, str], bool] | None = None) -> tuple[str | None, str]:
    """Rule 4a: (the tree the entry's pull request's run passed, why), or (None, why not)."""
    tested = tested or tree_tested_on_github
    entry = QUEUE_ENTRY.fullmatch(ref)
    if not entry:
        return None, "the ref names no queue entry of main"
    number = entry.group(1)
    try:
        _git("fetch", "--quiet", "--no-tags", f"--depth={PROVEN_DEPTH}", "origin",
             f"refs/pull/{number}/head")
        head = _git("rev-parse", "--verify", "FETCH_HEAD^{commit}")
        if _merge_tree("HEAD^1", head) != _git("rev-parse", "--verify", "HEAD^{tree}"):
            return None, f"the head of pull request {number} is not this entry"
        bases = _git("rev-list", "--first-parent", f"--max-count={PROVEN_DEPTH}", main_tip).split()
    except (subprocess.CalledProcessError, ValueError) as exc:
        return None, f"git could not read pull request {number} ({type(exc).__name__})"
    # Written by the pull request's own run while it ran: its number and the base it merged onto
    # (HEAD^1 of its checkout). A run's `pull_requests` follows the pull request as it is now.
    proof = proof_pattern(workflow_key, number)
    if not (workflow_path.startswith(".github/workflows/") and workflow_path.count("/") == 2):
        return None, "the workflow file is unknown"
    try:
        repo = os.environ["GITHUB_REPOSITORY"]
        # A run selects its tests from the diff against the base it ran on. A pull request whose
        # base ever changed may hold a run against another branch: none of its runs proves main.
        events = _api(f"/repos/{repo}/issues/{number}/events?per_page=100")
        if not isinstance(events, list) or len(events) >= 100:
            return None, f"the events of pull request {number} cannot be read whole"
        if any(isinstance(e, dict) and e.get("event") in BASE_CHANGES for e in events):
            return None, f"the base of pull request {number} changed"
        # A run of another pull request on the same head (a stack onto another branch) tested
        # another diff: the head must be this pull request's alone, and so must the run.
        pulls = _api(f"/repos/{repo}/commits/{head}/pulls?per_page=100")
        if not (isinstance(pulls, list) and len(pulls) == 1 and isinstance(pulls[0], dict)
                and pulls[0].get("number") == int(number)):
            return None, f"head {head[:12]} is not pull request {number}'s alone"
        # The run's workflow file comes from the merge of its pull request's head and base, and
        # `/commits/<head>/pulls` lists no closed pull request: a closed one onto a branch whose
        # workflow forges the proof could have run on this head. The run must be on this pull
        # request's branch, and no other pull request, open or closed, may ever have had it.
        pull = _api(f"/repos/{repo}/pulls/{number}")
        branch = (pull.get("head") or {}).get("ref") if isinstance(pull, dict) else None
        if not (isinstance(pull, dict) and pull.get("number") == int(number)
                and isinstance(branch, str) and branch
                and ((pull.get("head") or {}).get("repo") or {}).get("full_name") == repo):
            return None, f"the branch of pull request {number} cannot be read"
        owner = repo.split("/", 1)[0]
        named = urllib.parse.quote(f"{owner}:{branch}", safe="")
        held = _api(f"/repos/{repo}/pulls?head={named}&state=all&per_page=100")
        if not (isinstance(held, list) and len(held) == 1 and isinstance(held[0], dict)
                and held[0].get("number") == int(number)):
            return None, f"branch {branch} is not pull request {number}'s alone"
        # This workflow's own runs: a busy head's runs of other workflows do not crowd them out.
        workflow = urllib.parse.quote(workflow_path.rsplit("/", 1)[-1], safe="")
        runs = _api(f"/repos/{repo}/actions/workflows/{workflow}/runs?head_sha={head}"
                    "&event=pull_request&status=success&per_page=100")
        for run in runs.get("workflow_runs", []):
            run_id = run.get("id")
            if not (isinstance(run_id, int) and run.get("event") == "pull_request"
                    and run.get("conclusion") == "success" and run.get("head_sha") == head
                    and run.get("head_branch") == branch
                    and run.get("path", "").split("@")[0] == workflow_path
                    and (run.get("head_repository") or {}).get("full_name") == repo
                    and _run_of(run, int(number), repo)):
                continue
            found = _api(f"/repos/{repo}/actions/runs/{run_id}/artifacts?per_page=100")
            for artefact in found.get("artifacts", []):
                name = proof.fullmatch(artefact.get("name") or "")
                if artefact.get("expired") or not name:
                    continue
                base, tree = name.groups()
                if base not in bases or not tested(workflow_key, tree, workflow_path):
                    continue
                try:
                    rebuilt = _merge_tree(base, head)
                except (subprocess.CalledProcessError, ValueError):
                    continue
                if rebuilt == tree:
                    return tree, (f"run {run_id} of pull request {number} passed tree {tree}, "
                                  f"its head merged onto main at {base[:12]}")
    except Exception as exc:  # noqa: BLE001 - any doubt reads the group against main (rule 6)
        return None, f"the lookup of pull request {number}'s run failed ({type(exc).__name__})"
    return None, f"no tree a run of pull request {number} passed is rebuilt from main"


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("usage: ci_scope.py <workflow-key>", file=sys.stderr)
        return 2
    key = argv[1]
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    ref = os.environ.get("GITHUB_REF", "")
    # "owner/repo/.github/workflows/ci.yml@refs/..." -> ".github/workflows/ci.yml"
    workflow_path = os.environ.get("GITHUB_WORKFLOW_REF", "").split("@")[0].split("/", 2)[-1]
    tree = _git("rev-parse", "HEAD^{tree}")
    changed, group_base, main_tip = _diff(event)
    # Rule 4a: the areas and the backend selection read the group from the tree its pull
    # request's run passed; everything else, and every doubt, reads it against main.
    reach, reach_base, proven = changed, group_base, False
    if key == "ci" and event == "merge_group":
        if group_base is None or main_tip is None:
            why = "the group's diff against main is unknown"
        elif hit := next((p for p in changed or [] if protected(p)), None):
            # The pull request's own run selects without the whole-suite rule; the queue keeps it.
            why = f"{hit} is protected"
        else:
            passed, why = proven_tree(key, workflow_path, ref, main_tip)
            if passed:
                try:
                    reach, reach_base, proven = _paths(passed), passed, True
                except subprocess.CalledProcessError:
                    why = f"git could not diff {passed} against HEAD"
        print(f"::notice::the proven head: {why}; " + (
            f"{len(reach or [])} path(s) differ from it" if proven
            else "the areas and the backend read the group against main"))
    before = os.environ.get("PUSH_BEFORE", "")
    try:
        single = event != "push" or (bool(before) and _git("rev-parse", "HEAD^1") == before)
    except subprocess.CalledProcessError:
        single = False
    draft = os.environ.get("PR_DRAFT", "") == "true"
    scope = decide(
        event=event, ref=ref, changed=changed, single_commit=single,
        tree_tested=lambda: tree_tested_on_github(key, tree, workflow_path),
        r2_checked=lambda: tree_tested_on_github(key, tree, workflow_path, R2_PREFIX),
        draft=draft,
    )
    install, install_reason = install_scope(
        event=event, changed=changed, draft=draft,
        added=lambda paths: _added_lines(group_base, paths))
    # The selection reads the whole tree (~20 s): only the workflow that runs the backend asks.
    pick, matrix, files, skip, picked = (backend_pick(scope, reach, reach_base, proven)
                                         if key == "ci"
                                         else (False, FULL_MATRIX, "", "", "not this workflow's"))
    # An area's jobs also need the answer they ran on before: the frontend `tests`, the others
    # in ci.yml `heavy`. Every other workflow (the ceiling, CodeQL, ZAP) reads the area alone.
    base_answer = ({"frontend": scope.tests, "landing": scope.heavy, "app": scope.heavy,
                    "migrations": scope.heavy, "drill": scope.heavy} if key == "ci" else {})
    areas, area_reasons = {}, []
    for area in AREAS:
        runs, why = area_scope(area, event=event, changed=reach,
                               group_known=reach_base is not None, proven=proven)
        areas[area] = runs and base_answer.get(area, True)
        area_reasons.append(why)
    lines = [f"light={str(scope.light).lower()}", f"tests={str(scope.tests).lower()}",
             f"heavy={str(scope.heavy).lower()}", f"r2={str(scope.r2).lower()}",
             f"install={str(install).lower()}", f"backend={str(scope.backend).lower()}",
             f"cover={str(scope.cover).lower()}", f"pick={str(pick).lower()}",
             *(f"{area}={str(runs).lower()}" for area, runs in areas.items()),
             f"matrix={matrix}", f"tree={tree}"]
    print(f"backend: {picked}")
    if os.environ.get("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as fh:
            fh.write("\n".join([*lines, f"files={files}", f"skip={skip}"]) + "\n")
    summary = (f"**Scope ({key}):** {scope.reason}; {install_reason}; {picked}; "
               f"{'; '.join(area_reasons)}. "
               + ", ".join(lines))
    print(summary)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as fh:
            fh.write(summary + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
