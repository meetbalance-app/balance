#!/usr/bin/env python3
"""The three whitespace rules the pre-commit hooks enforce, measured over the whole tree.

WHY THIS EXISTS. `.pre-commit-config.yaml` runs `end-of-file-fixer` and `trailing-whitespace`, and
`check_precommit_parity.py` recorded both as deliberately uncovered with this reason:

    "prettier and ruff impose this on the paths that matter; no repo-wide stage"

Measured, that was false in both halves. `prettier` runs on `**/*.{ts,tsx,js,mjs,css}` and never
sees a `.py`; `ruff check` is run without `ruff format` and its selected groups are
`E, F, I, B, SIM, S, UP, C4`, while `W391` (blank line at end of file) lives in `W`. So the paths
"that matter" were exactly the paths nobody covered, and the tree proved it: **22 tracked text
files carried a bad final newline, one carried trailing whitespace, and the full gate was green
over all of them** (#598, measured 30 aug 2026 — the issue counted twelve on `6d2a6b62` and it had
grown to twenty-two, which is what an uncovered rule does).

WHAT IT COSTS WHEN IT IS NOT GATED, and this is the reason it is worth a stage rather than a shrug:
the hook does not merely refuse, it REWRITES the file and then fails. So the first commit to touch
one of these stops halfway, with a modified working tree the author did not ask for — and inside an
apply script that lands several commits, the ones after it never run at all.

WHAT THIS DOES NOT COVER, stated so a pass is not mistaken for a proof:
  · `check-merge-conflict` — still uncovered, and honestly so: a conflict marker cannot survive a
    commit that compiles, and there is no repo-wide stage for it.
  · nothing else ruff says. `EXE001` IS checked below, and that was a decision rather than an
    oversight: the preflight runs ruff only inside `backend/`, so the hook lints `scripts/` and no
    stage does, and 15 files there carried a shebang without an executable bit. Widening the ruff
    stage to `scripts/` was the obvious repair and was MEASURED before being chosen — it lands 38
    findings under a wider rule set (RUF100, FURB167, PLW1510, S603/S607), none of them about this,
    and #615 already tracks that cleanup. Landing 38 unrelated errors to gate one is how a gate
    arrives red and gets turned off. So the one rule that bites is checked here, exactly, and the
    rest waits for #615.

BINARY FILES ARE SKIPPED THE WAY THE HOOK SKIPS THEM. `end-of-file-fixer` carries `types: [text]`,
so a PNG that does not end in a newline is not a finding. A first draft of this check tested every
tracked file and reported 84, of which 62 were fonts, icons and screenshots — a gate that cries
wolf gets ignored (CLAUDE.md), and 62 false ones would have buried the 22 real.

Run: python3 scripts/check_file_hygiene.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def is_text(raw: bytes) -> bool:
    """The heuristic `identify` uses for `types: [text]`: no NUL byte in the opening chunk."""
    return b"\x00" not in raw[:8192]


def main() -> int:
    listing = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, text=True, check=False
    )
    if listing.returncode != 0:
        print("[file-hygiene] cannot list tracked files — not a git checkout?", file=sys.stderr)
        return 1

    bad_eof: list[str] = []
    bad_trailing: list[str] = []
    bad_mode: list[str] = []
    # The ruff hook's own exclusions, so this cannot report what that hook would never see.
    ruff_hook_excludes = (".claude/hooks/", "docs/records/")
    for rel in filter(None, listing.stdout.split("\0")):
        path = ROOT / rel
        if not path.is_file() or path.is_symlink():
            continue
        raw = path.read_bytes()
        if not raw or not is_text(raw):
            continue
        # An empty final line, or no final newline at all — both are what the fixer rewrites.
        if raw.endswith(b"\n\n") or not raw.endswith(b"\n"):
            bad_eof.append(rel)
        text = raw.decode("utf-8", "replace")
        if any(line != line.rstrip() for line in text.split("\n")):
            bad_trailing.append(rel)
        if (
            rel.endswith(".py")
            and raw.startswith(b"#!")
            and not rel.startswith(ruff_hook_excludes)
            and not path.stat().st_mode & 0o111
        ):
            bad_mode.append(rel)

    if not bad_eof and not bad_trailing and not bad_mode:
        print(
            "[file-hygiene] OK — every tracked text file ends in exactly one newline, carries no "
            "trailing whitespace, and no shebang sits on a file the shell cannot run.\n"
            "NOT measured here: merge-conflict markers, and every ruff rule other than EXE001 "
            "over scripts/ — the ruff stage covers backend/ only, and #615 carries the rest."
        )
        return 0

    if bad_eof:
        print(f"[file-hygiene] {len(bad_eof)} file(s) with a bad final newline:", file=sys.stderr)
        for rel in bad_eof:
            print(f"  - {rel}", file=sys.stderr)
    if bad_trailing:
        print(f"[file-hygiene] {len(bad_trailing)} file(s) with trailing whitespace:", file=sys.stderr)
        for rel in bad_trailing:
            print(f"  - {rel}", file=sys.stderr)
    if bad_mode:
        print(
            f"[file-hygiene] {len(bad_mode)} file(s) with a shebang but no executable bit "
            f"(ruff EXE001, which the pre-commit hook enforces and no other stage sees):",
            file=sys.stderr,
        )
        for rel in bad_mode:
            print(f"  - {rel}   → chmod +x {rel}", file=sys.stderr)
    print(
        "\nThe pre-commit hooks `end-of-file-fixer` and `trailing-whitespace` refuse these AND "
        "rewrite them, so the next commit to touch one stops halfway with a modified tree.\n"
        "Fix: strip the trailing blank line / whitespace. Do NOT add an exception here — this "
        "gate exists because the previous exception was a sentence that measured nothing.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    sys.exit(main())
