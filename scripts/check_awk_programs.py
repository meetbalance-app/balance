#!/usr/bin/env python3
"""Parse the repo's awk programs under gawk, the awk CI runs them with (#2189).

THE PATH THE LOCAL GATE DID NOT WALK. This box has mawk only, and a runner has gawk. On 6 October
2026 an awk program with a variable named `load` passed every local stage and stopped CI: gawk
refuses that name (`@load`) and mawk does not. Every single-quoted awk program in a tracked shell
file is handed to gawk here with its `-v` names, and parsed without being run (`--pretty-print`
writes the program out instead of running it).

WHERE GAWK IS NOT INSTALLED it parses nothing, says so and passes: the gate lists it as not run.
Stdlib only. Exit 0: every program parsed, or gawk absent. 1: gawk refused a program.

    python3 scripts/check_awk_programs.py              # every tracked *.sh file
    python3 scripts/check_awk_programs.py FILE...      # these files
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

_QUOTED = r"\"(?:[^\"\\]|\\.)*\"|'[^']*'|[^\s'\"]+"
_PROGRAM = re.compile(
    rf"\bawk((?:\s+(?:-v\s+\w+=(?:{_QUOTED})|-F\s*(?:{_QUOTED})))*)\s+'([^']*)'"
)
_NAME = re.compile(r"-v\s+(\w+)=")


def programs(text: str) -> list[tuple[int, list[str], str]]:
    """Each awk program in a shell file: its line, the names its `-v` options set, its text."""
    return [
        (text.count("\n", 0, found.start()) + 1, _NAME.findall(found.group(1)), found.group(2))
        for found in _PROGRAM.finditer(text)
    ]


def _tracked() -> list[Path]:
    listed = subprocess.run(
        ["git", "ls-files", "*.sh"], cwd=REPO, capture_output=True, text=True, check=True
    )
    return [REPO / line for line in listed.stdout.splitlines() if line]


def main(argv: list[str]) -> int:
    files = [Path(arg) for arg in argv] or _tracked()
    gawk = shutil.which("gawk")
    if gawk is None:
        print("[awk] NOT RUN: gawk is not installed, so no awk program was parsed the way CI runs it")
        return 0
    parsed, refused = 0, []
    for path in files:
        for line, names, program in programs(path.read_text(encoding="utf-8")):
            options = [arg for name in names for arg in ("-v", f"{name}=0")]
            answer = subprocess.run(
                [gawk, "--pretty-print=/dev/null", *options, "--", program],
                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30,
            )
            parsed += 1
            if answer.returncode != 0:
                refused.append(f"{path}:{line}: {(answer.stderr or answer.stdout).strip()}")
    if refused:
        print(f"[awk] gawk refused {len(refused)} of {parsed} awk program(s):")
        for finding in refused:
            print(f"  {finding}")
        return 1
    print(f"[awk] {parsed} awk program(s) in {len(files)} shell file(s) parse under gawk")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
