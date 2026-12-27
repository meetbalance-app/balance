#!/usr/bin/env python3
"""A pull request says which issues it closes, or says that it closes none and why — and it
answers for every open issue it touches, not only for the ones it names on the Closes line.

WHY. Closing an issue depends on somebody remembering to write a keyword in the PR body, and
measured over the last 25 merged PRs it was remembered 7 times — 28%. Two issues were BUILT,
merged and left open by exactly that gap (#488, #432), and neither was noticed for weeks; the
commits cited them as `(#432)`, which is a reference and never a closing keyword, so GitHub had
nothing to act on.

THE SHAPE IS THE DEFERRED-MAP'S: you must say something, and saying nothing is not one of the
options. Either

    Closes: #488, #432

or, when a PR genuinely closes nothing,

    Closes: none — groundwork for #487; the pages themselves are the lawyer's

A bare `Closes: none` is refused. "Nothing to close" is a claim, and a claim without a reason is
the same silence this exists to remove — the reason is what a reader six months later actually
needs.

THE SECOND HALF, 4 SEPTEMBER 2026: THE CHECK READS WHAT THE PR TOUCHES, NOT ONLY WHAT IT CLAIMS.
`Closes: none — <reason>` was always accepted, whatever the PR did. PR #758 named #754 and #756
in its body and commits, wrote "each keep their own record", repaired both — and both stayed open
for five days until a night-loop task set out to fix what was already fixed, and a full audit of
the open list found the pattern again. So: every issue number the PR names — in its body, in its
commit messages, in the lines it adds — that is OPEN and neither on the Closes line nor explained
with its own line

    Refs (open): #754 — the wording is hers, the card's denominator is still #764's decision

refuses the check. The reason is mandatory per issue, exactly like the `none` form: the check
cannot judge whether the reason is true, but it makes the omission impossible. The daily sweep
(`check_merged_unclosed.py`) then comments on any issue a merge named and left open without such
a line.

WHAT IT DOES NOT DO. It does not check that the issues named on the Closes line are real or
related: that is GitHub's job at merge time. It cannot see a repair that names no issue at all —
#730 was repaired by #797, which never mentioned it; the daily sweep's file signal is the only
thread there, and it is a report line, not a verdict.

Reads the body from `--body-file`, or from `$PR_BODY`, so CI can pass it either way. With `--pr N`
it also reads the pull request's commits and diff through `gh` and every named issue's state; the
`--commits-file`, `--diff-file` and `--issue-states-file` flags feed the same reading from files,
which is how the tests drive it without GitHub.

Run:  python3 scripts/check_pr_closes_line.py --body-file body.md
      python3 scripts/check_pr_closes_line.py --pr 758            (CI)
      python3 scripts/check_pr_closes_line.py --body-file body.md --range origin/main..HEAD --live-states
                                                              (the hook, at `gh pr create`)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Iterable

# `Closes:` with a colon, so an ordinary sentence that happens to say "closes #12" in prose is not
# mistaken for the declaration. Case-insensitive, because the line is copied by hand.
#
# `[ \t]` AND NOT `\s`, which was the first version and was wrong in a way worth keeping: `\s`
# matches newlines, so a bare `Closes:` followed by a blank line swallowed both and captured the
# NEXT heading as the value — the check then reported "`Closes: ## Type of change` names no issue"
# about a template whose line was simply empty. Right verdict, wrong reason, and the reason is what
# a contributor reads.
#
# THE COLON IS OPTIONAL, and finding that out cost a real check: GitHub's own keyword syntax is
# `Closes #123` with no colon, and PR #518 — which correctly closed four issues that way — failed
# the first version of this. A rule stricter than the platform's would have made every correct PR
# rewrite its body to satisfy a linter. The line must still START with the keyword, so an ordinary
# sentence that happens to say "this closes #12" is not the declaration.
LINE = re.compile(r"^[ \t]*(?:closes|fixes|resolves):?[ \t]*(?P<value>[^\n]*)$", re.IGNORECASE | re.MULTILINE)

# HTML comments are stripped first: the template shows two EXAMPLE `Closes:` lines inside one, and
# a check satisfied by its own instructions is satisfied by every PR that never edits them.
COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)

ISSUES = re.compile(r"#\d+")

# GITHUB WANTS THE KEYWORD BEFORE EVERY ISSUE, and this cost a real merge on the day the check
# shipped: PR #520 carried `Closes: #495, #465, #474, #493` — the form this file's own template
# suggested — and GitHub closed #495 and left the other three open. A line that satisfies the check
# while the platform ignores three quarters of it is the exact failure the check exists to prevent,
# one level up. So a line naming more than one issue has to repeat the keyword:
#
#     Closes: #495, closes #465, closes #474
#
# PAIRED, NOT COUNTED (#1995). As many keywords as issues was the first version, and
# `Closes: #495, #465 — fixes the totals` passed it with two keywords while GitHub closed one issue:
# the second keyword stands before prose, not before a reference. Every issue on the line has to be
# the reference of its own keyword (`CLOSING_PAIR`, below).
# An em dash, an en dash or a plain hyphen — whichever the writer's keyboard offered. `nothing`
# beside `none`, because two merged bodies wrote "Closes nothing — #789 stays open" and the first
# version read that as a line CLOSING #789: the issue number after the dash counted as a target.
# GitHub acts only on a keyword directly followed by the reference, so neither closed anything —
# the check believed one thing and the platform did another, which is the hole this file exists
# to close. A closing target is therefore a keyword-reference PAIR (`CLOSING_PAIR`), never a bare
# number somewhere on the line.
NONE_WITH_REASON = re.compile(r"^(?:none|nothing)\s*[—–-]\s*(?P<reason>\S.*)$", re.IGNORECASE)
CLOSING_PAIR = re.compile(r"\b(?:closes|fixes|resolves)\b:?[ \t]*#(\d+)", re.IGNORECASE)

# THE ESCAPE, ONE ISSUE PER LINE, REASON MANDATORY. `Refs (open): #754 — <reason>`. One line per
# issue rather than a list, because the reason is the point and a list invites one reason for six
# issues. The colon is optional for the same reason as above; the dash is any of the three.
REFS_OPEN_LINE = re.compile(r"^[ \t]*refs[ \t]*\(open\)[ \t]*:?[ \t]*(?P<value>[^\n]*)$", re.IGNORECASE | re.MULTILINE)
REF_WITH_REASON = re.compile(r"^#(?P<n>\d+)\s*[—–-]\s*(?P<reason>\S.*)$")

# A number after `#` in an added line of code is not always an issue: `#000000` is a colour, `#1`
# a heading level in a docstring. Up to five digits, and the state lookup below decides — a number
# that is no issue (or is a pull request) reads as "not an issue" and is ignored.
REFERENCE = re.compile(r"(?<![&\w])#(\d{1,5})\b")

REPO = "meetbalance-app/balance"
GH_TIMEOUT = 20


def check(body: str) -> tuple[int, str]:
    matches = [(m.group(0), m.group("value")) for m in LINE.finditer(COMMENT.sub("", body))]
    if not matches:
        return 1, (
            "no `Closes:` line. Every pull request answers this, and the answer may be that it\n"
            "closes nothing:\n\n"
            "    Closes: #123\n"
            "    Closes: none — groundwork for #456, which needs the API first\n\n"
            "The line is in `.github/PULL_REQUEST_TEMPLATE.md`; it was deleted or left blank."
        )

    for line, value in matches:
        # THE REASON IS PROSE, SO IT IS READ BEFORE ANYTHING IS COUNTED. A `none — <reason>` whose
        # reason happens to name issues used to be counted as two closing targets with one keyword
        # and refused — so writing WHY a pull request closes nothing became harder the more precise
        # you were about it. The `none` form is answered on its own terms and never reaches the
        # counter below.
        none_match = NONE_WITH_REASON.match(value.strip())
        if none_match:
            if len(none_match.group("reason")) >= 8:
                continue
            return 1, (
                f"`Closes: {value.strip()}` gives no reason. Saying a PR closes nothing is a claim,"
                "\nand a claim with no reason is the silence this check exists to remove. Write it"
                " as:\n\n"
                "    Closes: none — groundwork for the API this needs first"
            )

        issues = ISSUES.findall(value)
        if issues:
            # The line as GitHub reads it: a keyword directly before each reference, or that
            # reference stays open.
            paired = {f"#{n}" for n in CLOSING_PAIR.findall(line)}
            if any(issue not in paired for issue in issues):
                return 1, (
                    f"`{line.strip()}` names {len(issues)} issues but {len(paired)} of them follow a "
                    f"closing keyword.\nGitHub acts on a keyword directly before its reference and "
                    f"leaves the rest open — measured on\nPR #520, which closed one of four. Repeat "
                    f"the keyword:\n\n"
                    f"    Closes: {', closes '.join(issues)}"
                )
            continue
        if not value.strip():
            return 1, (
                "the `Closes:` line is empty. It is the one line every pull request has to fill in:\n\n"
                "    Closes: #123\n"
                "    Closes: none — groundwork for #456, which needs the API first"
            )
        if value.strip().lower() in {"none", "none.", "-", "n/a", "na"}:
            return 1, (
                f"`Closes: {value}` gives no reason. Saying a PR closes nothing is a claim, and a\n"
                "claim with no reason is the silence this check exists to remove. Write it as:\n\n"
                "    Closes: none — groundwork for #456, which needs the API first"
            )
        return 1, (
            f"`Closes: {value}` names no issue and is not `none — <reason>`. Use one of:\n\n"
            "    Closes: #123, #124\n"
            "    Closes: none — <why this PR closes nothing>"
        )

    return 0, f"{len(matches)} `Closes:` line(s), each naming an issue or a reason."


# ── The second half: what the pull request touches ─────────────────────────────────────────────


def closing_targets(body: str) -> set[int]:
    """The issues the Closes/Fixes/Resolves lines actually name — the `none` form names nothing."""
    targets: set[int] = set()
    for m in LINE.finditer(COMMENT.sub("", body)):
        if NONE_WITH_REASON.match(m.group("value").strip()):
            continue
        # As GitHub reads it: the keyword directly before the reference, nothing else on the line.
        targets.update(int(n) for n in CLOSING_PAIR.findall(m.group(0)))
    return targets


def refs_open(body: str) -> tuple[dict[int, str], list[str]]:
    """The `Refs (open): #N — <reason>` lines: a mapping issue → reason, and the malformed lines."""
    explained: dict[int, str] = {}
    malformed: list[str] = []
    for m in REFS_OPEN_LINE.finditer(COMMENT.sub("", body)):
        value = m.group("value").strip()
        hit = REF_WITH_REASON.match(value)
        if hit and len(hit.group("reason")) >= 8:
            explained[int(hit.group("n"))] = hit.group("reason")
        else:
            malformed.append(m.group(0).strip())
    return explained, malformed


def references(*texts: str) -> set[int]:
    """Every issue number named anywhere in the texts — body, commit messages, added lines."""
    found: set[int] = set()
    for text in texts:
        found.update(int(n) for n in REFERENCE.findall(COMMENT.sub("", text or "")))
    return found


def added_lines(diff: str) -> list[str]:
    """The lines a diff adds — the only side of it that can name an issue the PR is about."""
    return [line[1:] for line in diff.splitlines() if line.startswith("+") and not line.startswith("+++")]


def check_touched(
    body: str,
    commit_messages: Iterable[str],
    diff_added: Iterable[str],
    issue_state: Callable[[int], str | None],
) -> tuple[int, str]:
    """Refuse when the PR names an open issue it neither closes nor explains.

    `issue_state(n)` answers "open", "closed" or None (not an issue: a pull request number, a
    colour, a heading level). Only "open" counts: a closed issue may be cited freely.
    """
    closes = closing_targets(body)
    explained, malformed = refs_open(body)
    if malformed:
        lines = "\n".join(f"    {line}" for line in malformed)
        return 1, (
            "a `Refs (open):` line without an issue or without a reason:\n\n"
            f"{lines}\n\n"
            "One issue per line, and the reason is mandatory — it is the whole point of the line:\n\n"
            "    Refs (open): #754 — the wording is hers; the denominator stays #764's decision"
        )

    named = references(body, *commit_messages, *diff_added)
    touched = sorted(named - closes - set(explained))
    states = {n: issue_state(n) for n in touched}
    # A STATE GITHUB COULD NOT GIVE IS NO ANSWER (#1995). It was read as "not an issue", so a run
    # whose gh failed passed every number it could not look up.
    unreadable = [n for n in touched if states[n] == UNREADABLE]
    if unreadable:
        return 1, (
            f"the state of {', '.join(f'#{n}' for n in unreadable)} could not be read, so whether "
            "this pull request leaves an open issue unanswered cannot be told. Run it again; a "
            "number that is no issue reads as one GitHub cannot resolve, not as this."
        )
    unresolved = [n for n in touched if states[n] == "open"]
    if unresolved:
        listed = ", ".join(f"#{n}" for n in unresolved)
        example = unresolved[0]
        return 1, (
            f"this pull request touches {listed} — open, named in its body, its commits or the lines "
            "it adds — and neither closes it nor says why it stays open. Either\n\n"
            f"    Closes: #{example}                     (repeat the keyword per issue)\n\n"
            "or, when the issue stays open on purpose, one line per issue with the reason:\n\n"
            f"    Refs (open): #{example} — <why it stays open>\n\n"
            "Measured on PR #758: it named #754 and #756, repaired both, wrote \"each keep their own "
            "record\", and both stayed open for five days."
        )
    explained_open = sorted(n for n in explained if issue_state(n) == "open")
    return 0, (
        f"names {len(named)} issue(s); closes {len(closes)}, explains {len(explained_open)} that "
        "stay open, cites nothing else that is open."
    )


# ── Reading a live pull request ─────────────────────────────────────────────────────────────────


def _gh(args: list[str]) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            ["gh", *args, "--repo", REPO],
            capture_output=True, text=True, timeout=GH_TIMEOUT, check=False,
        )
        return proc.returncode, proc.stdout, proc.stderr
    except FileNotFoundError:
        return 127, "", "gh not found"
    except subprocess.TimeoutExpired:
        return 124, "", f"gh timed out after {GH_TIMEOUT}s"


UNREADABLE = "unreadable"
# What GitHub answers for a number that is neither an issue nor a pull request.
NO_SUCH_NUMBER = re.compile(r"could not resolve to an? (?:issue|pull request)", re.IGNORECASE)


def live_issue_state(n: int) -> str | None:
    """'open' / 'closed' for an issue, None for a pull request number or a number that is nothing,
    and `UNREADABLE` when gh could not say which (#1995).

    THE URL IS WHAT DISTINGUISHES THEM, and reading only `state` was the defect. Issues and pull
    requests share one numbering space on GitHub, and `gh issue view <PR number>` SUCCEEDS -- it
    returns the pull request with `"state": "OPEN"`. Measured on this repository, 9 September 2026:
    `gh issue view 951 --json state,number` answered `{"number":951,"state":"OPEN"}` for a pull
    request. So every number this file read was an issue as far as it could tell.

    WHAT THAT COST. A pull request that cites its own number -- in its body, a commit message, or a
    line it adds -- was told to close itself, and the only way out was a `Refs (open):` line naming
    something that is not an issue. It happened twice in two days, both times because a commit
    message explained the trap by writing the number down.

    The `url` says which it is: `/pull/951` against `/issues/940`. One extra field on the same call.
    """
    code, out, err = _gh(["issue", "view", str(n), "--json", "state,number,url"])
    if code != 0:
        return None if NO_SUCH_NUMBER.search(err) else UNREADABLE
    try:
        data = json.loads(out)
    except json.JSONDecodeError:
        return UNREADABLE
    if "/pull/" in str(data.get("url", "")):
        return None
    return str(data.get("state", "")).lower() or None


def local_range(spec: str) -> tuple[list[str], list[str]]:
    """The commit messages and the added lines of a git range — the PR's two inputs that exist
    BEFORE the pull request does. `origin/main..HEAD` is what GitHub will call the PR's commits;
    the diff is three-dot, against the merge base, which is what `gh pr diff` shows.

    A pull request body is written at `gh pr create`, and at that moment every input the CI job
    reads is already on the machine — so the gate that runs there reads the same three. Eight of
    the last sixty runs of the CI job were red on 12 and 13 September 2026, five branches, every
    one for a number that sat in a commit message or an added line before the push."""
    base = spec.split("..", 1)[0]
    log = subprocess.run(
        ["git", "log", "--format=%B%x00", spec],
        capture_output=True, text=True, timeout=GH_TIMEOUT, check=False,
    )
    if log.returncode != 0:
        raise RuntimeError(f"git log {spec} failed: {log.stderr.strip()}")
    messages = [m.strip() for m in log.stdout.split("\0") if m.strip()]
    diff = subprocess.run(
        ["git", "diff", f"{base}...HEAD"],
        capture_output=True, text=True, timeout=GH_TIMEOUT, check=False,
    )
    if diff.returncode != 0:
        raise RuntimeError(f"git diff {base}...HEAD failed: {diff.stderr.strip()}")
    return messages, added_lines(diff.stdout)


def _patches_from_files_api(number: int) -> str | None:
    """Every file's patch in one string, paged — or None when that route fails too.

    `gh pr diff` asks for one document and GitHub caps it; `pulls/{n}/files` pages, so a branch of
    any size can be read. A file too large for a patch of its own comes back WITHOUT the field, and
    those are the ones this cannot see — they are also, by construction, generated or binary
    (lockfiles, snapshots, images), which is not where a human writes an issue number. The caller
    only needs the ADDED lines, so a missing patch costs nothing that a `+` line would have carried.
    """
    # `_gh` appends `--repo`, which `gh api` does not take — the repository is in the path here.
    try:
        proc = subprocess.run(
            ["gh", "api", f"repos/{REPO}/pulls/{number}/files",
             "--paginate", "--jq", ".[].patch // empty"],
            capture_output=True, text=True, timeout=GH_TIMEOUT, check=False,
        )
        code, out, err = proc.returncode, proc.stdout, proc.stderr
    except FileNotFoundError:
        code, out, err = 127, "", "gh not found"
    except subprocess.TimeoutExpired:
        code, out, err = 124, "", f"gh timed out after {GH_TIMEOUT}s"
    if code != 0:
        print(f"  (the per-file fallback failed too: {err.strip()})")
        return None
    return out


def full_commit_message(commit: dict) -> str:
    """The whole message of one of the pull request's commits.

    `messageHeadline` IS TRUNCATED. GitHub cuts a long subject at about seventy characters and
    puts an ellipsis where the rest was, and `messageBody` does not carry the cut-off tail — so a
    subject that names an issue there loses its last digits. Measured on 22 September 2026
    (#1297): a subject ending in "(#1291) — the threshold, …" came back cut after the third
    digit of that number, and this check told the pull request to close an issue it never
    touched. (The cut form is deliberately not written here: this file's lines are read too.) The REST commit carries the
    message whole; the headline pair is the fallback when that read fails.
    """
    oid = str(commit.get("oid") or "")
    if oid:
        try:
            proc = subprocess.run(
                ["gh", "api", f"repos/{REPO}/commits/{oid}", "--jq", ".commit.message"],
                capture_output=True, text=True, timeout=GH_TIMEOUT, check=False,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            proc = None
        if proc is not None and proc.returncode == 0 and proc.stdout.strip():
            return proc.stdout
        detail = (proc.stderr.strip() if proc is not None else "gh not found or timed out")[:200]
        print(f"[pr-closes] note: REST read of commit {oid[:10]} failed ({detail}); reading the headline", file=sys.stderr)
    # THE FALLBACK DROPS THE CUT TOKEN. A headline that ends in an ellipsis was truncated mid-word,
    # and the half-word before it is not a name of anything — a cut issue number least of all.
    headline = re.sub(r"\S*\u2026\s*$", "", str(commit.get("messageHeadline", "")))
    return f"{headline}\n{commit.get('messageBody', '')}"


def live_pull_request(number: int) -> tuple[str, list[str], list[str]]:
    """The body, the commit messages and the added lines of a pull request, through gh."""
    code, out, err = _gh(["pr", "view", str(number), "--json", "body,commits"])  # commits carry oid
    if code != 0:
        raise RuntimeError(f"gh pr view {number} failed: {err.strip()}")
    data = json.loads(out)
    messages = [full_commit_message(c) for c in data.get("commits", [])]
    code, diff, err = _gh(["pr", "diff", str(number)])
    if code != 0:
        # A PULL REQUEST CAN OUTGROW ITS OWN DIFF. GitHub refuses one over 20 000 lines with an
        # HTTP 406 — "PullRequest.diff too_large" — and the branch that rebuilt the settings area
        # crossed it on 18 September 2026, which took a REQUIRED check down for a reason that has
        # nothing to do with what the body says. The per-file endpoint has no such cap because it
        # pages, so the third source is read from there instead of being lost.
        patches = _patches_from_files_api(number)
        if patches is None:
            raise RuntimeError(f"gh pr diff {number} failed: {err.strip()}")
        return data.get("body", "") or "", messages, added_lines(patches)
    return data.get("body", "") or "", messages, added_lines(diff)


# A BOT CANNOT ANSWER A QUESTION ADDRESSED TO AN AUTHOR, and a gate that fails for that reason is
# worse than no gate: five Dependabot pull requests sat red on this check on 30 August 2026, none
# of which could ever go green, and a red that nobody can act on is how a team learns to scroll
# past red. The check exists because a HUMAN forgets to write a closing keyword (7 of the last 25
# merged PRs had one); Dependabot's body is generated, always the same shape, and never closes an
# issue — there is no forgetting to catch.
#
# EXEMPTED, NOT SKIPPED. Skipping the job would leave the required status check pending, which the
# main ruleset reads as "not satisfied" and blocks the merge on — so the job still runs, still
# reports under the name the ruleset requires, and passes with its reason printed. `check_ci_health`
# keeps asserting the check is enforced.
#
# Matched against the exact login GitHub sends, and only that: `dependabot[bot]`. A substring test
# would exempt any author who put the word in their name, which is a hole in a gate rather than a
# hole in one gate's scope. Renovate and friends are deliberately NOT here — add them when one is
# actually installed, with the same one-line reason, rather than pre-emptively widening this.
EXEMPT_AUTHORS = frozenset({"dependabot[bot]"})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--body-file", help="file holding the pull request body")
    parser.add_argument(
        "--author",
        default=os.environ.get("PR_AUTHOR", ""),
        help="pull request author login; an exempt bot passes without a body check",
    )
    parser.add_argument("--pr", type=int, help="pull request number: read its commits and diff through gh")
    parser.add_argument("--commits-file", help="file with one commit message per paragraph (blank line between)")
    parser.add_argument("--diff-file", help="unified diff of the pull request")
    parser.add_argument("--issue-states-file", help='JSON {"754": "open", "756": "closed"}')
    parser.add_argument(
        "--range",
        help="git range whose commits and diff to read, e.g. origin/main..HEAD — the pull request's "
        "inputs before the pull request exists",
    )
    parser.add_argument(
        "--live-states",
        action="store_true",
        help="read every named issue's state through gh (what --pr does; here without a PR)",
    )
    args = parser.parse_args()

    if args.author in EXEMPT_AUTHORS:
        print(
            f"[pr-closes] OK — {args.author} is exempt: its body is generated and closes no issue, "
            "so there is no author to have forgotten the line."
        )
        return 0

    commit_messages: list[str] = []
    diff_added: list[str] = []
    issue_state: Callable[[int], str | None] | None = None

    if args.pr:
        body, commit_messages, diff_added = live_pull_request(args.pr)
        issue_state = live_issue_state
    elif args.body_file:
        with open(args.body_file, encoding="utf-8") as handle:
            body = handle.read()
    else:
        body = os.environ.get("PR_BODY", "")

    if args.commits_file:
        with open(args.commits_file, encoding="utf-8") as handle:
            commit_messages = [p for p in handle.read().split("\n\n") if p.strip()]
    if args.diff_file:
        with open(args.diff_file, encoding="utf-8") as handle:
            diff_added = added_lines(handle.read())
    if args.issue_states_file:
        with open(args.issue_states_file, encoding="utf-8") as handle:
            states = {int(k): str(v).lower() for k, v in json.load(handle).items()}
        issue_state = states.get
    if args.range:
        commit_messages, diff_added = local_range(args.range)
    if args.live_states:
        issue_state = live_issue_state

    if not body.strip():
        print(
            "[pr-closes] no pull request body to read — pass --body-file or set PR_BODY.\n"
            "            An empty body is not a pass: it cannot carry the line.",
            file=sys.stderr,
        )
        return 1

    code, message = check(body)
    if code:
        print(f"[pr-closes] {message}", file=sys.stderr)
        return code
    print(f"[pr-closes] OK — {message}")

    # THE SECOND HALF RUNS ONLY WHEN THE PR CAN BE READ. A body alone cannot say what the commits
    # name, and a check that judged on half the evidence would refuse or pass for the wrong reason.
    if issue_state is None:
        print("[pr-closes] touched issues NOT measured: no --pr, no --issue-states-file, no --live-states.")
        return 0
    code, message = check_touched(body, commit_messages, diff_added, issue_state)
    if code:
        print(f"[pr-closes] {message}", file=sys.stderr)
        return code
    print(f"[pr-closes] OK — {message}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
