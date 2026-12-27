#!/usr/bin/env python3
"""Backtick repo paths in the docs must exist in git.

Scans backtick codespans in CLAUDE.md, .claude/**/*.md and docs/**/*.md for tokens that are
unambiguously repository paths — anchored at a known top-level directory (ANCHORS) — and fails
when the file or directory is not tracked in git. One shorthand is resolved: `scripts/X` also
counts when `backend/scripts/X`, `frontend/scripts/X` or `landing/scripts/X` exists, because docs
are written from those working directories too. This protects doc references against
renames/moves (the drift class where a guide points at a file that no longer exists).

NOT CHECKED: a path relative to a working directory — `app/services/x.py`, `src/lib/x.ts`. This
docstring used to promise those were resolved through backend/, backend/app/, frontend/ and
frontend/src/, and main() never did (#1375). Measured on 24 September 2026 before choosing between
building it and saying so: every such reference sampled in the docs that does not resolve
through those roots is correct prose — a module named without its extension
(`core/key_rotation`), a dotted symbol, runtime data under `data/`, a path relative to another
folder (`hooks/pre-push`), or a file named because it was removed ("what survives of
`services/reports.py`"). A check over that shape would fail on the right sentences.

Deliberately high-precision: tokens containing globs, placeholders, URL routes, or known
gitignored-but-real paths are skipped rather than guessed at. A missed reference is cheap; a
false alarm erodes the gate.

Runs standalone (stdlib only): python3 scripts/check_doc_paths.py
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

# Top-level anchors that make a token a repo-path claim.
ANCHORS = (
    "backend/", "frontend/", "landing/", "docs/", "scripts/", "deploy/",
    ".claude/", ".github/",
)
# Real-but-untracked prefixes (gitignored runtime/config state) — never flagged.
UNTRACKED_OK_PREFIXES = (
    "backend/.env", "backend/data/", "backend/certs/", "backend/.venv", "backend/.uv-python",
    # The pinned uv the updater installs when /usr/local/bin/uv is on another version (#1366);
    # gitignored, created at the first such update, named by updating.md.
    "backend/.uv-bin",
    "frontend/.env", "frontend/.next", "frontend/.playwright-browsers",
    # vitest's transform cache, moved off the RAM-backed /tmp on 14 September 2026 and swept by
    # the config itself; gitignored, created at the first run, named by the doc that explains why.
    "frontend/.vitest-tmp",
    "landing/dist", "private/", ".claude/settings.local.json", ".claude/projects",
    # Test fixtures generated at test runtime (tracked fixtures still checked normally).
    "backend/tests/fixtures/test_",
    # Per-box design-harness config. Deliberately untracked: it holds paths into private/ and a
    # LAN address, both of which check_public_tree.py rejects in committed files. The example
    # file beside it IS tracked, so the documented shape is still verified.
    "frontend/harness/design/local.config.json",
    # Where uploaded attachments USED to land, before they moved under `backend/data/` — the only
    # directory the hardened service may write. Kept on this list because the directory still
    # exists on any install whose files have not been copied across yet, and a doc that walks a
    # reader through that transition has to be able to name it. `backend/data/` above already
    # covers the new location, and the reason the old comment gave still holds for it: attachments
    # are FILES, the database keeps only their path, so a snapshot without them restores the
    # transaction and not the receipt.
    "backend/storage/",
    # The hosted print template's build output (`npm run build:print-template`, #2250):
    # gitignored in frontend/.gitignore, made by the build, named by import-and-reports.md.
    "frontend/print-template/",
)


def _tracked() -> set[str]:
    out = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files"], capture_output=True, text=True, check=True
    )
    return set(out.stdout.splitlines())


def _doc_files(tracked: set[str]) -> list[str]:
    docs = [f for f in tracked if f == "CLAUDE.md" or f.startswith((".claude/", "docs/"))]
    return [f for f in docs if f.endswith(".md")]


def _skippable(token: str) -> bool:
    if any(ch in token for ch in "*{<>… "):
        return True  # glob, placeholder or prose
    if "::" in token or token.startswith(("/", "http", "~")):
        return True  # symbol suffix, URL route, absolute/home path
    return token.startswith(UNTRACKED_OK_PREFIXES)


def main() -> int:
    tracked = _tracked()
    tracked_dirs = {str(Path(f).parent) for f in tracked} | {
        part for f in tracked for part in _parents(f)
    }
    problems: list[str] = []

    for md in _doc_files(tracked):
        text = (REPO_ROOT / md).read_text(encoding="utf-8", errors="replace")
        for line_no, line in enumerate(text.splitlines(), start=1):
            for token in re.findall(r"`([^`\n]+)`", line):
                token = token.strip()
                if "/" not in token or _skippable(token):
                    continue
                # Docs legitimately cite `path:line[-range]` — the path is the claim.
                token = re.sub(r":[0-9][0-9,+\-]*$", "", token)
                if not token.startswith(ANCHORS):
                    continue  # only full repo-anchored paths are claims — precision first
                normalized = token.rstrip("/")
                # `scripts/X` is also the documented shorthand for the backend/frontend/
                # landing script dirs (docs written from those working directories).
                candidates = [normalized]
                if normalized.startswith("scripts/"):
                    candidates += [f"{r}/{normalized}" for r in ("backend", "frontend", "landing")]
                if any(c in tracked or c in tracked_dirs for c in candidates):
                    continue
                problems.append(f"{md}:{line_no}: `{token}` is not a tracked file or directory")

    if problems:
        print("[doc-paths] doc references to paths that do not exist:", file=sys.stderr)
        for p in sorted(set(problems)):
            print(f"  - {p}", file=sys.stderr)
        print(
            "Fix the doc reference (the file moved/renamed?), or — for a genuinely "
            "untracked-but-real path — extend UNTRACKED_OK_PREFIXES in "
            "scripts/check_doc_paths.py with a justified entry.",
            file=sys.stderr,
        )
        return 1
    print("[doc-paths] every anchored doc path reference resolves")
    return 0


def _parents(path: str) -> list[str]:
    parts = path.split("/")[:-1]
    return ["/".join(parts[: i + 1]) for i in range(len(parts))]


if __name__ == "__main__":
    raise SystemExit(main())
