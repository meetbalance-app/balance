#!/usr/bin/env python3
"""Merged but not closed — the daily net under the pull-request check.

WHY. `check_pr_closes_line.py` refuses a pull request that names an open issue and neither closes
it nor explains why it stays open. That catches the omission at the door. What it cannot catch is
what still happens after the door: an author writes a reason that turns out to be wrong, a repair
lands without a pull request naming the issue, or the closing keyword closes one issue and the
platform ignores the rest. Two cases from one week, 4 September 2026: #754 was repaired by #758
(which named it and wrote "keeps its own record") and #730 by #797 (which never named it at all).
Both stayed open until a hand audit of the whole list found them.

WHAT IT DOES, once a day, in `ci-health.yml`:

  * every pull request merged since `--since-days` ago is read: its body, its commit messages, the
    lines it added and the files it changed — every file, paged (#1594);
  * every OPEN issue the merge NAMES (body, commits, added lines) that is not on the Closes line and
    carries no `Refs (open): #N — <reason>` line gets ONE comment on the issue — the comment is the
    notification, and a marker in it keeps a second run from repeating it;
  * every open issue whose text names a FILE the merge changed is listed in the report as "worth a
    look", and nothing is posted: a file is a weaker thread than a number (#730's was the only one
    there was), and a comment on every issue that names a busy file would be noise.

IT IS NEVER RED. An issue that is not closed is administration, not a defect, and a red sweep for
administration makes red meaningless within a month (the owner's rule, 4 September). The step
reports the count; the comment on the issue is the alarm. A crash IS red (#1365), because a crash
sweeps nothing.

Read-only against GitHub except for the one comment per finding; needs `issues: write` for that.
`--dry-run` prints the comments instead of posting them; `--fixture <json>` replaces GitHub
entirely (that is how the tests drive it):

    {"since": "2026-09-03",
     "prs": [{"number": 758, "sha": "ea629cf5", "body": "…", "commits": ["…"],
              "added_lines": ["…"], "files": ["frontend/src/…"]}],
     "issues": [{"number": 754, "state": "open", "body": "…", "comments": ["…"]}]}

Run:  python3 scripts/check_merged_unclosed.py --since-days 1
      python3 scripts/check_merged_unclosed.py --fixture cases.json --dry-run
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
REPO = "meetbalance-app/balance"
GH_TIMEOUT = 30
GH_TRIES = 3
GH_RETRY_S = 5
MARKER = "<!-- merged-unclosed {sha} -->"

# A file named in an issue: a backticked path or bare filename with a source extension. Matched
# against the changed files by full path or by basename, so `report-subscriptions-panel.tsx` in an
# issue meets `frontend/src/components/reports/builder/report-subscriptions-panel.tsx` in a diff.
NAMED_FILE = re.compile(r"`([A-Za-z0-9_./-]+\.(?:tsx?|py|mjs|css|json|md|sh|yml|yaml))(?::\d+[^`]*)?`")


def _load_check():
    """The reference readers live in the pull-request check; one definition, two readers."""
    spec = importlib.util.spec_from_file_location("check_pr_closes_line", SCRIPTS / "check_pr_closes_line.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("check_pr_closes_line", module)
    spec.loader.exec_module(module)
    return module


CHECK = _load_check()


@dataclass
class MergedPR:
    number: int
    sha: str
    body: str
    commits: list[str] = field(default_factory=list)
    added_lines: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)


@dataclass
class Issue:
    number: int
    state: str
    body: str = ""
    comments: list[str] = field(default_factory=list)


@dataclass
class Finding:
    issue: int
    pr: int
    sha: str
    kind: str  # "named" — comment; "file" — report only
    already: bool = False
    files: list[str] = field(default_factory=list)


def comment_text(pr: int, sha: str) -> str:
    return (
        f"Merged in `{sha}` (#{pr}) and this issue is still open. That pull request names this "
        "issue in its body, its commits or the lines it added, and neither closes it nor carries a "
        "`Refs (open): #N — <reason>` line for it. Close it if the merge repaired it, or write the "
        "reason on the pull request so the next sweep can read it.\n\n" + MARKER.format(sha=sha)
    )


def findings(prs: list[MergedPR], issues: list[Issue]) -> list[Finding]:
    """What the merges of the window touched and left open, by number and by file."""
    open_issues = {i.number: i for i in issues if i.state.lower() == "open"}
    out: list[Finding] = []
    for pr in prs:
        closes = CHECK.closing_targets(pr.body)
        explained, _malformed = CHECK.refs_open(pr.body)
        named = CHECK.references(pr.body, *pr.commits, *pr.added_lines) - closes - set(explained)
        for n in sorted(named):
            issue = open_issues.get(n)
            if issue is None:
                continue
            marker = MARKER.format(sha=pr.sha)
            out.append(Finding(n, pr.number, pr.sha, "named", already=any(marker in c for c in issue.comments)))
        changed = set(pr.files)
        basenames = {Path(f).name: f for f in changed}
        for issue in open_issues.values():
            if any(f.issue == issue.number and f.pr == pr.number for f in out):
                continue
            hits = sorted(
                {
                    basenames.get(Path(name).name, name)
                    for name in NAMED_FILE.findall(issue.body or "")
                    if name in changed or Path(name).name in basenames
                }
            )
            if hits:
                out.append(Finding(issue.number, pr.number, pr.sha, "file", files=hits))
    return out


def report(findings_: list[Finding], since: str, post) -> str:
    """Post the comments (through `post(issue, text)`) and return the one-paragraph report."""
    named = [f for f in findings_ if f.kind == "named"]
    files = [f for f in findings_ if f.kind == "file"]
    new = [f for f in named if not f.already]
    for f in new:
        post(f.issue, comment_text(f.pr, f.sha))
    prs = sorted({f.pr for f in findings_})
    lines = [
        f"[merged-unclosed] since {since}: {len(named)} open issue(s) named by a merge without a "
        f"Refs (open) line — {len(new)} commented now, {len(named) - len(new)} commented on an earlier run"
    ]
    for f in named:
        lines.append(f"    #{f.issue} named by #{f.pr} (`{f.sha}`){' — already commented' if f.already else ''}")
    lines.append(
        f"[merged-unclosed] {len(files)} open issue(s) name a file a merge changed — worth a look, "
        "nothing posted"
    )
    for f in files:
        lines.append(f"    #{f.issue} names {', '.join(f.files)} — changed by #{f.pr} (`{f.sha}`)")
    if not findings_:
        lines.append(f"[merged-unclosed] nothing to report{' for ' + ', '.join('#' + str(p) for p in prs) if prs else ''}.")
    return "\n".join(lines)


# ── GitHub ─────────────────────────────────────────────────────────────────────────────────────


def _run_gh(cmd: list[str], timeout: int) -> subprocess.CompletedProcess[str]:
    """`gh`, asked again on a server error. GitHub answers a heavy day's diff with an HTTP 500
    ("temporarily unavailable due to heavy server load"), and one such answer turned the nightly
    CI health run red. Three tries, a few seconds apart; any other failure is returned at once."""
    for attempt in range(GH_TRIES):
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        if proc.returncode == 0 or not re.search(r"\bHTTP 5\d\d\b", proc.stderr) or attempt == GH_TRIES - 1:
            return proc
        time.sleep(GH_RETRY_S * (attempt + 1))
    raise AssertionError("unreachable")


def _gh(args: list[str]) -> str:
    proc = _run_gh(["gh", *args, "--repo", REPO], GH_TIMEOUT)
    if proc.returncode != 0:
        raise RuntimeError(f"gh {' '.join(args[:3])} failed: {proc.stderr.strip()}")
    return proc.stdout


def live_prs(since: str) -> list[MergedPR]:
    # NOT `commits,files` IN THE LIST QUERY (#1365). Fifty PRs with their commits and files asked
    # GraphQL for 510,050 possible nodes against a limit of 500,000; every run since 4 September
    # crashed on it, and `continue-on-error` kept the sweep green. The list asks for the small
    # fields; each PR's commits and files come from its own query, far under the limit.
    data = json.loads(
        _gh(["pr", "list", "--state", "merged", "--search", f"merged:>={since}", "--limit", "50",
             "--json", "number,body,mergeCommit"])
    )
    out: list[MergedPR] = []
    for pr in data:
        number = int(pr["number"])
        pr.update(json.loads(_gh(["pr", "view", str(number), "--json", "commits"])))
        files, patches = pr_files(number)
        out.append(
            MergedPR(
                number=number,
                sha=str((pr.get("mergeCommit") or {}).get("oid", ""))[:8],
                body=pr.get("body") or "",
                commits=[f"{c.get('messageHeadline', '')}\n{c.get('messageBody', '')}" for c in pr.get("commits", [])],
                added_lines=CHECK.added_lines(patches),
                files=files,
            )
        )
    return out


def pr_files(number: int) -> tuple[list[str], str]:
    """Every file a pull request changed, and every file's patch in one string — paged (#1594).

    `gh pr view --json files` stops at the first 100 files and `gh pr diff` is refused above 300:
    #1522 changed 318, the sweep crashed on its diff and read nothing that day. `pulls/{n}/files`
    pages through all of them. A file too large for a patch comes back without one; its name still
    counts, and its added lines are generated, not where a human writes an issue number.
    """
    # `_gh` appends `--repo`, which `gh api` does not take — the repository is in the path here.
    proc = _run_gh(
        ["gh", "api", f"repos/{REPO}/pulls/{number}/files?per_page=100", "--paginate",
         "--jq", '.[] | [.filename, (.patch // "")] | @json'],
        GH_TIMEOUT * 4,  # paged: several requests
    )
    if proc.returncode != 0:
        raise RuntimeError(f"gh api pulls/{number}/files failed: {proc.stderr.strip()}")
    rows = [json.loads(line) for line in proc.stdout.splitlines() if line.strip()]
    return [name for name, _ in rows], "\n".join(patch for _, patch in rows)


def live_issues() -> list[Issue]:
    data = json.loads(_gh(["issue", "list", "--state", "open", "--limit", "200", "--json", "number,body"]))
    out: list[Issue] = []
    for issue in data:
        number = int(issue["number"])
        comments = json.loads(_gh(["issue", "view", str(number), "--json", "comments"])).get("comments", [])
        out.append(Issue(number, "open", issue.get("body") or "", [c.get("body", "") for c in comments]))
    return out


def live_post(issue: int, text: str) -> None:
    _gh(["issue", "comment", str(issue), "--body", text])


def from_fixture(path: str) -> tuple[str, list[MergedPR], list[Issue]]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    prs = [MergedPR(**pr) for pr in data.get("prs", [])]
    issues = [Issue(**issue) for issue in data.get("issues", [])]
    return data.get("since", "fixture"), prs, issues


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since-days", type=int, default=1)
    parser.add_argument("--fixture", help="JSON with prs and issues instead of GitHub")
    parser.add_argument("--dry-run", action="store_true", help="print the comments instead of posting")
    args = parser.parse_args()

    if args.fixture:
        since, prs, issues = from_fixture(args.fixture)
    else:
        since = (datetime.now(UTC) - timedelta(days=args.since_days)).date().isoformat()
        prs, issues = live_prs(since), live_issues()

    posted: list[str] = []

    def post(issue: int, text: str) -> None:
        if args.dry_run or args.fixture:
            posted.append(f"--- would comment on #{issue} ---\n{text}")
        else:
            live_post(issue, text)

    print(report(findings(prs, issues), since, post))
    for text in posted:
        print(text)
    # Never red: the comment is the alarm, the count is the report.
    return 0


if __name__ == "__main__":
    sys.exit(main())
