#!/usr/bin/env python3
"""Every operator script must be reachable from something that runs it.

The sibling gates (`check_doc_paths.py`, `check_doc_commands.py`) verify that what the docs
CLAIM exists really does. This one checks the opposite direction — that what exists is
claimed somewhere — because that is the direction the drift actually ran:

`backend/scripts/fix_balance_snapshots.py` shipped a repair for wrong balance history and
was referenced by nothing but its own test: no row in `docs/scripts.md`, no call from the
installer, no migration. A self-hoster had no way to learn it existed, and every gate in the
suite was green.

WHAT THIS DOES AND DOES NOT CATCH

Reachable means: any mention of the module or its filename outside the script itself and
outside the test tree — a doc, the installer or another shell script, a Makefile target, a
migration, a scheduled job, another module that imports it. The bar is deliberately low. The
point is to force a decision about how a thing gets run, not to dictate which answer.

So this catches total omission, not under-automation. `backfill_investment_quantity.py` has
a `docs/scripts.md` row and still sat unrun for a release while ticker'd holdings quietly
stopped price-tracking; a documented manual step passes this gate. Deciding that a given
repair should not need a human at all stays a judgement call — this only guarantees the
question was asked once, in writing.

Runs standalone (stdlib only): python3 scripts/check_scripts_reachable.py
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

SCRIPT_DIRS = ("backend/scripts/", "scripts/")

# Not operator entry points: package glue and helpers imported by other scripts. These are
# reached through Python's import machinery, which the mention scan below already sees.
EXEMPT_NAMES = {"__init__.py", "__main__.py", "conftest.py"}

# Text files worth scanning for a mention. Binary and generated trees are skipped.
SCANNABLE_SUFFIXES = {
    ".py", ".md", ".sh", ".toml", ".cfg", ".ini", ".yml", ".yaml", ".json",
    ".txt", ".service", ".timer", ".mk", "",
}
SKIP_PREFIXES = (
    "frontend/node_modules/", "landing/node_modules/", "frontend/.next/",
)


def _tracked() -> list[str]:
    out = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files"], capture_output=True, text=True, check=True
    )
    return out.stdout.splitlines()


def _is_script(path: str) -> bool:
    if not path.startswith(SCRIPT_DIRS) or not path.endswith(".py"):
        return False
    name = Path(path).name
    return name not in EXEMPT_NAMES and not name.startswith("_")


def _scannable(path: str) -> bool:
    if path.startswith(SKIP_PREFIXES):
        return False
    return Path(path).suffix in SCANNABLE_SUFFIXES


def _is_test(path: str) -> bool:
    """Tests never count as a reference — not even a test of a different script.

    An early draft only discounted a script's OWN test file, which let
    `test_backfill_duplicate_exclusion.py` vouch for `fix_balance_snapshots.py` and the gate
    reported all-clear on the very gap it was written to catch. A test exercises the code; it
    does not run it in production. That is the whole distinction being enforced here.
    """
    name = Path(path).name
    return "/tests/" in f"/{path}" or name.startswith("test_") or name.endswith("_test.py")


def _unregistered_scheduled_jobs() -> list[str]:
    """`_scheduled_*` functions in app/main.py that nothing registers.

    The same drift as an unreachable script, one layer up: `_scheduled_merchant_refresh`
    shipped a weekly merchant refresh, was never passed to `scheduler.add_job`, and every gate
    stayed green — the job did not fail, it never existed. A gate cannot see its own reach, so
    this one checks the opposite direction the file-mention scan cannot: a scheduled-job
    DEFINITION must be referenced at least once outside its own `def` line. `add_job` is the
    normal reference; a call from another function also counts — the bar is deliberately low,
    the point is that SOME path runs it.
    """
    main_py = REPO_ROOT / "backend/app/main.py"
    try:
        text = main_py.read_text(encoding="utf-8")
    except OSError:
        return ["backend/app/main.py unreadable"]
    defined = re.findall(r"^(?:async )?def (_scheduled_\w+)\(", text, flags=re.MULTILINE)
    dead: list[str] = []
    for name in defined:
        refs = [
            m for m in re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", text)
            if not re.match(rf"(?:async )?def {re.escape(name)}\(",
                            text[text.rfind("\n", 0, m.start()) + 1 : m.end() + 1])
        ]
        if not refs:
            line = text[: text.index(f"def {name}(")].count("\n") + 1
            dead.append(f"backend/app/main.py:{line} {name}")
    return dead


def main() -> int:
    tracked = _tracked()
    scripts = [p for p in tracked if _is_script(p)]
    if not scripts:
        print("check_scripts_reachable: no operator scripts found — is the repo checked out?")
        return 1

    haystack: list[tuple[str, str]] = []
    for path in tracked:
        if not _scannable(path):
            continue
        try:
            haystack.append((path, (REPO_ROOT / path).read_text(encoding="utf-8")))
        except (OSError, UnicodeDecodeError):
            continue

    unreachable: list[str] = []
    for script in scripts:
        stem = Path(script).stem
        # `scripts.foo`, `scripts/foo.py`, `foo.py`, or a bare `foo` as a make/module target.
        # The lookbehind excludes only word characters, NOT a dot: `python -m scripts.foo` is
        # the most common way this repo invokes a script, and it is a genuine reference.
        pattern = re.compile(rf"(?<!\w){re.escape(stem)}(?![\w])")
        found = False
        for path, text in haystack:
            if path == script or _is_test(path):
                continue
            if pattern.search(text):
                found = True
                break
        if not found:
            unreachable.append(script)

    if unreachable:
        print("Operator scripts that nothing references:\n")
        for script in unreachable:
            print(f"  {script}")
        print(
            "\nEach one needs a way to be reached before it counts as shipped. Pick one:\n"
            "  - a row in docs/scripts.md, if a human is meant to run it deliberately;\n"
            "  - a call from install.sh / scripts/apply_update.sh, if every install needs it;\n"
            "  - an Alembic data migration, if it is a one-off repair (alembic_version is the\n"
            "    only per-install ledger this app has);\n"
            "  - a scheduled job in app/main.py, if it must retry or needs the network.\n"
            "A script referenced only by its own test is a repair nobody runs."
        )
        return 1

    dead_jobs = _unregistered_scheduled_jobs()
    if dead_jobs:
        print("Scheduled-job functions that nothing registers:\n")
        for job in dead_jobs:
            print(f"  {job}")
        print(
            "\nA `_scheduled_*` function with no `add_job` (and no caller) is a job that never\n"
            "existed: it does not fail, it does not log, and every other gate stays green.\n"
            "Register it or delete it — deciding which is the point."
        )
        return 1

    print(
        f"check_scripts_reachable: OK — all {len(scripts)} operator script(s) referenced, "
        "all scheduled-job functions registered."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
