#!/usr/bin/env python3
"""The hygiene gate can actually fail — one assertion per shape it claims to catch.

A gate that has only ever been seen green is a gate nobody has tested. This one replaced an
UNCOVERED entry whose whole defect was that it asserted something no run could check (#598), so
shipping it without proving it fires would repeat the mistake one level up.

Each case builds a throwaway git checkout carrying exactly one bad file, runs the real script
against it, and demands a non-zero exit that names that file. The clean case demands zero — without
it, a check that always failed would pass every case above.

Run: python3 scripts/test_file_hygiene.py
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
GATE = HERE / "check_file_hygiene.py"


def run_against(files: dict[str, bytes], modes: dict[str, int] | None = None) -> tuple[int, str]:
    """Build a one-file git repo, drop `check_file_hygiene.py` into it, and run it there."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "scripts").mkdir()
        copied = root / "scripts" / "check_file_hygiene.py"
        copied.write_bytes(GATE.read_bytes())
        # WITH ITS EXECUTABLE BIT. `write_bytes` drops the mode, so the copy tripped the gate's own
        # EXE001 rule and every clean case came back red — a harness defect that looked exactly
        # like a gate defect, which is the whole reason this file exists.
        copied.chmod(0o755)
        for rel, body in files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
            if modes and rel in modes:
                path.chmod(modes[rel])
        subprocess.run(["git", "init", "-q"], cwd=root, check=True)
        subprocess.run(["git", "add", "-A"], cwd=root, check=True)
        proc = subprocess.run(
            [sys.executable, "scripts/check_file_hygiene.py"],
            cwd=root, capture_output=True, text=True,
        )
        return proc.returncode, proc.stdout + proc.stderr


CASES: list[tuple[str, dict[str, bytes], dict[str, int] | None, bool, str]] = [
    ("a clean tree passes", {"app/ok.py": b"x = 1\n"}, None, False, ""),
    ("a trailing blank line fails", {"app/bad.py": b"x = 1\n\n"}, None, True, "app/bad.py"),
    ("a missing final newline fails", {"app/bad.py": b"x = 1"}, None, True, "app/bad.py"),
    ("trailing whitespace fails", {"app/bad.py": b"x = 1   \ny = 2\n"}, None, True, "app/bad.py"),
    (
        "a shebang without an executable bit fails",
        {"scripts/tool.py": b"#!/usr/bin/env python3\nx = 1\n"},
        {"scripts/tool.py": 0o644},
        True,
        "scripts/tool.py",
    ),
    (
        "an executable shebang passes",
        {"scripts/tool.py": b"#!/usr/bin/env python3\nx = 1\n"},
        {"scripts/tool.py": 0o755},
        False,
        "",
    ),
    # The false-positive class that a first draft got wrong: 62 of 84 findings were binaries.
    (
        "a binary file with no final newline is not a finding",
        {"assets/logo.png": b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00"},
        None,
        False,
        "",
    ),
    # The ruff hook excludes these two trees, so this gate must not report what it would never see.
    (
        "a non-executable shebang under .claude/hooks is not a finding",
        {".claude/hooks/h.py": b"#!/usr/bin/env python3\nx = 1\n"},
        {".claude/hooks/h.py": 0o644},
        False,
        "",
    ),
]


def main() -> int:
    failures = 0
    for name, files, modes, should_fail, needle in CASES:
        code, out = run_against(files, modes)
        failed = code != 0
        ok = failed == should_fail and (not needle or needle in out)
        print(f"  {'✓' if ok else '✗'} {name}")
        if not ok:
            failures += 1
            print(f"      exit={code} expected_fail={should_fail}")
            for line in out.strip().splitlines()[:6]:
                print(f"      {line}")
    if failures:
        print(f"\n[file-hygiene-test] {failures} case(s) wrong — the gate does not do what it says.")
        return 1
    print(f"\n[file-hygiene-test] OK — {len(CASES)} cases, each shape proven to fail and to pass.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
