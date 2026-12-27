#!/usr/bin/env python3
"""Gate: no endpoint may read an ORM attribute AFTER attempting a best-effort write.

THE CLASS THIS EXISTS FOR. It has bitten three times — the auth session touch (#403), the
envelope board and the categorization policy (both #421). Each time the shape was identical: a
handler attempts a write, the write is skipped under a held SQLite lock, and the code afterwards
reads an attribute off an ORM instance the rollback has just expired. `expire_on_commit=False`
hides it on the happy path, because it only governs the COMMIT; a ROLLBACK expires regardless.
The read is then IO on an async session and raises MissingGreenlet — a raw 500 on a request
whose answer was fully computable.

HOW IT IS CAUGHT. Not statically: deciding whether a name still refers to a live ORM instance
means following assignments through helpers, and every approximation of that either misses the
real cases or drowns the real ones in safe ones. Instead the existing tests are re-run with the
skip forced (tests/skip_commit_chaos.py), which makes the defect raise on its own. No heuristic,
no new assertions to keep in step with the code.

SCOPE IS DERIVED, NOT LISTED. The call sites are found by grep and mapped to the tests that
exercise them; a call site with no covering test fails this gate rather than passing quietly.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "backend" / "app"
TESTS = ROOT / "backend" / "tests"
HELPER = "commit_best_effort"

# Tests that legitimately depend on the write LANDING, not on the read surviving the skip.
# A skipped commit changes what the next request sees, so these assert on state that cannot
# exist when nothing is persisted. Each needs a stated reason; the list must stay tiny — a
# growing allowlist means the gate is being worked around rather than the code fixed.
ALLOWLIST = {
    "tests/test_budget_envelopes.py::test_a_month_refuses_to_close_while_an_older_one_is_open":
        "asserts a refusal that requires an OLDER month's envelope rows to have been persisted; "
        "with every commit skipped there is no older open month to refuse for.",
}


def fail(msg: str) -> None:
    print(f"[read-before-write] FAIL — {msg}")
    sys.exit(1)


def call_sites() -> list[Path]:
    found = []
    for path in APP.rglob("*.py"):
        if path.name == "best_effort_commit.py":
            continue
        text = path.read_text(encoding="utf-8")
        if re.search(rf"\b{HELPER}\s*\(", text):
            found.append(path)
    return sorted(found)


def covering_tests(sites: list[Path]) -> tuple[list[str], list[str]]:
    """Map each call site to the test files that drive it, via its router prefix."""
    files: set[str] = set()
    uncovered: list[str] = []
    test_texts = {p: p.read_text(encoding="utf-8") for p in sorted(TESTS.glob("test_*.py"))}
    for site in sites:
        text = site.read_text(encoding="utf-8")
        is_endpoint = "api/v1/endpoints" in site.as_posix()
        if is_endpoint:
            # An endpoint module is driven through its URL. A bare router (no prefix=) is mounted
            # under its own module name, which is what the segment is called everywhere here.
            m = re.search(r'prefix="(/[^"]+)"', text)
            needle = f"/api/v1{m.group(1) if m else '/' + site.stem}"
            looked_for = needle
        else:
            # A SERVICE module has no URL at all, and pretending it does was this gate's own bug:
            # it went looking for `/api/v1/api_key_service` and reported "no covering test" for a
            # path no test could ever contain. A service is driven by NAME, so that is what is
            # searched for — an import of the module, or its dotted use.
            needle = site.stem
            looked_for = f"the name {needle!r}"
        hits = [p for p, t in test_texts.items() if needle in t]
        if not hits:
            uncovered.append(f"{site.relative_to(ROOT)} (looked for {looked_for} in tests)")
        files.update(str(p.relative_to(ROOT / "backend")) for p in hits)
    return sorted(files), uncovered


def main() -> None:
    sites = call_sites()
    if not sites:
        fail(f"no {HELPER} call sites found — the gate would pass vacuously")

    files, uncovered = covering_tests(sites)
    if uncovered:
        fail(
            "these best-effort write paths have no test that drives them, so the skip path is "
            "unmeasured:\n  " + "\n  ".join(uncovered)
        )

    print(f"[read-before-write] {len(sites)} call site(s), {len(files)} covering test file(s)")
    env = {**os.environ, "BALANCE_CHAOS_SKIP_COMMITS": "1"}
    cmd = ["uv", "run", "--no-sync", "pytest", "-q", "--no-header", "-p", "no:randomly", *files]
    for node in ALLOWLIST:
        cmd += ["--deselect", node]
    proc = subprocess.run(cmd, cwd=ROOT / "backend", env=env, capture_output=True, text=True)
    if proc.returncode != 0:
        tail = "\n".join(proc.stdout.strip().splitlines()[-25:])
        fail(
            "with every best-effort commit skipped, these tests broke. A MissingGreenlet here "
            "means an ORM attribute is read AFTER the write attempt — move the read before it.\n"
            + tail
        )
    print("[read-before-write] every best-effort write path survives its own skip")


if __name__ == "__main__":
    main()
