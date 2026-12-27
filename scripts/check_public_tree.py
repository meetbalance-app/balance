#!/usr/bin/env python3
"""Fail when a tracked file is not safe to publish.

Motivated by the open-sourcing pass: this repository was written for years as a *private* one, so
tracked files accumulated references that only make sense on the owner's machines — a path into
the gitignored ``private/`` tree, an internal box or mirror codename, a pointer to a Claude-memory
note that exists nowhere else, an unfinished legal draft, a placeholder repo slug. None of those
break a test; all of them are wrong (or leak internal topology) the moment the repo is public.

Rules, over TRACKED files only:

- **R1 — private-path reference.** A followable ``private/<something>`` path, alone or with a
  directory in front (an absolute path, ``./``, ``../``, ``$HOME/``; #1995). ``private/`` is
  gitignored, so a public reader who follows the pointer finds nothing. A bare ``private/`` with no
  path after it (the ``.gitignore`` entry itself) is deliberately NOT matched.
  ``SPEC/…`` is deliberately not matched either, by the owner's decision of 24 September 2026
  (#1375): it cites the designer's non-public specification, which CLAUDE.md names as the one
  source for the report builder's deviations — the repo cites it by number and holds no copy,
  so the citation is the reference and not a dead end.
  Two more shapes of the same dead end since #1375: a followable path into the audit reports and
  the records under ``docs/`` (``docs/audit/<file>``, ``docs/records/<file>``; both directories
  are gitignored, and their bare ``.gitignore`` entries and exclude globs have nothing to follow),
  and an audit finding number (``audit #N``, ``audit-N``, ``audit backlog #N``), which numbers a
  finding in those reports rather than an issue anyone else can open: cite the public issue, or
  say the reason in words. One file keeps its number on purpose (``AUDIT_POINTER_KEPT``): a merged
  migration's log text is history. HONEST LIMIT: it reads one line at a time, so a number split
  over two lines, or a lettered id (``audit P2``), is not caught.
- **R2 — internal infrastructure token.** A codename for a box or a non-public mirror, anywhere in
  any tracked file, case-insensitive. This rule has **no escape hatch**. The WORDLIST is not in
  this file (#1571, the owner's decision of 27 September 2026): a list naming what must never be
  published was itself published with the checker. It lives in the gitignored private tree, one
  name per line (``WORDLIST_ENV`` points elsewhere, e.g. at a file CI writes from a secret), and
  every mode reads it through ``load_internal_tokens``, as does the commit-message hook. A missing
  or empty list is said out loud on every run — R2 then checks nothing, and that must never look
  like a clean result. In GitHub Actions it is red (#1734), except on a pull request from a fork
  and a Dependabot run, which receive no repository secret (``wordlist_may_be_absent``).
- **R3 — Claude-memory pointer.** ``[[some-memory]]`` or the phrase ``memory `some-name``` in a
  tracked ``.md`` file points at a note that exists only on the owner machine.
- **R4 — unresolved decision marker.** The literal ``[DECIDE`` anywhere under ``docs/``. The legal
  drafts that used it have been moved out of the tree; this keeps an unfinished legal or policy
  draft from being published again.
- **R5 — placeholder / wrong-slug GitHub URL under ``.github/``.** The literal ``OWNER/REPO``
  placeholder, or a ``github.com/<owner>/<repo>`` whose slug is not this project's. **Third-party
  references are exempt by construction**, not by allow-marker: a workflow ``uses:`` line (pinned
  action) and a ``/releases/`` or ``/archive/`` download URL (vendored tool binaries such as
  gitleaks and osv-scanner) are skipped, because those legitimately point at other repositories.
- **R6 — licence presence and identity.** ``LICENSE`` must exist at the repo root and carry the
  AGPL-3.0 identifying text. Publishing with no licence, or with the licence swapped, must fail.
- **R7 — an account number that could be someone's (#1318).** An IBAN whose check digits hold
  must be one of ``EXAMPLE_IBANS``: the examples the IBAN registry and the banks publish, which a
  reader recognises as examples. A made-up number with a valid check cannot be told from a real
  account by anyone reading the tree, and a fixture copied from a statement looks exactly like
  one, so neither may be published. An IBAN whose check fails, or whose check digits are 00, 01
  or 99 (never issued), is no valid IBAN as written and stays legal: the demo data and many
  fixtures use those on purpose (``NL00…``). Every finding prints its line with the account part
  of each IBAN masked, so the checker never repeats the number it refuses. HONEST LIMIT: it reads
  the check digits, not the account: the check digits follow from the bank code and account
  number, so a copied account with its check digits changed passes, and anyone can compute the
  real ones again. A made-up number needs an invented account part too (a bank code such as
  ``TEST``, or a run like ``0123456789``), and only a reviewer can see that it has one. It also
  knows the lengths of the European IBAN countries only, reads upper case, and a number split over
  two lines is not seen.

Second mode: ``--commit-range A..B`` runs the R2 wordlist over the *commit messages* in that range,
so an internal codename cannot enter public history through a message rather than a file. It skips
cleanly (exit 0) when the range is empty or git cannot resolve it. It reads each commit's AUTHOR
and COMMITTER name and email too (#1571): a box whose git identity carries an internal name leaks
it exactly as a message would. One line it cannot see at pull-request time is the co-author trailer
GitHub adds to a squash merge, because GitHub writes it after the checks ran; ci-health runs this
same mode over the last day of ``main`` so that line is read once it exists.

Third mode: ``--history-sweep REPO_DIR`` is the ONE-TIME gate for a history rewrite. The two modes
above only ever see one tree or one range; this one proves an entire rewritten history before it is
pushed, because after the push it is immutable and a miss is permanent. It scans **every commit
message and every blob reachable from any ref** for:

- the R2 wordlist — the same ``load_internal_tokens`` the tree scan uses, so the list cannot
  diverge between the two;
- private address literals (RFC 1918, shared address space, link-local, IPv6 unique-local, a
  tailnet name) — ``PRIVATE_IP_RE`` imported from ``check_no_hardcoded_hosts.py``, again the one
  definition rather than a re-spelling, with the addresses it lists as naming no box left out;
- optional extra patterns from ``--extra-patterns FILE``, for content fragments that must not be
  written down in a public file (a purged legal draft, say). A missing file is tolerated: a public
  CI checkout has no ``private/`` tree and must not fail for its absence.

Allow-markers are NOT honoured in this mode: history cannot be annotated after the fact, so a
marker inside a historical blob would be meaningless. The ONLY allow mechanism is
``HISTORY_BASELINE`` — an exact enumeration of known-benign ``(file, literal)`` pairs, in the same
shape as the ``expected_red`` allowlist in ``check_ci_health.py``. It exists because a few synthetic
fixture addresses legitimately live in history forever; without it the gate could never go green and
an operator would learn to ignore it. Anything not enumerated still fails, including any new private
address, and the development-box address is deliberately absent — the rewrite must remove it and
this sweep is what proves it gone.

Fourth mode: ``--release-files FILE...`` reads what a release publishes (#1990): its text and every
file it attaches, and each file inside an attached tarball, with the tree's line rules and R2. A
SQLite file among them is a finding, as in the tree, and so is a name that is no file: a glob that
matched nothing must never read as clean. release.yml runs it before the publishing job may start.
It used to attach the full git-cliff notes, the whole history with old trailers in it, and nothing
read them. HONEST LIMIT: binary files are skipped, as in the tree, and a tarball inside a tarball is
read as one binary file.

Escape hatch: put ``balance:allow-public`` in a comment on the same line for R1, R3, R4, R5 and
R7 — R2 has none. Every tracked text file is read: an SVG, a file that only shares this checker's
name, and a file that is not UTF-8 (read as Latin-1) were skipped without a word until #1995. Mirrors ``# balance:allow-host`` in ``check_no_hardcoded_hosts.py``.

HONEST LIMIT: this is a wordlist-and-shape checker, not a secret scanner (``scan_secret_patterns.py``
and gitleaks do that) and not a judge of prose. A newly-invented internal codename, an
owner-personal anecdote, or a private path spelled some other way is NOT caught — add the token
here when one appears.

Stdlib only. Prints an actionable list and exits non-zero on any finding.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tarfile
from dataclasses import dataclass, replace
from pathlib import Path

# The private-address rule lives in the sibling guard; import it rather than re-spelling the
# pattern, so the two checkers can never disagree about what a private address looks like. Both
# scripts live in scripts/, which is sys.path[0] when this file is run directly but not imported.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_no_hardcoded_hosts import PRIVATE_IP_RE, WELL_KNOWN_ADDRESSES  # after the sys.path line

# Opt-out marker for a single line. Deliberately NOT honoured for R2 (internal tokens).
ALLOW_MARKER = "balance:allow-public"

# R1: a followable path into the gitignored private/ tree. A bare `private/` (the .gitignore
# entry, or the string in a skip-list) has nothing to follow and is not matched. A directory in
# front of it is matched too (#1995): an absolute path, `./`, `../` or `$HOME/` is the most
# followable form there is, and the lookbehind that refused a `/` or a `.` let every one through.
PRIVATE_PATH_RE = re.compile(r"(?<![\w-])private/[\w./-]+")

# The one line R1's private half leaves alone, as an exact (file, literal) pair: the shell guard
# names the directory it refuses to run anything from. Under .claude/hooks/, so marking the line
# is hook work, kept out of #1995; the pair goes when the line carries the marker.
PRIVATE_PATH_KEPT: tuple[tuple[str, str], ...] = (
    (".claude/hooks/guard_protected_paths_bash.py", "private/plans"),
)

# R1, the audit reports and records (#1375). Both directories under docs/ are gitignored like
# private/, and "audit #N" numbers a finding inside the reports. Constants of their own rather
# than a wider PRIVATE_PATH_RE: that one is imported by the commit-message guard
# (.claude/hooks/guard_commit_message.py) and fed to the history sweep's message rules, and
# widening it would start refusing commit messages and fail the one-time sweep on every old
# message that cites an audit number — a decision this rule does not take. `pip-audit`,
# `--no-audit` and `egress-policy: audit` carry no number after the word and stay green.
AUDIT_PATH_RE = re.compile(r"(?<![\w-])docs/(?:audit|records)/[\w.-][\w./-]*")
AUDIT_NUMBER_RE = re.compile(
    r"(?<![\w-])audit(?: (?:backlog|finding|[a-z]))? ?[#-]\d+", re.IGNORECASE,
)

# The one line R1's audit half leaves alone, as an exact (file, literal) pair — the shape of
# HISTORY_BASELINE, never a pattern or a directory. A merged migration is history (the owner's
# decision of 24 September 2026, #1375): its log text is what already ran on every install.
# audit-52 is #164. `test_public_tree_rules.py` fails when the pair stops matching its file.
AUDIT_POINTER_KEPT: tuple[tuple[str, str], ...] = (
    ("backend/alembic/versions/20260726_repair_duplicate_damaged_snapshots.py", "audit-52"),
)

# R2: internal infrastructure codenames — development/web boxes and the non-public mirror. The list
# itself lives in the gitignored private tree (#1571); see the module docstring. One name per line,
# `#` comments and blank lines ignored.
WORDLIST_ENV = "PUBLIC_TREE_WORDLIST"
WORDLIST_NAME = "public-tree-wordlist.txt"


def wordlist_path() -> Path:
    """Where the R2 wordlist is read from: `WORDLIST_ENV` when set, else the private tree."""
    override = os.environ.get(WORDLIST_ENV)
    return Path(override) if override else Path(__file__).resolve().parents[1] / "private" / WORDLIST_NAME


def load_internal_tokens(path: Path | None = None) -> tuple[re.Pattern[str] | None, str]:
    """(R2 pattern, a sentence about it). The pattern is None when the list is missing or empty, and
    the sentence then says R2 checked nothing — every caller prints it, none may drop it."""
    path = path or wordlist_path()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None, (f"R2 NOT CHECKED — no internal-name wordlist at {path}. Put one name per "
                      f"line there, or point {WORDLIST_ENV} at the file.")
    tokens = [s.strip() for s in text.splitlines() if s.strip() and not s.strip().startswith("#")]
    if not tokens:
        return None, f"R2 NOT CHECKED — the internal-name wordlist at {path} is empty."
    # Longest-first so the most specific match is the one reported.
    pattern = re.compile(
        r"\b(?:" + "|".join(re.escape(t) for t in sorted(tokens, key=len, reverse=True)) + r")\b",
        re.IGNORECASE,
    )
    return pattern, f"R2: {len(tokens)} internal name(s) from the wordlist"


def wordlist_may_be_absent() -> str | None:
    """Why this run may go on without the R2 wordlist, or None when it must have it (#1734).

    Outside GitHub Actions the list lives in the private tree, and a checkout without one says so and
    passes, as before. In Actions it comes from a repository secret, which a pull request from a fork
    and a Dependabot run never receive; every other run there must have it. It ended 0 with a
    warning, so the required job stayed green having checked no internal name at all. An event this
    cannot read is not a fork.
    """
    if os.environ.get("GITHUB_ACTIONS") != "true":
        return "a local run"
    if os.environ.get("GITHUB_ACTOR") == "dependabot[bot]":
        return "a Dependabot run, which gets no repository secret"
    if os.environ.get("GITHUB_EVENT_NAME") == "pull_request":
        try:
            event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
            head_repo = ((event.get("pull_request") or {}).get("head") or {}).get("repo")
        except (KeyError, OSError, ValueError, AttributeError):
            return None
        if not head_repo or head_repo.get("full_name") != os.environ.get("GITHUB_REPOSITORY"):
            return "a pull request from a fork, which gets no repository secret"
    return None

# R3: Claude-memory pointers — `[[memory-name]]` wiki-links and the phrase "memory `name`".
MEMORY_LINK_RE = re.compile(r"\[\[[a-z0-9][a-z0-9._-]*\]\]", re.IGNORECASE)
MEMORY_PHRASE_RE = re.compile(r"\bmemory\s+`[^`]+`", re.IGNORECASE)

# R4: an unresolved decision marker left in a draft.
DECIDE_TOKEN = "[DECIDE"  # noqa: S105 — a marker literal, not a credential

# R5: the public repository this project actually lives in, plus the placeholder slug that ships
# in unedited GitHub templates.
OWN_SLUG = "meetbalance-app/balance"
PLACEHOLDER_SLUG = "OWNER/REPO"
GITHUB_SLUG_RE = re.compile(r"github\.com/([A-Za-z0-9._-]+/[A-Za-z0-9._-]+)")
# Lines that legitimately reference someone else's repository: a pinned action and a tool download.
_THIRD_PARTY_LINE_RE = re.compile(r"^\s*(?:-\s*)?uses:\s")
_THIRD_PARTY_URL_RE = re.compile(r"github\.com/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+/(?:releases|archive)/")

# R6: the identifying lines of the licence we publish under.
LICENSE_NAME = "LICENSE"
LICENSE_MARKERS: tuple[str, ...] = (
    "GNU AFFERO GENERAL PUBLIC LICENSE",
    "Version 3, 19 November 2007",
)

# R7: the IBANs a tracked file may carry with a valid check (#1318). Every entry is published as an
# example — by the SWIFT IBAN registry (one per country), in a bank's own format or test
# documentation, or in the EU's table of IBAN examples — and the Dutch ones read as one at a
# glance. Where a test needs a second account at the same bank, it takes an example of another
# bank or country rather than a new number: an entry added here must be a published example too,
# never a number made up with a computed check.
EXAMPLE_IBANS: frozenset[str] = frozenset({
    "NL91ABNA0417164300",  # IBAN registry, the Netherlands
    "NL02ABNA0123456789",  # the EU's (EUIPO) table of IBAN examples
    "NL20INGB0001234567",  # the usual ING example in IBAN documentation
    "NL69INGB0123456789",  # ING's developer sandbox scenarios
    "NL44RABO0123456789",  # Rabobank's export format descriptions
    "NL71INGB0009876543",  # ING's CSV format description, the counter account of its sample rows
    "DE89370400440532013000",  # IBAN registry, Germany
    "DE68210501700012345678",  # the German Wikipedia's IBAN example, the German landing's second account (#1903)
    "BE68539007547034",  # IBAN registry, Belgium
    "LU280019400644750000",  # IBAN registry, Luxembourg
    "FR1420041010050500013M02606",  # IBAN registry, France
    "GB29NWBK60161331926819",  # IBAN registry, the United Kingdom
    "GB82WEST12345698765432",  # the common United Kingdom example
    "GB33BUKB20201555555555",  # the common United Kingdom example at Barclays
    "AT611904300234573201",  # IBAN registry, Austria
    "CH9300762011623852957",  # IBAN registry, Switzerland
    "ES9121000418450200051332",  # IBAN registry, Spain
    "IE29AIBK93115212345678",  # IBAN registry, Ireland
    "IT60X0542811101000000123456",  # IBAN registry, Italy
    "PT50000201231234567890154",  # IBAN registry, Portugal
})
# The length of an IBAN per country, from the registry. A code not listed is not read as an IBAN.
IBAN_LENGTHS: dict[str, int] = {
    "AD": 24, "AT": 20, "BE": 16, "BG": 22, "CH": 21, "CY": 28, "CZ": 24, "DE": 22, "DK": 18,
    "EE": 20, "ES": 24, "FI": 18, "FO": 18, "FR": 27, "GB": 22, "GI": 23, "GL": 18, "GR": 27,
    "HR": 21, "HU": 28, "IE": 22, "IS": 26, "IT": 27, "LI": 21, "LT": 20, "LU": 20, "LV": 21,
    "MC": 27, "MT": 31, "NL": 18, "NO": 15, "PL": 28, "PT": 25, "RO": 24, "SE": 24, "SI": 19,
    "SK": 24, "SM": 27, "VA": 22,
}
# Written whole (`NL91ABNA0417164300`) or in groups of four (`NL91 ABNA 0417 1643 00`).
IBAN_RE = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d{2}(?:[A-Z0-9]{11,30}|(?: [A-Z0-9]{1,4}){3,8})(?![A-Za-z0-9])")


def _iban_check_holds(iban: str) -> bool:
    """The ISO 7064 mod-97 check every real IBAN passes."""
    moved = iban[4:] + iban[:4]
    return int("".join(str(int(ch, 36)) for ch in moved)) % 97 == 1


def _unlisted_ibans(line: str) -> list[str]:
    """The IBANs on `line` whose check holds and that are not a published example."""
    found: list[str] = []
    for m in IBAN_RE.finditer(line):
        compact = m.group(0).replace(" ", "")
        length = IBAN_LENGTHS.get(compact[:2])
        # Grouped, the last group may run into the next word; whole, the token is the IBAN.
        if length is None or len(compact) < length or (" " not in m.group(0) and len(compact) != length):
            continue
        iban = compact[:length]
        # Check digits 00, 01 and 99 are never issued (ISO 13616), so such a number is nobody's
        # even where the arithmetic passes: 00 does wherever 97 would.
        if iban[2:4] not in {"00", "01", "99"} and _iban_check_holds(iban) and iban not in EXAMPLE_IBANS:
            found.append(iban)
    return found


def _mask_ibans(line: str) -> str:
    """`line` with the account part of every IBAN-shaped token replaced, so a finding never prints
    the number it refuses."""
    return IBAN_RE.sub(lambda m: m.group(0)[:8] + "…", line)


# An SVG is text, and is read like any other (#1995): a path or an account number in a `<text>`
# is published as plainly as one in a Markdown file.
BINARY_SUFFIXES = {
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".pdf", ".woff", ".woff2",
    ".ttf", ".otf", ".zip", ".gz", ".db", ".sqlite",
}

SELF_NAME = "check_public_tree.py"
# The checker itself, by its place in the tree: a file elsewhere that only shares its name is read
# (#1995).
SELF_PATH = "scripts/" + SELF_NAME

# Known-benign findings for --history-sweep ONLY, enumerated exactly: one entry per
# (file, literal) pair, never a pattern. Same shape and intent as the expected_red allowlist in
# check_ci_health.py — a documented exception that keeps the gate meaningful, because a gate that
# can never go green is a gate people learn to ignore.
#
# It is currently empty and should stay that way. An infrastructure address must NEVER be
# baselined here: this sweep is precisely what proves such an address is absent, so suppressing
# one would defeat the entire gate. Test fixtures use RFC 5737 documentation ranges
# (192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24), which the private-IP rule does not match, so
# they need no entry either.
HISTORY_BASELINE: tuple[tuple[str, str], ...] = (
    # Empty by design: this repository starts from a clean tree with no prior history, so
    # there is nothing benign-but-flagged left to suppress. Keep it empty — an entry here
    # silences a real finding, and a future reader would trust it without re-deriving why.
)


def _is_baselined(path: str, matched: str) -> bool:
    """True when this exact (file, literal) pair is a documented known-benign historical finding.

    Both halves must match: the same address in a different file, or a different address in a
    baselined file, is still a finding.
    """
    return any(
        entry_path in path and matched == literal
        for entry_path, literal in HISTORY_BASELINE
    )


@dataclass(frozen=True)
class Finding:
    path: str
    line_no: int
    rule_id: str
    message: str
    line: str
    # The exact text that matched. Only the history sweep needs it (to compare against
    # HISTORY_BASELINE); it defaults to empty so the tree-scan call sites are unchanged.
    matched: str = ""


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


def _scan_line(
    rel: str, line_no: int, line: str, token_re: re.Pattern[str] | None = None,
) -> list[Finding]:
    findings: list[Finding] = []
    # Every finding prints this line, and a line can break two rules: masked once here, so no rule
    # prints the account part R7 refuses to repeat (#1318).
    stripped = _mask_ibans(line.strip())

    # R2 first: no escape hatch, so it is checked before the allow-marker short-circuit.
    for m in token_re.finditer(line) if token_re else ():
        findings.append(Finding(
            rel, line_no, "internal_token",
            f"internal infrastructure name '{m.group(0)}' must not appear in a public tree",
            stripped,
        ))

    if ALLOW_MARKER in line:
        return findings

    for m in PRIVATE_PATH_RE.finditer(line):
        if (rel, m.group(0)) in PRIVATE_PATH_KEPT:
            continue
        findings.append(Finding(
            rel, line_no, "private_path",
            f"'{m.group(0)}' points into the gitignored private/ tree — a public reader cannot follow it",
            stripped,
        ))

    for m in AUDIT_PATH_RE.finditer(line):
        findings.append(Finding(
            rel, line_no, "private_path",
            f"'{m.group(0)}' points into the gitignored audit reports or records — a public "
            "reader cannot follow it",
            stripped,
        ))

    for m in AUDIT_NUMBER_RE.finditer(line):
        if (rel, m.group(0)) in AUDIT_POINTER_KEPT:
            continue
        findings.append(Finding(
            rel, line_no, "audit_number",
            f"'{m.group(0)}' numbers a finding in a report that is not public — cite the public "
            "issue, or say the reason in words",
            stripped,
        ))

    for iban in _unlisted_ibans(line):
        findings.append(Finding(
            rel, line_no, "iban_not_an_example",
            f"'{iban[:8]}…' is an IBAN whose check holds and that is not a published example — it "
            "could be someone's account; use one of EXAMPLE_IBANS, or check digits 00 on an account "
            "part you invent too (NL00TEST…): the check digits follow from the account part, so "
            "zeroing them does not hide a copied account",
            stripped,
        ))

    if rel.endswith(".md"):
        for pattern in (MEMORY_LINK_RE, MEMORY_PHRASE_RE):
            for m in pattern.finditer(line):
                findings.append(Finding(
                    rel, line_no, "memory_pointer",
                    f"'{m.group(0)}' points at a Claude-memory note that exists only on the owner machine",
                    stripped,
                ))

    if rel.startswith("docs/") and DECIDE_TOKEN in line:
        findings.append(Finding(
            rel, line_no, "unresolved_decision",
            f"'{DECIDE_TOKEN}' marks an unfinished draft — resolve it or move the draft out of the tree",
            stripped,
        ))

    if rel.startswith(".github/"):
        findings.extend(_scan_github_line(rel, line_no, line, stripped))

    return findings


def _scan_github_line(rel: str, line_no: int, line: str, stripped: str) -> list[Finding]:
    findings: list[Finding] = []
    if PLACEHOLDER_SLUG in line:
        findings.append(Finding(
            rel, line_no, "placeholder_repo",
            f"unedited '{PLACEHOLDER_SLUG}' placeholder — replace it with '{OWN_SLUG}'",
            stripped,
        ))
        return findings  # already reported; the slug check below would only repeat it
    # A pinned action or a tool-release download legitimately names another repository; the
    # download excuses its own slug only, not the rest of its line (#2111).
    if _THIRD_PARTY_LINE_RE.search(line):
        return findings
    downloads = {m.start() for m in _THIRD_PARTY_URL_RE.finditer(line)}
    for m in GITHUB_SLUG_RE.finditer(line):
        if m.start() not in downloads and m.group(1).lower() != OWN_SLUG:
            findings.append(Finding(
                rel, line_no, "wrong_repo_slug",
                f"'github.com/{m.group(1)}' is not this project's repository ('{OWN_SLUG}')",
                stripped,
            ))
    return findings


def _check_license(root: Path) -> list[Finding]:
    path = root / LICENSE_NAME
    if not path.is_file():
        return [Finding(
            LICENSE_NAME, 0, "license_missing",
            "no LICENSE file at the repository root — the repo would publish unlicensed",
            "",
        )]
    try:
        content = path.read_text(encoding="utf-8")
    except (UnicodeDecodeError, OSError):
        return [Finding(LICENSE_NAME, 0, "license_unreadable", "LICENSE is not readable UTF-8 text", "")]
    missing = [marker for marker in LICENSE_MARKERS if marker not in content]
    if missing:
        return [Finding(
            LICENSE_NAME, 0, "license_mismatch",
            f"LICENSE does not carry the expected AGPL-3.0 text (missing: {'; '.join(missing)})",
            "",
        )]
    return []


# A tracked file that is a DATABASE, or simply too big to be source.
#
# MEASURED, and it is the one thing this gate walked straight past. `run_scan` skips binaries by
# design — it reads lines looking for private paths and internal names, and a binary has none.
# On 13 August a 42 MB copy of the owner's live database went into a commit as
# `backend/data/balance.db.incomesign.<stamp>.bak`: 12,828 transactions, ten accounts and five
# bank sessions, in a repository that is going public. Every text rule here passed it, because it
# was never read.
#
# TWO TESTS, and neither needs an allowlist:
#
#   MAGIC   The first sixteen bytes of any SQLite file are `SQLite format 3\0`, and of every copy
#           the server keeps since #2081 `Balance copy v1\0` (`backup_cipher.MAGIC`, #2171): a
#           whole ledger, encrypted. Exact, and it does not care what the file is called — `.bak`,
#           `.tmp`, no extension at all.
#   SIZE    Nothing in this repository that belongs in it is large. Measured on the day the rule
#           was written, the biggest legitimate tracked file was the OpenAPI snapshot at 0.8 MB;
#           the database was 41.2 MB. The cap sits at 5 MB, which is six times the largest real
#           file and a eighth of the smallest accident.
SQLITE_MAGIC = b"SQLite format 3\x00"
COPY_MAGIC = b"Balance copy v1\x00"
_DATABASES = {SQLITE_MAGIC: "a SQLite database", COPY_MAGIC: "an encrypted copy of the database"}
MAX_TRACKED_BYTES = 5 * 1024 * 1024


def _check_no_databases(root: Path) -> list[Finding]:
    findings: list[Finding] = []
    for path in _tracked_files(root):
        try:
            size = path.stat().st_size
            kind = _DATABASES.get(path.read_bytes()[: len(SQLITE_MAGIC)])
        except OSError:
            continue
        rel = path.relative_to(root).as_posix()
        if kind is not None:
            findings.append(Finding(
                rel, 0, "tracked_database",
                f"tracked file is {kind} ({size / 1048576:.1f} MB) — it holds rows, "
                "not source, and this repository is going public",
                "",
            ))
        elif size > MAX_TRACKED_BYTES:
            findings.append(Finding(
                rel, 0, "tracked_too_large",
                f"tracked file is {size / 1048576:.1f} MB, over the {MAX_TRACKED_BYTES // 1048576} "
                "MB cap — nothing that belongs in this repository is that big",
                "",
            ))
    return findings


def run_scan(root: Path, token_re: re.Pattern[str] | None = None) -> list[Finding]:
    findings: list[Finding] = []
    for path in _tracked_files(root):
        rel = path.relative_to(root).as_posix()
        if rel == SELF_PATH or _is_probably_binary(path):
            continue
        try:
            raw = path.read_bytes()
        except OSError:
            continue
        # A file that is not UTF-8 (a Latin-1 statement fixture) is read as Latin-1, every byte a
        # character, rather than skipped without a word (#1995).
        try:
            content = raw.decode("utf-8")
        except UnicodeDecodeError:
            content = raw.decode("latin-1")
        for idx, line in enumerate(content.splitlines(), start=1):
            findings.extend(_scan_line(rel, idx, line, token_re))
    findings.extend(_check_license(root))
    findings.extend(_check_no_databases(root))
    return findings


TARBALL_SUFFIXES = (".tar.gz", ".tgz", ".tar")


def _scan_published(
    label: str, name: str, data: bytes, token_re: re.Pattern[str] | None,
) -> tuple[list[Finding], bool]:
    """(findings, whether it was read) for one file a release publishes. The rules see the file's
    own `name`; every finding names `label`, which says where the file sits in the release."""
    if (kind := _DATABASES.get(data[: len(SQLITE_MAGIC)])) is not None:
        return [Finding(label, 0, "release_database",
                        f"a release publishes {kind} — it holds rows, not source", "")], True
    if Path(name).suffix.lower() in BINARY_SUFFIXES or b"\x00" in data[:4096]:
        return [], False
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return [], False
    return [replace(f, path=label) for idx, line in enumerate(text.splitlines(), start=1)
            for f in _scan_line(name, idx, line, token_re)], True


def scan_release_files(
    paths: list[Path], token_re: re.Pattern[str] | None = None,
) -> tuple[list[Finding], int]:
    """(findings, files read) over a release's text, each file it attaches, and each file inside an
    attached tarball (#1990). A path that is no file is a finding."""
    findings: list[Finding] = []
    read = 0
    for path in paths:
        if not path.is_file():
            findings.append(Finding(str(path), 0, "release_file_missing",
                                    "no such file — a name the release lists matched nothing", ""))
            continue
        if not path.name.endswith(TARBALL_SUFFIXES):
            found, was_read = _scan_published(str(path), path.name, path.read_bytes(), token_re)
            findings.extend(found)
            read += was_read
            continue
        with tarfile.open(path) as tar:
            for member in tar:
                handle = tar.extractfile(member) if member.isfile() else None
                if handle is None:
                    continue
                found, was_read = _scan_published(f"{path}!{member.name}", member.name, handle.read(), token_re)
                findings.extend(found)
                read += was_read
    return findings, read


def scan_commit_messages(
    root: Path, commit_range: str, token_re: re.Pattern[str] | None = None,
) -> list[Finding]:
    """Run the R2 wordlist over the author, committer and message of each commit in `commit_range`.

    Skips cleanly (no findings) when git cannot resolve the range — a shallow clone or a
    non-PR trigger must not fail the build.
    """
    if token_re is None:
        return []
    try:
        proc = subprocess.run(  # list-form, no shell
            ["git", "log", "--format=%H%n%an <%ae>%n%cn <%ce>%n%B%x1e", commit_range],  # git from PATH
            cwd=root, capture_output=True, text=True, check=True,
        )
    except (subprocess.CalledProcessError, OSError):
        print(f"[public-tree] commit range '{commit_range}' not resolvable — skipping message scan")
        return []

    findings: list[Finding] = []
    for record in proc.stdout.split("\x1e"):
        lines = record.strip("\n").splitlines()
        if len(lines) < 3:
            continue
        sha, author, committer, message_lines = lines[0], lines[1], lines[2], lines[3:]
        for where, value in (("author", author), ("committer", committer)):
            for m in token_re.finditer(value):
                findings.append(Finding(
                    f"commit {sha[:12]}", 0, "internal_token",
                    f"internal infrastructure name '{m.group(0)}' in the commit's {where}",
                    value,
                ))
        for idx, line in enumerate(message_lines, start=1):
            for m in token_re.finditer(line):
                findings.append(Finding(
                    f"commit {sha[:12]}", idx, "internal_token",
                    f"internal infrastructure name '{m.group(0)}' in a commit message",
                    line.strip(),
                ))
    return findings


def _load_extra_patterns(path_str: str | None) -> tuple[list[re.Pattern[str]], str | None]:
    """Compile the optional extra-pattern file. Returns (patterns, note).

    Tolerates a missing file on purpose: the patterns live outside the tracked tree (they describe
    content that must not be written down publicly), so a plain CI checkout has no such file and
    must not fail for its absence. One case-insensitive regex per line; ``#`` comments and blank
    lines ignored.
    """
    if not path_str:
        return [], None
    path = Path(path_str)
    if not path.is_file():
        return [], f"extra-pattern file not found ({path}) — skipping that rule"
    patterns: list[re.Pattern[str]] = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            patterns.append(re.compile(line, re.IGNORECASE))
    return patterns, f"loaded {len(patterns)} extra pattern(s) from {path}"


def _sweep_rules(
    extra: list[re.Pattern[str]], token_re: re.Pattern[str] | None = None,
) -> list[tuple[str, re.Pattern[str]]]:
    """The rule set for a history sweep. R2 and the IP rule are the SHARED objects, not copies:
    R2 is the pattern `load_internal_tokens` built, the one the tree scan gets too."""
    rules: list[tuple[str, re.Pattern[str]]] = [("private_ip", PRIVATE_IP_RE)]
    if token_re is not None:
        rules.insert(0, ("internal_token", token_re))
    rules += [("extra_pattern", pattern) for pattern in extra]
    return rules


def _message_rules(
    extra: list[re.Pattern[str]], token_re: re.Pattern[str] | None = None,
) -> list[tuple[str, re.Pattern[str]]]:
    """The message sweep gets R1 as well, and the blob sweep does not.

    A commit message that points into ``private/`` is followable by exactly nobody outside this
    machine, and it is a hole this file had: R1 ran over FILES only, so a path cited in a message
    and nowhere else went straight into public history. Found the hard way — a commit body naming
    a private directory passed the message sweep and was caught only because the same sentence had
    also been written into a doc.

    Not added to the BLOB sweep: every old commit that ever touched a private-tree path would
    surface at once, and that is a history-baseline decision rather than a rule change.
    """
    return [("private_path", PRIVATE_PATH_RE), *_sweep_rules(extra, token_re)]


def _git_out(repo: Path, args: list[str]) -> str:
    proc = subprocess.run(  # list-form, no shell
        ["git", "-C", str(repo), *args],  # git from PATH
        capture_output=True, text=True, check=True,
    )
    return proc.stdout


def _sweep_messages(repo: Path, rules: list[tuple[str, re.Pattern[str]]]) -> list[Finding]:
    """Scan every commit message reachable from any ref."""
    findings: list[Finding] = []
    # %x00 separates sha from body, %x1e separates records — both impossible in a sha and vanishingly
    # unlikely in a message, so parsing stays robust for multi-line bodies.
    out = _git_out(repo, ["log", "--all", "--format=%H%x00%B%x1e"])
    for record in out.split("\x1e"):
        record = record.strip("\n")
        if not record:
            continue
        sha, _, body = record.partition("\x00")
        for idx, line in enumerate(body.splitlines(), start=1):
            for rule_id, pattern in rules:
                for m in pattern.finditer(line):
                    findings.append(Finding(
                        f"commit {sha[:12]} (message)", idx, rule_id,
                        f"'{m.group(0)}' survives in a commit message",
                        line.strip(), m.group(0),
                    ))
    return findings


def _sweep_blobs(repo: Path, rules: list[tuple[str, re.Pattern[str]]]) -> list[Finding]:
    """Scan every blob reachable from any ref, each unique blob exactly once.

    Reading unique blobs (rather than re-walking every tree per commit) is what keeps a
    whole-history sweep to seconds: an unchanged file shared by 200 commits is read once.
    """
    paths: dict[str, str] = {}
    for line in _git_out(repo, ["rev-list", "--objects", "--all"]).splitlines():
        sha, _, path = line.partition(" ")
        if path and sha not in paths:
            paths[sha] = path
    if not paths:
        return []

    # Keep only the blobs — rev-list --objects also lists trees (which carry a path too).
    types = subprocess.run(  # list-form, no shell
        ["git", "-C", str(repo), "cat-file", "--batch-check"],  # git from PATH
        input="\n".join(paths) + "\n", capture_output=True, text=True, check=True,
    )
    blobs = [
        parts[0] for parts in (line.split() for line in types.stdout.splitlines())
        if len(parts) >= 2 and parts[1] == "blob"
    ]
    if not blobs:
        return []

    findings: list[Finding] = []
    proc = subprocess.Popen(  # list-form, no shell
        ["git", "-C", str(repo), "cat-file", "--batch"],  # git from PATH
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    )
    try:
        assert proc.stdin is not None and proc.stdout is not None
        for sha in blobs:
            # This checker necessarily contains the wordlist and the baselined literals it hunts
            # for, so every historical version of it would self-report. Skipped by its path, as the
            # tree scan does (#1995). HONEST LIMIT: a leak hidden in the checker itself is missed.
            if paths.get(sha, "") == SELF_PATH:
                continue
            proc.stdin.write(f"{sha}\n".encode())
            proc.stdin.flush()
            header = proc.stdout.readline().decode("utf-8", errors="replace").split()
            if len(header) < 3:
                continue  # missing/!blob — nothing to read for this object
            size = int(header[2])
            content = proc.stdout.read(size) or b""
            proc.stdout.read(1)  # the trailing newline git appends after the payload
            if b"\x00" in content[:4096]:
                continue  # binary
            rel = paths.get(sha, sha)
            text = content.decode("utf-8", errors="replace")
            for idx, line in enumerate(text.splitlines(), start=1):
                for rule_id, pattern in rules:
                    for m in pattern.finditer(line):
                        findings.append(Finding(
                            f"{rel} (blob {sha[:12]})", idx, rule_id,
                            f"'{m.group(0)}' survives in a historical file",
                            line.strip(), m.group(0),
                        ))
    finally:
        if proc.stdin is not None:
            proc.stdin.close()
        proc.wait(timeout=30)
    return findings


def sweep_history(
    repo: Path, extra_patterns: list[re.Pattern[str]], token_re: re.Pattern[str] | None = None,
) -> tuple[list[Finding], int]:
    """Full-history sweep of every commit message and every reachable blob.

    Returns (findings, baselined_count). Allow-markers are ignored; HISTORY_BASELINE is the only
    way a finding is suppressed, and the count is reported so a suppression is never silent.
    """
    rules = _sweep_rules(extra_patterns, token_re)
    msg_rules = _message_rules(extra_patterns, token_re)
    raw = _sweep_messages(repo, msg_rules) + _sweep_blobs(repo, rules)
    # An address every cloud or network shares names no box, in history as in the tree (#1995).
    kept = [
        f for f in raw
        if not _is_baselined(f.path, f.matched)
        and not (f.rule_id == "private_ip" and f.matched.lower() in WELL_KNOWN_ADDRESSES)
    ]
    return kept, len(raw) - len(kept)


def main() -> int:
    parser = argparse.ArgumentParser(description="Fail when a tracked file is not safe to publish.")
    parser.add_argument(
        "--commit-range",
        help="Scan the commit MESSAGES in this range (e.g. main..HEAD) for internal names "
             "instead of scanning the tree.",
    )
    parser.add_argument(
        "--history-sweep",
        metavar="REPO_DIR",
        help="One-time gate for a history rewrite: scan EVERY commit message and EVERY reachable "
             "blob in REPO_DIR (a bare clone is fine). Allow-markers are not honoured.",
    )
    parser.add_argument(
        "--extra-patterns",
        metavar="FILE",
        help="With --history-sweep: extra case-insensitive regexes, one per line, for content that "
             "must not be written down in a public file. A missing file is tolerated.",
    )
    parser.add_argument(
        "--release-files",
        nargs="+",
        metavar="FILE",
        help="Scan what a release publishes instead of the tree: its text and every file it "
             "attaches, a tarball's files included (#1990).",
    )
    args = parser.parse_args()
    root = _repo_root()
    token_re, token_note = load_internal_tokens()
    print(f"[public-tree] {token_note}")
    if token_re is None:
        excuse = wordlist_may_be_absent()
        if excuse is None:
            print(f"::error title=R2 not checked::{token_note}")
            print(f"[public-tree] REFUSED — in GitHub Actions the wordlist comes from the "
                  f"{WORDLIST_ENV} secret, and only a pull request from a fork or a Dependabot run "
                  f"may go without it.")
            return 2
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::warning title=R2 not checked::{token_note} ({excuse})")

    try:
        if args.release_files:
            findings, read = scan_release_files([Path(p) for p in args.release_files], token_re)
            if not findings and not read:
                print("[public-tree] no release file held text to read — nothing was checked")
                return 1
            clean = (f"{read} release file(s) read from {len(args.release_files)} named: no private "
                     "or audit-report paths, audit numbers, internal names, memory pointers, IBANs "
                     "that are not an example or databases")
        elif args.history_sweep:
            repo = Path(args.history_sweep)
            if not repo.exists():
                print(f"[public-tree] no such repository: {repo}", file=sys.stderr)
                return 2
            extra, note = _load_extra_patterns(args.extra_patterns)
            if note:
                print(f"[public-tree] {note}")
            findings, baselined = sweep_history(repo, extra, token_re)
            if baselined:
                print(f"[public-tree] {baselined} known-benign finding(s) matched HISTORY_BASELINE "
                      f"— suppressed, see the list in {SELF_NAME}")
            clean = (f"full history of {repo}: no internal names, private-IP literals or extra-pattern "
                     f"hits in any commit message or reachable blob")
        elif args.commit_range:
            if not args.commit_range.strip():
                print("[public-tree] empty commit range — nothing to scan")
                return 0
            findings = scan_commit_messages(root, args.commit_range, token_re)
            clean = (f"authors, committers and messages in {args.commit_range}: no internal "
                     "infrastructure names")
        else:
            findings = run_scan(root, token_re)
            clean = ("tracked files: no private or audit-report paths, audit numbers, "
                     "internal names, memory pointers, unresolved drafts, placeholder repo "
                     "slugs or IBANs that are not an example; LICENSE present")
    except (subprocess.CalledProcessError, OSError, re.error, tarfile.TarError) as exc:
        print("[public-tree] scan failed to run", file=sys.stderr)
        stderr = getattr(exc, "stderr", None)
        if stderr:
            print(stderr.decode("utf-8", errors="ignore") if isinstance(stderr, bytes) else stderr,
                  file=sys.stderr)
        else:
            print(str(exc), file=sys.stderr)
        return 2

    if not findings:
        print(f"[public-tree] {clean}")
        return 0

    if args.history_sweep:
        print(f"[public-tree] found {len(findings)} issue(s) — this history is NOT safe to push:")
        for f in findings:
            suffix = f" :: {f.line}" if f.line else ""
            print(f"  - {f.path}:{f.line_no} [{f.rule_id}] {f.message}{suffix}")
        print(
            "\nHistory is immutable once pushed. Fix the rewrite (extend replacements.txt or the "
            "purged path list) and re-run filter-repo — do NOT push and patch afterwards."
        )
        return 1

    what = "the release" if args.release_files else "the tree"
    print(f"[public-tree] found {len(findings)} issue(s) — {what} is not safe to publish:")
    for f in findings:
        suffix = f" :: {f.line}" if f.line else ""
        print(f"  - {f.path}:{f.line_no} [{f.rule_id}] {f.message}{suffix}")
    print(
        f"\nFix: rewrite the reference in neutral, public terms (never swap one internal name for "
        f"another), resolve the draft, or point at '{OWN_SLUG}'. A genuinely-intended reference can "
        f"be annotated with '{ALLOW_MARKER}' on the same line — except an internal infrastructure "
        f"name, which has no escape hatch and must be removed."
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
