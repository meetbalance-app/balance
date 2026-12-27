#!/usr/bin/env python3
"""Print the STOP guard's readings of the project's own big scripts against its bound (#2325).

The Bash STOP guard (`.claude/hooks/guard_protected_paths_bash.py`) reads a script a command runs
within `_MAX_SCRIPT_READINGS` readings; past that bound the script is "a script this guard cannot
read", and `bash install.sh` is refused on every checkout, since every checkout has ignored files.
Measured 12 October 2026, main's `install.sh` took 1176 of 1200: one more 21-reading helper was
enough to fail the hook test in the preflight. This check prints each script's readings, the bound
and the margin, so whoever changes `install.sh` or `apply_update.sh` sees the room left before a
gate goes red; it fails only when the guard would refuse the script. The hook test
(`test_the_projects_own_scripts_and_a_home_path_are_read`) keeps its earlier alarm at three quarters.
"""

from __future__ import annotations

import importlib.util
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
HOOK = ROOT / ".claude" / "hooks" / "guard_protected_paths_bash.py"
SCRIPTS = ("install.sh", "scripts/apply_update.sh")


def main() -> int:
    sys.path.insert(0, str(HOOK.parent))
    spec = importlib.util.spec_from_file_location("guard_bash_readings", HOOK)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    bound = module._MAX_SCRIPT_READINGS
    failed = False
    for script in SCRIPTS:
        seen = module._ScriptsRead()
        verdict = module._judge_discard(f"bash {script}", ["!! backend/.env"], seen=seen)
        used = bound - seen.left
        print(f"{script}: {used} of {bound} readings, {bound - used} left")
        if verdict is not None:
            failed = True
            print(f"  refused by the guard: {verdict[0]}", file=sys.stderr)
    if failed:
        print(
            "A script past the bound is refused on every checkout: slim it, or ask the owner to raise "
            "_MAX_SCRIPT_READINGS in .claude/hooks/guard_protected_paths_bash.py.",
            file=sys.stderr,
        )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
