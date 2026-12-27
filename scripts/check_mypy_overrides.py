#!/usr/bin/env python3
"""Ratchet the mypy per-module ``disable_error_code`` quarantine so it can only **shrink**.

``backend/pyproject.toml`` runs mypy repo-wide with ``assignment``/``arg-type``/``attr-defined``
enabled (they exist to catch type-confusion on the money/aggregation/FX paths). The remaining
offenders are quarantined in ``[[tool.mypy.overrides]]`` blocks that ``disable_error_code`` per
module. That quarantine list is only meant to shrink as modules are typed toward ``strict = true``
— never to grow. Until now that rule lived in an inline "never widen" comment;
this makes it a mechanical gate.

The gate pins every (module, code) pair in ``QUARANTINE`` (#1594). It used to pin the NUMBER of
modules, so a code added to a module already on the list, or one module swapped for another, kept
the number and passed:

* a pair the pin does not hold → FAIL: a module or a code was quarantined (the thing we forbid).
* a pair the pin holds and pyproject no longer does → FAIL: you tightened the list — lock the gain
  in by deleting that line from ``QUARANTINE`` in the SAME change (the ratchet only moves down).
* equal → pass.

Because the only way to make a passing change is to delete a pair (never to add one), the
quarantine is a one-way ratchet. Stdlib only (``tomllib``, Python 3.11+), so it runs in the release
preflight and in CI next to the other repo-hygiene checks.

Usage:
  python3 scripts/check_mypy_overrides.py           # check (exit non-zero on violation)
  python3 scripts/check_mypy_overrides.py --list     # list each quarantined module + its codes
"""

from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
PYPROJECT = REPO_ROOT / "backend" / "pyproject.toml"

# Every quarantined `module: code` pair (`*` for `ignore_errors`). This may only ever be edited by
# DELETING a line, in lockstep with removing the code from the override in pyproject.toml.
QUARANTINE = frozenset({
    "app.api.v1.endpoints.dashboard_reports: arg-type",
    "app.api.v1.endpoints.transactions: attr-defined",
    "app.core.config: arg-type",
    "app.main: arg-type",
    "app.main: assignment",
    "app.main: attr-defined",
    "app.services.assistant: arg-type",
    "app.services.assistant: assignment",
    "app.services.assistant_agent: arg-type",
    "app.services.categorization: assignment",
    "app.services.categorization: attr-defined",
    "app.services.categorization_governance: arg-type",
    "app.services.categorization_governance: assignment",
    "app.services.categorization_ml: attr-defined",
    "app.services.category_memory: attr-defined",
    "app.services.copilot_digest: arg-type",
    "app.services.insights: arg-type",
    "app.services.merchant_lookup: attr-defined",
    "app.services.recurring_expenses: arg-type",
    "app.services.report_planner: assignment",
    "app.services.report_planner: attr-defined",
    "app.services.sync_service: arg-type",
    "app.services.sync_service: attr-defined",
    "app.services.transfer_matcher: arg-type",
    "app.services.transfer_matcher: assignment",
})

# `[tool.mypy]` keys that switch checking off where no pair can be pinned (#1371, #1594).
GLOBAL_OFF = ("disable_error_code", "ignore_errors", "exclude")
# A file's own mypy config, read from a comment in it — where this gate did not look (#1594).
_INLINE = re.compile(r"^\s*#\s*mypy:", re.MULTILINE)


def _quarantined_modules(pyproject: Path) -> dict[str, list[str]]:
    """Map each module with a mypy ``disable_error_code`` override to its disabled codes.

    ``ignore_errors = true`` counts too, as the code ``*`` (#1371): it quarantines a module more
    completely than any code list, and it was not counted at all.
    """
    data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
    overrides = data.get("tool", {}).get("mypy", {}).get("overrides", [])
    modules: dict[str, list[str]] = {}
    for block in overrides:
        codes = list(block.get("disable_error_code") or [])
        if block.get("ignore_errors"):
            codes.append("*")
        if not codes:
            continue
        raw = block.get("module", [])
        names = [raw] if isinstance(raw, str) else list(raw)
        for name in names:
            # A module in two blocks would be a config bug; union the codes so it still counts once.
            modules.setdefault(name, [])
            for code in codes:
                if code not in modules[name]:
                    modules[name].append(code)
    return modules


def _pairs(modules: dict[str, list[str]]) -> set[str]:
    return {f"{name}: {code}" for name, codes in modules.items() for code in codes}


def main(argv: list[str]) -> int:
    if not PYPROJECT.is_file():
        print(f"ERROR: {PYPROJECT} not found")
        return 1

    modules = _quarantined_modules(PYPROJECT)
    pairs = _pairs(modules)

    # THE WAYS AROUND THE LIST, each refused (#1371, #1594). A module that no longer exists still
    # counted as quarantined (`app.services.investment_price_sync` did, after the file was gone), so
    # the list could be "kept" by an entry that quarantined nothing. A wildcard quarantines a
    # package that can grow without the list moving. A GLOBAL disable_error_code, ignore_errors or
    # exclude silences code without touching the list at all, and so does an inline `# mypy:`
    # comment, which configures a file from inside it.
    problems: list[str] = []
    mypy = tomllib.loads(PYPROJECT.read_text(encoding="utf-8")).get("tool", {}).get("mypy", {})
    for key in GLOBAL_OFF:
        if mypy.get(key):
            problems.append(f"a GLOBAL {key} = {mypy[key]!r} in [tool.mypy] — quarantine per module instead")
    for name in sorted(modules):
        if "*" in name.split("."):
            problems.append(f"{name}: a wildcard — name each module")
            continue
        relative = Path(*name.split("."))
        if not ((PYPROJECT.parent / relative).with_suffix(".py").is_file()
                or (PYPROJECT.parent / relative / "__init__.py").is_file()):
            problems.append(f"{name}: no such module in backend/ — remove its override")
    for path in sorted((PYPROJECT.parent / "app").rglob("*.py")):
        if _INLINE.search(path.read_text(encoding="utf-8", errors="replace")):
            problems.append(f"{path.relative_to(PYPROJECT.parent).as_posix()}: an inline `# mypy:` comment "
                            f"— quarantine the module in pyproject.toml, where this gate reads it")
    if problems:
        print("mypy override ratchet FAILED:\n  " + "\n  ".join(problems))
        return 1

    if "--list" in argv:
        print(f"mypy disable_error_code overrides ({len(modules)} modules, {len(pairs)} pairs):")
        for name in sorted(modules):
            print(f"  {name}: {', '.join(sorted(modules[name]))}")
        return 0

    added, removed = sorted(pairs - QUARANTINE), sorted(QUARANTINE - pairs)
    if added:
        print(
            "mypy override ratchet FAILED — quarantined and not pinned:\n  " + "\n  ".join(added) + "\n"
            "The quarantine list may only shrink. Type the module instead of disabling a code, or "
            "scope the ignore to the exact line with `# type: ignore[code]  # why it is safe`."
        )
    if removed:
        print(
            "mypy override ratchet: no longer quarantined:\n  " + "\n  ".join(removed) + "\n"
            "Nice — now lock it in by deleting those lines from QUARANTINE in "
            "scripts/check_mypy_overrides.py so the ratchet can't slip back up."
        )
    if added or removed:
        return 1

    print(f"mypy override ratchet passed ({len(modules)} modules, {len(pairs)} module:code pairs; none added).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
