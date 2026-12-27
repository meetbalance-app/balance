#!/usr/bin/env python3
"""A suppression says why — and the list of those that do not may only shrink (#1371, #1594).

WHY THIS EXISTS. A `# noqa`, a `# type: ignore` or an `eslint-disable` switches a check off on one
line. Without a reason the next reader cannot tell a deliberate exception from a silenced bug, and
nothing ever asks again. Measured on 24 September 2026: 298 of 422 suppressions in the tree carried
no reason, 152 of them added in the three weeks before. Writing 298 reasons at once, many in STOP
files, is a separate pass; this gate stops the list growing and makes every shrink permanent.

WHAT COUNTS AS A REASON. After the codes, at least two words: `# noqa: BLE001 — the page shows the
error`, `# type: ignore[arg-type]  # the CHECK constraint holds it`, `// eslint-disable-next-line
no-console -- the finding a green run must show`. The codes alone are not a reason.

PER ITEM, NOT A COUNT (#1594). The first version pinned how MANY carried no reason, so a bare one
added in the change that repaired another kept the number and passed. Each is now an item: its file
and the suppression as written (`backend/app/main.py: # noqa: F401`), pinned in
`suppressions_without_reason.txt` as often as the file carries it. No line number, so an edit above
it moves nothing; another file or other codes is another item.

* an item the list does not hold → FAIL: a new suppression without a reason. Add the reason.
* an item the list holds and the tree no longer has → FAIL: delete its line in the same change.
* equal → pass.

A `# type: ignore` outside `backend/app` suppresses nothing: mypy checks that directory and no
other. They were half the list and were deleted (#1594); a new one is told to go, not to explain.

Stdlib only; runs in the preflight and in CI. ``--list`` prints every bare suppression in the
list's own form.
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]

#: One line per suppression without a reason. Edit ONLY by deleting lines, to what the gate measured.
BASELINE = Path(__file__).resolve().parent / "suppressions_without_reason.txt"

#: The one directory mypy checks (`uv run mypy app` in the preflight and in CI).
MYPY_CHECKS = "backend/app/"

_PY = re.compile(r"#\s*(noqa|type:\s*ignore)(\[[^\]]*\]|:\s*[A-Z]+\d+(\s*,\s*[A-Z]+\d+)*)?(?P<rest>.*)$")
_WORDS = re.compile(r"[A-Za-z]{2,}")


def _says_why(rest: str) -> bool:
    return len(_WORDS.findall(rest)) >= 2


def bare_suppressions(files: list[Path]) -> list[tuple[str, str]]:
    """(`path:line`, item) per suppression without a reason; the item is what the list pins."""
    found: list[tuple[str, str]] = []
    for path in files:
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        name = path.relative_to(REPO).as_posix()
        for number, line in enumerate(lines, start=1):
            if path.suffix == ".py":
                match = _PY.search(line)
                if not match or _says_why(match.group("rest")):
                    continue
                written = line[match.start() : match.start("rest")]
            elif "eslint-disable" in line and ("//" in line or "/*" in line) and "--" not in line:
                written = line[line.index("eslint-disable") :].split("*/")[0]
            else:
                continue
            found.append((f"{name}:{number}", f"{name}: {' '.join(written.split())}"))
    return found


def pinned() -> Counter[str]:
    lines = BASELINE.read_text(encoding="utf-8").splitlines()
    return Counter(line.strip() for line in lines if line.strip() and not line.startswith("#"))


def tracked_sources() -> list[Path]:
    out = subprocess.run(["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True, check=True).stdout
    return [
        REPO / name
        for name in out.split()
        if name.endswith((".py", ".ts", ".tsx", ".mjs")) and "node_modules" not in name
    ]


def main(argv: list[str]) -> int:
    bare = bare_suppressions(tracked_sources())
    if "--list" in argv:
        print("\n".join(sorted(item for _, item in bare)))
        return 0
    now, held = Counter(item for _, item in bare), pinned()
    new, gone = now - held, held - now
    listed = BASELINE.relative_to(REPO).as_posix()
    if new:
        print(f"[suppression-reasons] FAIL — {sum(new.values())} suppression(s) without a reason that {listed} does not hold:")
        for item in sorted(new):
            where = ", ".join(w for w, i in bare if i == item)
            path, written = item.split(": ", 1)
            dead = written.startswith("#") and "ignore" in written and not path.startswith(MYPY_CHECKS)
            print(f"  {where}  {written}" + ("  — mypy checks backend/app only; this suppresses nothing, delete it" if dead else ""))
        print(
            "  A new `# noqa` / `# type: ignore` / `eslint-disable` must say why after its codes "
            "(`# noqa: BLE001 — why`, `-- why` for ESLint). `--list` names them all."
        )
    if gone:
        print(f"[suppression-reasons] FAIL — {sum(gone.values())} line(s) in {listed} the tree no longer has:")
        for item in sorted(gone):
            print(f"  {item}" + (f"  (x{gone[item]})" if gone[item] > 1 else ""))
        print(f"  Lock the gain in: delete those lines from {listed}.")
    if new or gone:
        return 1
    print(f"[suppression-reasons] OK — {len(bare)} suppressions without a reason, each one on the list (it only shrinks)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
