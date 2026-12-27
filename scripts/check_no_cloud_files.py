#!/usr/bin/env python3
"""Fail when the hosting side of Balance Cloud reappears in this repository.

This repository becomes public at release. The cluster that hosts paying customers must not: its
stacks name the nodes, its dashboard holds the Docker socket, and its scripts know where a
customer's database lives. On 10 October 2026 that side moved to a private repository of its own,
and this guard keeps it out of this tree.

Two rules, both over tracked files only:

- **R1 — a hosting path.** A tracked path under one of ``DENIED_PREFIXES`` (``deploy/cloud/``,
  ``cloud-dashboard/``, ``stacks/``, ``cloud-image/``) or equal to one of ``DENIED_PATHS``. This
  catches the files as they were, and a copy that keeps its place.
- **R2 — a hosting marker.** A line naming something that exists only on the cluster: the
  scale-to-zero plugin, the swarm node, the tenant data share, the swarm registry, or a tenant
  stack file. This catches a copy that was renamed, which R1 cannot see.

Escape hatch: ``balance:allow-cloud`` on the same line, for the rare doc that must quote one of
these names. Mirrors ``balance:allow-host`` in ``check_no_hardcoded_hosts.py``.

HONEST LIMIT: a hosting file with none of these markers, under a name nobody thought of, is not
caught. The guard is the cheap half; the other half is that the hosting work has its own repository
and its own issues, so there is no reason to put it here.

Stdlib only. Prints an actionable list and exits non-zero on any finding.
"""

from __future__ import annotations

import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

SELF_NAME = "check_no_cloud_files.py"
ALLOW_MARKER = "balance:allow-cloud"
PRIVATE_REPO = "meetbalance-app/balance-cloud"

DENIED_PREFIXES: tuple[str, ...] = (
    "deploy/cloud/",
    "cloud-dashboard/",
    "stacks/",
    "cloud-image/",
)
DENIED_PATHS: frozenset[str] = frozenset({"docs/ops/cloud.md"})

# Names that exist on the cluster and nowhere in the app.
MARKERS: tuple[tuple[str, str], ...] = (
    (r"sablier", "the scale-to-zero plugin runs on the cluster, not in the app"),
    (r"balance-swarm-\d", "a swarm node has no business in this repository"),
    (r"/mnt/san/balance-data", "the tenant data share belongs to the hosting side"),
    (r"127\.0\.0\.1:5000/meetbalance", "the swarm registry belongs to the hosting side"),
    (r"docker-stack-[a-z]+\.yml", "a swarm stack belongs to the hosting side"),
)
MARKER_RE = re.compile("|".join(f"(?P<m{i}>{p})" for i, (p, _) in enumerate(MARKERS)), re.I)

# Machine-generated and binary files are not read for markers.
SKIP_SUFFIXES: frozenset[str] = frozenset(
    {".lock", ".png", ".jpg", ".jpeg", ".gif", ".ico", ".woff", ".woff2", ".pdf", ".gz", ".zip"}
)
SKIP_NAMES: frozenset[str] = frozenset({"package-lock.json", "uv.lock"})


@dataclass(frozen=True)
class Finding:
    """A refusal names WHERE, never WHAT.

    This guard runs in CI, and this repository becomes public, so its own output is published. A
    guard that printed the line it refuses would publish the cluster detail it exists to keep out.
    """

    path: str
    line_no: int
    rule_id: str
    message: str


def _repo_root() -> Path:
    out = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        capture_output=True,
        check=True,
    )
    return Path(out.stdout.decode().strip())


def _tracked_files(root: Path) -> list[str]:
    out = subprocess.run(
        ["git", "-C", str(root), "ls-files"],
        capture_output=True,
        check=True,
    )
    return [line for line in out.stdout.decode("utf-8", errors="ignore").splitlines() if line]


def _denied_path(path: str) -> str | None:
    if path in DENIED_PATHS:
        return "the cluster's own documentation"
    for prefix in DENIED_PREFIXES:
        if path.startswith(prefix):
            return f"a hosting path ({prefix})"
    return None


def _marker_findings(root: Path, path: str) -> list[Finding]:
    name = Path(path).name
    if name in SKIP_NAMES or Path(path).suffix.lower() in SKIP_SUFFIXES:
        return []
    if path in {f"scripts/{SELF_NAME}", "backend/tests/test_no_cloud_files.py"}:
        return []
    try:
        text = (root / path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    findings: list[Finding] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        if ALLOW_MARKER in line:
            continue
        match = MARKER_RE.search(line)
        if not match:
            continue
        index = int((match.lastgroup or "m0")[1:])
        findings.append(Finding(path, line_no, "R2", MARKERS[index][1]))
    return findings


def run_scan(root: Path) -> list[Finding]:
    findings: list[Finding] = []
    for path in _tracked_files(root):
        reason = _denied_path(path)
        if reason is not None:
            findings.append(Finding(path, 1, "R1", reason))
            continue
        findings.extend(_marker_findings(root, path))
    return findings


def main() -> int:
    root = _repo_root()
    try:
        findings = run_scan(root)
    except subprocess.CalledProcessError as exc:
        print("[cloud-guard] failed to enumerate tracked files", file=sys.stderr)
        print(exc.stderr.decode("utf-8", errors="ignore"), file=sys.stderr)
        return 2

    if not findings:
        print("[cloud-guard] no hosting-side files in this tree")
        return 0

    print(f"[cloud-guard] found {len(findings)} hosting-side reference(s):")
    for f in findings:
        print(f"  - {f.path}:{f.line_no} [{f.rule_id}] {f.message}")
    print(
        f"\nFix: the hosting side lives in {PRIVATE_REPO}, which stays private. Move the file "
        f"there, or annotate the line with '{ALLOW_MARKER}' when a doc must quote the name."
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
