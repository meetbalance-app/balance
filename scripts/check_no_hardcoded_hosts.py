#!/usr/bin/env python3
"""Fail when tracked files reference infrastructure that nobody owns.

Motivated by a real incident: a nonexistent ``app.meetbalance.app`` host was hardcoded in the
landing (browser ``preconnect`` hints), shipped, and no test noticed — it lives between "code"
and "running system". This guard catches that class cheaply:

- **R1 — invented subdomain.** Any ``<label>.meetbalance.app`` whose full host is NOT in the
  owned-host registry (``KNOWN_HOSTS``) is flagged, ANYWHERE in tracked files (code *and* docs —
  the original stray host survived only in a doc). The apex ``meetbalance.app`` itself is the real,
  owned domain used all over (landing copy, smoke tests, report footers) and is deliberately NOT
  matched — this is about *invented* hosts, not the owned one.
- **R2 — private-address literal.** A ``192.168.x`` / ``10.x`` / ``172.16-31.x`` address baked into
  a tracked file (a specific box's LAN IP has no business in a published repo), and since #1995 the
  other ranges a box is reached on: shared address space ``100.64-127.x`` (a Tailscale node),
  link-local ``169.254.x`` and ``fe80::``, IPv6 unique-local ``fc00::/7`` (``fd12:3456::1``), and a
  ``<machine>.<tailnet>.ts.net`` name. Code, docs, Markdown and tests are all in scope — a real
  development-box LAN IP once reached a tracked test file while tests and docs were exempt.
  Skipped: machine-generated lockfiles (their pinned versions and hashes produce dotted-quad
  lookalikes in bulk), binary files, the untracked ``private/`` tree, and the addresses in
  ``WELL_KNOWN_ADDRESSES``, which every cloud or every network shares and so name no box. A
  deliberately synthetic address (a test fixture, a doc example) carries the same-line allow marker.

Escape hatch: put ``balance:allow-host`` in a comment on the same line (e.g. a "don't do this"
example, or a genuinely-intended reference). Mirrors ``# balance:allow-contract`` in
``check_migration_expand_only.py``.

HONEST LIMIT: this only knows the ``*.meetbalance.app`` shape and the private ranges above. A wholly
invented *different* domain (say ``balance-api.example``) or a URL assembled at runtime is NOT
caught — that would need a full host allowlist and is more maintenance than it's worth today.

Stdlib only. Prints an actionable list and exits non-zero on any finding.
"""

from __future__ import annotations

import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

# Hostnames we actually own / operate. A `<label>.meetbalance.app` not in this set is invented.
# Lower-case; hostnames are case-insensitive.
KNOWN_HOSTS: frozenset[str] = frozenset(
    {
        "meetbalance.app",  # the apex — never matched by R1 (no subdomain label), listed for clarity
        "demo.meetbalance.app",  # the deliberate public demo sandbox
    }
)

# Opt-out marker for a single line (a doc example, or an intended reference).
ALLOW_MARKER = "balance:allow-host"

# R1: <label>.meetbalance.app  (the apex alone has no leading label, so it never matches).
SUBDOMAIN_RE = re.compile(r"\b([a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.meetbalance\.app)\b", re.IGNORECASE)

# R2: private-address literals, octet-validated + boundary-anchored so version strings like
# "1.10.0.0" don't match mid-token: RFC 1918, shared address space (100.64.0.0/10, where Tailscale
# numbers its nodes), IPv4 link-local, and IPv6 unique-local (fc00::/7) and link-local (fe80::/10)
# with two groups or more, so a bare `fe80:` prefix in a pattern is no address. And a tailnet's
# MagicDNS name; a placeholder such as `<machine>.<tailnet>.ts.net` has no label to match.
_OCTET = r"(?:25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])"
PRIVATE_IP_RE = re.compile(
    rf"\b(?:"
    rf"192\.168\.{_OCTET}\.{_OCTET}"
    rf"|10\.{_OCTET}\.{_OCTET}\.{_OCTET}"
    rf"|172\.(?:1[6-9]|2[0-9]|3[01])\.{_OCTET}\.{_OCTET}"
    rf"|100\.(?:6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])\.{_OCTET}\.{_OCTET}"
    rf"|169\.254\.{_OCTET}\.{_OCTET}"
    rf")\b"
    rf"|(?<![\w:.])f(?:[cd][0-9a-f]{{2}}|e[89ab][0-9a-f])(?::[0-9a-f]{{0,4}}){{2,7}}(?![\w:])"
    rf"|\b[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.ts\.net\b",
    re.IGNORECASE,
)

# Addresses in those ranges that name no box, each for its reason: what every cloud or every
# network shares, and the first address of a range written as the range. Exact literals, never a
# pattern, so a real address beside them is still read.
WELL_KNOWN_ADDRESSES: dict[str, str] = {
    "169.254.169.254": "the metadata address of every large cloud, refused as an outbound target",
    "100.100.100.200": "Alibaba Cloud's metadata address, refused as an outbound target",
    "fd00:ec2::254": "the AWS metadata address over IPv6, refused as an outbound target",
    "169.254.0.0": "the link-local range itself, written as 169.254.0.0/16",
    "100.64.0.0": "the shared address space itself, written as 100.64.0.0/10",
    "fe80::": "the IPv6 link-local range itself, written as fe80::/10",
    "fd00::": "the unique-local range's first prefix, written as the range",
    "fe80::1": "the first link-local host, the example every manual gives",
    "fd00::1": "the first host of fd00::/8, a prefix no generated unique-local address has",
}

# An SVG is text and is read like any other (#1995).
BINARY_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".woff", ".woff2",
    ".ttf", ".otf", ".zip", ".gz", ".db", ".sqlite",
}

# R2 (private IPs) skips only machine-generated files, whose pinned versions and hashes produce
# dotted-quad lookalikes en masse. Docs, Markdown and tests ARE scanned: a real development-box LAN
# IP once reached a tracked test file through exactly that gap, and prose is where a box address is
# most likely to be written down. Synthetic fixture addresses carry the same-line allow marker.
# R1 (invented subdomains) intentionally scans everything (except this file).
_IP_SKIP_DIRS = ("private/",)
_IP_SKIP_SUFFIXES = (".lock",)
_IP_SKIP_NAMES = ("package-lock.json",)

SELF_NAME = "check_no_hardcoded_hosts.py"
# The checker itself, by its place: a file elsewhere that only shares its name is read (#1995).
SELF_PATH = "scripts/" + SELF_NAME


@dataclass(frozen=True)
class Finding:
    path: str
    line_no: int
    rule_id: str
    message: str
    line: str


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _tracked_files(root: Path) -> list[Path]:
    proc = subprocess.run(  # list-form, no shell
        ["git", "ls-files", "-z"],  # git from PATH
        cwd=root, capture_output=True, check=True,
    )
    return [root / item.decode("utf-8") for item in proc.stdout.split(b"\x00") if item]


def _is_probably_binary(path: Path) -> bool:
    if path.suffix.lower() in BINARY_SUFFIXES:
        return True
    try:
        return b"\x00" in path.read_bytes()[:4096]
    except OSError:
        return True


def _ip_in_scope(rel: str) -> bool:
    if any(rel.startswith(d) for d in _IP_SKIP_DIRS):
        return False
    if rel.endswith(_IP_SKIP_SUFFIXES):
        return False
    return Path(rel).name not in _IP_SKIP_NAMES


def _scan_line(rel: str, line_no: int, line: str) -> list[Finding]:
    if ALLOW_MARKER in line:
        return []
    findings: list[Finding] = []

    for m in SUBDOMAIN_RE.finditer(line):
        host = m.group(1).lower()
        if host not in KNOWN_HOSTS:
            findings.append(Finding(
                rel, line_no, "invented_host",
                f"'{m.group(1)}' is not an owned host (known: {', '.join(sorted(KNOWN_HOSTS))})",
                line.strip(),
            ))

    if _ip_in_scope(rel):
        for m in PRIVATE_IP_RE.finditer(line):
            if m.group(0).lower() in WELL_KNOWN_ADDRESSES:
                continue
            findings.append(Finding(
                rel, line_no, "private_ip",
                f"private-IP literal '{m.group(0)}' baked into source",
                line.strip(),
            ))

    return findings


def run_scan(root: Path) -> list[Finding]:
    findings: list[Finding] = []
    for path in _tracked_files(root):
        rel = path.relative_to(root).as_posix()
        if rel == SELF_PATH or _is_probably_binary(path):
            continue
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        # A file that is not UTF-8 is read as Latin-1, every byte a character, not skipped (#1995).
        try:
            content = raw.decode("utf-8")
        except UnicodeDecodeError:
            content = raw.decode("latin-1")
        for idx, line in enumerate(content.splitlines(), start=1):
            findings.extend(_scan_line(rel, idx, line))
    return findings


def main() -> int:
    root = _repo_root()
    try:
        findings = run_scan(root)
    except subprocess.CalledProcessError as exc:
        print("[host-guard] failed to enumerate tracked files", file=sys.stderr)
        print(exc.stderr.decode("utf-8", errors="ignore"), file=sys.stderr)
        return 2

    if not findings:
        print("[host-guard] no hardcoded invented hosts or private IPs")
        return 0

    print(f"[host-guard] found {len(findings)} issue(s) — infrastructure that nobody owns:")
    for f in findings:
        print(f"  - {f.path}:{f.line_no} [{f.rule_id}] {f.message} :: {f.line}")
    print(
        "\nFix: point at an owned host (or an env-supplied setting), add it to KNOWN_HOSTS in "
        f"scripts/{SELF_NAME} if it is genuinely ours, or annotate the line with "
        f"'{ALLOW_MARKER}' if the reference is intentional (e.g. a doc example)."
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
