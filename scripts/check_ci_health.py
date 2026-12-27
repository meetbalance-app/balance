#!/usr/bin/env python3
"""Read-only CI-health check for release_preflight.sh.

Catches the "a CI gate is silently red or a workflow stopped running" class of bug that the local
gate never saw because it only ran in CI — this session alone surfaced five: osv-scanner (127-masked),
markdownlint (red on main), CodeQL (private-repo/GHAS), and the served-installer symlink
(false-green locally, red in CI). For each workflow it reads the latest run(s) on the default branch
via read-only ``gh`` and FAILs loudly if a non-allowlisted gate is red; a stale cron only WARNs
locally (never block the fixing push), while the server-side companion — the daily ``ci-health.yml``
cron running this script with ``CI_HEALTH_SERVER=1`` — hard-fails on it.

Degrades gracefully so it never blocks a local push for the wrong reason: no ``gh`` / offline / not
authenticated / inside GitHub Actions / ``CI_HEALTH_SKIP=1`` → warn (or skip) and pass. A **transient**
GitHub failure counts as one of those wrong reasons: a 5xx, timeout or rate-limit while resolving the
repo warns and passes (``_is_transient``), because an API outage is exactly what the local gate exists
to survive. But when gh genuinely works it is STRICT — an auth-scope or repo-pin error (any other 4xx)
ABORTS loudly rather than silently no-opping (a silently-skipped guard is the very bug this exists to
catch), and in server mode even a transient failure stays a failed sweep.

Read-only: ``gh {auth status, repo view, workflow list, run list, run view, pr list, api}`` +
``git {merge-base, ls-remote}``. Needs read on actions, pull-requests, contents, repo rulesets and
code-scanning alerts (a classic ``repo``-read token or the matching fine-grained scopes) — the
ruleset, merged-PR-strand and alert checks exceed a bare ``actions:read``. v1 pre-push posture;
keep the expected-red allowlist honest.
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import re
import subprocess
import sys
from datetime import UTC, datetime

REPO = "meetbalance-app/balance"  # pinned explicitly so the API target never depends on local remote config
GH_TIMEOUT = 15  # seconds per gh call — never hang the push path (NTH3)
# Server mode (ci-health.yml daily cron): opt back in inside GitHub Actions and HARD-FAIL on a
# stale cron instead of warning — the workflow going red IS the backstop alert.
_SERVER = os.environ.get("CI_HEALTH_SERVER") == "1"

SUCCESS = "success"
HARD_FAIL_CONCLUSIONS = {"failure", "timed_out", "startup_failure"}
RUN_FIELDS = "databaseId,conclusion,status,startedAt,createdAt,updatedAt,headSha,event,url"
# The triggers whose runs are judged as main's (or, for release.yml, a tag's). A dispatch counts:
# it re-runs the cron's job on main, and a green one supersedes a red night below.
MAIN_EVENTS = {"push", "schedule", "workflow_dispatch"}

# Per-workflow policy. stale_days: weekly-cron liveness WARN threshold (None = no cron). no_branch:
# don't filter by branch (release runs carry tag refs). ancestor_warn: a red run whose head is an
# ancestor of HEAD → WARN not FAIL, so we never block the push that fixes CI. expected_red:
# tolerated ONLY when the failure log matches `signature` (a real break still FAILs) and before expiry.
#
# advisory: never FAIL a LOCAL push on this workflow — always WARN, whatever the red run's commit.
# For the two GitHub-side scanners (CodeQL, the CVE audits) a red run usually reports something
# found in the WORLD, not something broken in the change being pushed: a newly-disclosed advisory
# on Monday's cron would otherwise hard-block every unrelated push for the rest of the week, and a
# GitHub-side outage or plan/GHAS change would do the same. They stay required in the branch
# ruleset and the daily ci-health.yml cron still hard-fails — advisory downgrades
# the pre-push gate only, never the merge gate or the alert. What "required" holds differs between
# the two (#1617): a CVE-audit job fails on what it finds, so no finding merges past it; a CodeQL
# job succeeds whatever it finds, so its required check proves only that the analysis RAN. What
# CodeQL found is read from the open alerts by `_check_code_scanning`.
POLICY: dict[str, dict] = {
    # The weekly full run (every job plus the backend coverage, the backstop for `fast check`; owner,
    # 6 November 2026) is a cron and a dispatch, no push since then: a week that stopped firing is
    # news. stale_days 9: a weekly cron with no run in nine days stopped.
    "ci.yml": {"stale_days": 9, "no_branch": False, "ancestor_warn": True, "expected_red": None},
    # THE ONE REQUIRED CHECK (owner, 6 November 2026): on every pull request and merge group, never
    # on a push, so it has no main history to be stale against. It runs the pull request body's
    # checks too, and hears `edited` for them (#544; pr-body.yml, which repeated them, is gone).
    "fast.yml": {"stale_days": None, "no_branch": True, "ancestor_warn": False, "expected_red": None},
    # The push to main (owner, 6 November 2026): the secret scans of the pushed commits, the run a
    # deploy that follows the app's main waits for. `main_event`: main's verdict is its newest PUSH
    # run. No cadence to be stale against; grace_days until its first run lands on main.
    "main.yml": {"stale_days": None, "no_branch": False, "ancestor_warn": True, "expected_red": None,
                 "main_event": "push", "grace_days": 14},
    # Heavy install-in-a-container test; on every PR since 15 September 2026 (it was
    # path-filtered, and a fresh install was broken for a day with no run — #1171), and on main
    # every night (no push trigger since #1854). ancestor_warn so a flaky red run can't block the
    # fix. grace_days: until its first run lands on main, grace the never-ran FAIL by the workflow
    # file's git age — otherwise a brand-new workflow blocks every local push. stale_days 9, like
    # fuzz.yml: weekly since 6 November 2026, a cron with no run in nine days stopped.
    "install-test.yml": {
        "stale_days": 9, "no_branch": False, "ancestor_warn": True, "expected_red": None,
        "grace_days": 14,
    },
    # Cold `next build` under a hard 2 GB cgroup, three times, in the merge queue on a change to
    # the build's configuration and on main every night (no push trigger since #1854). ancestor_warn
    # so a red run cannot block pushing its own fix; grace_days covers the window before its first
    # run lands on main; stale_days 9 as for install-test.yml (weekly since 6 November 2026).
    "build-ceiling.yml": {
        "stale_days": 9, "no_branch": False, "ancestor_warn": True, "expected_red": None,
        "grace_days": 14,
    },
    # The weekly money-scoped mutation run (#1369) and two nightly jobs beside it. A survivor is a
    # question to triage, not a red run. Red is a crashed run, one that killed every mutant it
    # checked or none (a broken harness, not a result), or one that leaves more alive than
    # scripts/mutmut_survivor_ceiling.json allows. stale_days 9: no scheduled run of either cron in
    # nine days (both weekly since 6 November 2026). `jobs` (#1946): each named job is judged on the
    # newest scheduled run it ran in, stale past its days: eight for each (a week and GitHub's delay,
    # which has been hours: the first weekly run started at 10:57 for a 04:17 cron).
    "mutmut.yml": {
        "stale_days": 9, "no_branch": False, "ancestor_warn": True, "expected_red": None,
        "grace_days": 14,
        "jobs": {"Mutation run on the money modules": 8, "The backend suite with the clock a year ahead": 8},
    },
    # The same run on budget_envelopes alone, monthly, because it does not fit in that one (#1789,
    # #2377). Read the same way, against scripts/mutmut_survivor_ceiling_envelopes.json.
    # stale_days 35: a monthly cron with no run in thirty-five days stopped.
    "mutmut-envelopes.yml": {
        "stale_days": 35, "no_branch": False, "ancestor_warn": True, "expected_red": None,
        "grace_days": 14,
    },
    # The same run on net_worth_history and budget_rollover, weekly (#1989), against
    # scripts/mutmut_survivor_ceiling_history_rollover.json. stale_days 9, as api-fuzz.yml's: a
    # weekly cron with no run in nine days stopped.
    "mutmut-history-rollover.yml": {
        "stale_days": 9, "no_branch": False, "ancestor_warn": True, "expected_red": None,
        "grace_days": 14,
    },
    # Uptime monitoring, NOT a gate: a red run means the public SITE is down, which must never block
    # pushing the fix — ancestor_warn downgrades it to a WARN here, and the workflow's own red run
    # is the real alert. stale_days 1: a 2-hourly cron with no run in a day is broken.
    # grace_days covers the window before its first scheduled run lands on the default branch.
    "public-smoke.yml": {
        "stale_days": 1, "no_branch": False, "ancestor_warn": True, "expected_red": None,
        "grace_days": 14,
    },
    # Code Security (formerly GHAS) was enabled on 2026-07-19, so CodeQL now runs for real. It was
    # previously allowlisted as expected-red because the analysis could not upload results on a
    # private repo without it. This entry judges its RUNS, which are green whatever CodeQL finds;
    # the findings are `_check_code_scanning`'s (#1617).
    "codeql.yml": {
        "stale_days": 15, "no_branch": False, "ancestor_warn": False, "expected_red": None,
        "advisory": True,
    },
    "dependency-audit.yml": {
        "stale_days": 15, "no_branch": False, "ancestor_warn": False, "expected_red": None,
        "advisory": True,
    },
    # Coverage-guided fuzzing of the import readers, nightly (#1754). A red run is a find: an input
    # that broke a reader's contract, kept as an artifact. ancestor_warn so a find never blocks the
    # push that repairs it; stale_days 9: weekly since 6 November 2026, no run in nine days stopped.
    "fuzz.yml": {
        "stale_days": 9, "no_branch": False, "ancestor_warn": True, "expected_red": None,
        "grace_days": 14,
    },
    # Schemathesis over the whole API (#1752): a gate on pull requests that touch the backend, and
    # every check once a week on main, red only on a new 5xx. ancestor_warn so a find never blocks
    # the push that repairs it; stale_days 9: a weekly cron with no run in nine days stopped.
    "api-fuzz.yml": {
        "stale_days": 9, "no_branch": False, "ancestor_warn": True, "expected_red": None,
        "grace_days": 14,
    },
    # OWASP ZAP's passive baseline scan of the dashboard (#1753): in the merge queue on a change to
    # the headers' sources, and every night on main, red on a FAIL line of .zap/rules.tsv only.
    # ancestor_warn so a find never blocks the push that repairs it; stale_days 9: weekly since 6
    # November 2026, a cron with no run in nine days stopped.
    "zap-baseline.yml": {
        "stale_days": 9, "no_branch": False, "ancestor_warn": True, "expected_red": None,
        "grace_days": 14,
    },
    # ancestor_warn: the weekly external link-rot sweep runs on whatever main HEAD was at cron time;
    # once main advances, a red sweep sits on an ancestor commit and the fix is already in HEAD's
    # history. Downgrade that to a WARN (like the other cron workflows) so a stale external-link
    # failure never hard-blocks an unrelated push — a real break on HEAD's own commit still FAILs,
    # and the next weekly cron (or a manual workflow_dispatch) re-checks the live links.
    "docs.yml": {"stale_days": 15, "no_branch": False, "ancestor_warn": True, "expected_red": None},
    # Publishes docs/help to the repository's wiki on every push to main (its publish step is the
    # filter: it commits only when the generated wiki differs) plus dispatch; no cadence to be
    # stale against. ancestor_warn: a
    # red run means the wiki did not take the push — the wiki repository not existing yet, or a
    # token without reach — and that must never block the push that fixes it. grace_days covers the
    # window until its first run lands on main.
    "help-wiki.yml": {
        "stale_days": None, "no_branch": False, "ancestor_warn": True, "expected_red": None,
        "grace_days": 14,
    },
    # ancestor_warn: a red tag run can only be repaired by a push, and without it this entry refused
    # that push — the deadlock the first run (v0.3.0-rc.1, 30 September 2026) walked into. The
    # server-side check still fails on it until a later tag's run is green.
    "release.yml": {"stale_days": None, "no_branch": True, "ancestor_warn": True, "expected_red": None},
    # The server-side self-check (this script under CI_HEALTH_SERVER=1). ancestor_warn: a red
    # health run means some OTHER gate is broken — the local check sees that directly, so never
    # block the fixing push on it; the workflow's own red run is the real alert.
    # `self_report`: this file is the one workflow whose conclusion this script produces. A red run
    # of it that failed on its report alone is a restatement, never news: this run judges every
    # finding of that report again — see the note above `report_subjects` (#681). Everything else
    # about it is judged normally, staleness included.
    "ci-health.yml": {
        "stale_days": 3, "no_branch": False, "ancestor_warn": True, "expected_red": None,
        "grace_days": 14, "self_report": True,
    },
    # `expected_skipped` (a workflow whose run concludes `skipped` by design) is honoured by
    # `_classify`; no workflow declares it since the Dependabot auto-merge went (15 October 2026).
}

# Branch-protection ruleset assertion. The `default` ruleset on the default branch must be ACTIVE and
# actually enforce these required status checks. Guards the "present but inert" failure mode the ruleset
# itself exhibited: it enforced nothing for days while the org was on the Free plan (rulesets are a
# paid/public feature), and no per-workflow check above could see a gate that silently gated nothing.
# Keep in sync with the ruleset's required_status_checks. This set is the one list of them: text
# elsewhere names it rather than carrying a count, because every count written down went stale.
EXPECTED_REQUIRED_CHECKS: frozenset[str] = frozenset({
    # ONE REQUIRED CHECK PER CHANGE (owner, 6 November 2026, "BALANCE TURBO MODE"): fast.yml's job,
    # on every pull request and merge group, and the secret scan beside it in the same file, on
    # GitHub's runner. The suites, scans and audits that were required here run weekly and on
    # dispatch; their files say when.
    "fast check",
    "secret scan",
})

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORKFLOW_DIR = os.path.join(REPO_ROOT, ".github", "workflows")

BRANCH = "main"  # resolved from gh in main()
fails: list[str] = []
warns: list[str] = []
notes: list[str] = []


def _gh(args: list[str], timeout: int = GH_TIMEOUT) -> tuple[int, str, str]:
    try:
        p = subprocess.run(
            ["gh", *args],
            capture_output=True, text=True, timeout=timeout, cwd=REPO_ROOT, check=False,
        )
        return p.returncode, p.stdout, p.stderr
    except FileNotFoundError:
        return 127, "", "gh not found"
    except subprocess.TimeoutExpired:
        return 124, "", f"gh timed out after {timeout}s"


# Failures that mean GitHub is down, slow or throttling — not that this repo is misconfigured.
# The distinction decides whether a `gh` failure may degrade to a warn: a 503 clears on its own and
# must never block a push (the whole point of the local gate), while a token-scope or repo-pin
# answer never clears and must keep aborting loudly.
_TRANSIENT_RE = re.compile(
    r"HTTP 5\d\d|timed out|timeout|temporarily unavailable|connection|"
    r"network is unreachable|unexpected EOF|reset by peer",
    re.IGNORECASE,
)


def _is_transient(code: int, message: str) -> bool:
    """True when a gh failure is GitHub being unavailable rather than a configuration mistake."""
    msg = message or ""
    if code == 124:  # _gh's own subprocess timeout
        return True
    # 429 is a 4xx but IS transient, so it is decided before the 4xx rule below.
    if "HTTP 429" in msg or re.search(r"rate limit", msg, re.IGNORECASE):
        return True
    # Any other 4xx is a definite server ANSWER about auth or the repo — a real break.
    if re.search(r"HTTP 4\d\d", msg):
        return False
    return bool(_TRANSIENT_RE.search(msg))


def _gh_json(args: list[str]):
    """Return (data, err). err is set on ANY failure so callers never mistake a broken call for empty."""
    code, out, err = _gh([*args, "--repo", REPO])
    # `gh run list` for a missing/renamed workflow exits 0 with a 404 on stderr — branch on stderr, not
    # the exit code.
    if "not found" in (err or "").lower() or "404" in (err or ""):
        return None, f"not found: {err.strip()}"
    if code != 0:
        return None, (err or out or f"exit {code}").strip()
    try:
        return json.loads(out or "null"), None
    except json.JSONDecodeError as exc:
        return None, f"bad JSON: {exc}"


def _is_ancestor(sha: str) -> bool:
    if not sha:
        return False
    return subprocess.run(
        ["git", "merge-base", "--is-ancestor", sha, "HEAD"],
        cwd=REPO_ROOT, capture_output=True, check=False,
    ).returncode == 0


def _remote_urls() -> set[str]:
    p = subprocess.run(
        ["git", "remote", "-v"],
        cwd=REPO_ROOT, capture_output=True, text=True, check=False,
    )
    urls = set()
    for line in p.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            urls.add(parts[1])
    return urls


def _origin_fetch_url() -> str | None:
    """The FETCH url of the ``origin`` remote, or None if there is no ``origin`` remote."""
    p = subprocess.run(
        ["git", "remote", "get-url", "origin"],
        cwd=REPO_ROOT, capture_output=True, text=True, check=False,
    )
    if p.returncode != 0:
        return None
    return p.stdout.strip() or None


def _host(url: str) -> str:
    """Short host label for messages — no scheme, credentials or path."""
    s = url.split("://", 1)[-1].split("@", 1)[-1]
    for sep in ("/", ":"):
        s = s.split(sep, 1)[0]
    return s or url


def _is_github(url: str) -> bool:
    """True only if ``url``'s HOST is github.com (or a github.com subdomain).

    Host equality, not a substring test: ``github.com.attacker.tld`` and ``evil-github.com``
    both contain the literal ``github.com`` yet are not GitHub, so a substring check would
    trust the wrong remote and let ``origin/main`` lag the real source of truth.
    """
    host = _host(url).lower()
    return host == "github.com" or host.endswith(".github.com")


def _ls_remote_sha(url: str, ref: str) -> str | None:
    """The remote's SHA for refs/heads/<ref>, or None. GIT_TERMINAL_PROMPT=0 so a remote that needs
    credentials fails fast instead of hanging the push on an interactive prompt."""
    try:
        p = subprocess.run(
            ["git", "ls-remote", url, f"refs/heads/{ref}"],
            cwd=REPO_ROOT, capture_output=True, text=True, timeout=GH_TIMEOUT,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, check=False,
    )
    except subprocess.TimeoutExpired:
        return None
    if p.returncode != 0 or not p.stdout.strip():
        return None
    return p.stdout.split()[0]


def _is_ancestor_of(a: str, b: str) -> bool | None:
    """True/False if determinable locally; None if either commit isn't present in the local repo."""
    for sha in (a, b):
        if subprocess.run(
            ["git", "cat-file", "-e", f"{sha}^{{commit}}"],
            cwd=REPO_ROOT, capture_output=True, check=False,
    ).returncode != 0:
            return None
    return subprocess.run(
        ["git", "merge-base", "--is-ancestor", a, b],
        cwd=REPO_ROOT, capture_output=True, check=False,
    ).returncode == 0


def _age_days(run: dict) -> float | None:
    ts = run.get("startedAt") or run.get("createdAt")  # startedAt survives a re-run (NTH2)
    if not ts or ts.startswith("0001"):
        return None
    try:
        started = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return None
    return max((datetime.now(UTC) - started).total_seconds(), 0.0) / 86400.0  # clamp skew


def _added_days_ago(path: str) -> float | None:
    """Days since ``path`` was first added to git (its creating commit), or None if unknowable.
    Used to grace a freshly-added workflow that has no run on the default branch yet."""
    p = subprocess.run(
        ["git", "log", "--diff-filter=A", "--format=%cI", "-1", "--", path],
        cwd=REPO_ROOT, capture_output=True, text=True, check=False,
    )
    out = (p.stdout or "").strip()
    if p.returncode != 0 or not out:
        return None
    try:
        added = datetime.fromisoformat(out.splitlines()[-1].replace("Z", "+00:00"))
    except ValueError:
        return None
    return max((datetime.now(UTC) - added).total_seconds(), 0.0) / 86400.0


def _latest_completed(wf: str, *, no_branch: bool, event: str | None) -> tuple[dict | None, str | None]:
    """The newest COMPLETED run (skips in-progress / a re-run reverting conclusion to null) of a
    MAIN_EVENTS trigger. A pull-request or merge-queue run is a branch's, never main's: a no_branch
    workflow read pr-body.yml's red run of a feature branch as main's and refused every push
    (#2304; the fast check's runs have the same shape)."""
    args = ["run", "list", "--workflow", wf, "--status", "completed", "--limit", "20", "--json", RUN_FIELDS]
    if not no_branch:
        args += ["--branch", BRANCH]
    if event:
        args += ["--event", event]
    data, err = _gh_json(args)
    if err is not None:
        return None, err
    return next((r for r in data or [] if isinstance(r, dict) and r.get("event") in MAIN_EVENTS), None), None


def _replaced(wf: str, run: dict, no_branch: bool) -> bool:
    """True iff a newer run of `wf` on the same trigger was created while `run` was going: the one
    `cancel-in-progress` cancelled it for. Every group is keyed by its trigger too (#2157), so a
    push or a dispatch beside a night replaces nothing. A run cut off at its own time limit has
    none; one whose window or neighbours cannot be read counts as not replaced, so it stays red."""
    start, end, rid, event = run.get("createdAt"), run.get("updatedAt"), run.get("databaseId"), run.get("event")
    if not (start and end and rid and event):
        return False
    args = ["run", "list", "--workflow", wf, "--event", event, "--created", f"{start}..{end}",
            "--limit", "20", "--json", "databaseId"]
    if not no_branch:
        args += ["--branch", BRANCH]
    data, err = _gh_json(args)
    return err is None and isinstance(data, list) and any(
        isinstance(r, dict) and (r.get("databaseId") or 0) > rid for r in data)


def _failed_for(run: dict, wf: str, no_branch: bool, signature: str) -> bool:
    """True iff this red run failed for the ALLOWLISTED reason (else a real break must not be masked)."""
    rid = str(run.get("databaseId", ""))
    if not rid:
        return False
    # --log-failed returns only the failed steps; small for these upload/checkout failures. Give it more
    # time than a plain list call since it streams a log.
    code, out, _ = _gh(["run", "view", rid, "--repo", REPO, "--log-failed"], timeout=45)
    return code == 0 and signature in out


# THE SELF-REFERENCE, AND WHY IT IS THE ROOT (#681). This script's verdict on every OTHER workflow
# is a reading of that workflow's own run. Its verdict on ITSELF is a reading of this same report,
# one day older — so a red here reproduces itself for as long as the repository exists. Measured:
# a single Link-check hiccup on 2026-08-12 (exit 22, an HTTP failure) turned into 15 consecutive
# red days, each run naming nothing but the previous run, with a push alert on every one of them.
#
# Fifteen days of that is not a gate that is red; it is a gate that has taught its reader that red
# here means nothing. On day sixteen something real lands in the same message and goes unread.
#
# So the fix is not to stop looking at itself — a sweep that silently stopped running must still
# fail, and `stale_days` is what measures that. It is to stop counting a verdict that carries no
# information: a previous run whose findings were ONLY about this workflow said nothing except that
# it had said something. Neither does one whose report named a sibling as well: every subject of a
# report (a workflow's run, the ruleset, the alerts) is read again by this run, so counting the old
# report adds nothing but itself, and kept the sweep red a day longer than the last red it named
# (7 November 2026: ci-health.yml listed beside the weekly runs it had already listed). What still
# fails here is what this run does not read again: a run with no report (a crashed checkout, an
# unreachable `gh`), a run in which another step failed beside the report (a merged-unclosed crash,
# an internal name on main), and a run whose log cannot be read at all. Fail closed.
_BULLET = re.compile(r"•\s*([^:]+):")


def report_subjects(log: str) -> set[str]:
    """Every subject named in a failure report's bullet list. PURE — the discriminator's core.

    A bullet reads `• <subject>: <what>`, where the subject is a workflow file name, or something
    else entirely (`branch ruleset`, `repo settings`). Returns an empty set for a run that produced
    no report at all, which is a crash and must never be exempted.
    """
    return {m.group(1).strip() for m in _BULLET.finditer(log)}


def restates_itself(log: str, wf: str) -> bool:
    """True iff a red run of `wf` whose failed log is `log` failed on its report alone. PURE.

    Its subjects are the report's bullets, and this run judges each of them again. A log with no
    subject at all is a crash and is never exempt; nor is one with a second `##[error]`, a step
    beside the report that failed too.
    """
    return bool(report_subjects(log)) and log.count("##[error]") <= 1


def _failed_only_about_itself(run: dict, wf: str) -> bool:
    """True iff this red run of `wf` failed on its report alone — findings this run reads again."""
    rid = str(run.get("databaseId", ""))
    if not rid:
        return False
    code, out, _ = _gh(["run", "view", rid, "--repo", REPO, "--log-failed"], timeout=45)
    if code != 0:
        return False  # unreadable log -> treat as a real failure
    return restates_itself(out, wf)


def _classify(wf: str, run: dict, pol: dict, who: str | None = None, replaceable: bool = True) -> None:
    who = who or wf  # what the lines name: the workflow, or one job of it (#1946)
    concl = run.get("conclusion")
    url = run.get("url", "")
    er = pol.get("expected_red")
    if concl == SUCCESS:
        if er:
            warns.append(f"{who}: UNEXPECTEDLY GREEN — remove it from the expected-red allowlist "
                         f"(repo may be public / GHAS enabled now).")
        return
    # A CANCELLED NIGHT MEASURED NOTHING (#1929). GitHub ends a job past its `timeout-minutes` as
    # `cancelled`, and the money mutation run did so three nights running while this warned. A
    # cancelled push or pull-request run, or a night a newer scheduled run of its workflow
    # replaced, stays a warning.
    if concl == "cancelled" and (run.get("event") != "schedule"
                                 or (replaceable and _replaced(wf, run, pol["no_branch"]))):
        warns.append(f"{who}: latest completed run was cancelled — {url}")
        return
    if concl in HARD_FAIL_CONCLUSIONS or concl == "cancelled":
        if er:
            today = datetime.now(UTC).date().isoformat()
            if today > er["expiry"]:
                fails.append(f"{who}: expected-red EXPIRED {er['expiry']} ({er['reason']}) — re-triage; {url}")
            elif _failed_for(run, wf, pol["no_branch"], er["signature"]):
                notes.append(f"{who}: red as expected ({er['reason']}; ignore until {er['expiry']}).")
            else:
                fails.append(f"{who}: RED but NOT the expected '{er['signature']}' failure — a real break; {url}")
            return
        # Advisory workflows never block a local push (see the POLICY note). Server mode falls
        # through to the hard fail below, so the daily sweep still reports it as broken.
        if pol.get("advisory") and not _SERVER:
            warns.append(f"{who}: latest run on {BRANCH} = {concl} (advisory — not blocking this "
                         f"push; still required to MERGE, and the daily cron pages on it); {url}")
            return
        if pol.get("ancestor_warn") and not _SERVER and _is_ancestor(run.get("headSha", "")):
            # LOCAL ONLY. The rationale — "your push may be the fix" — is a pre-push concern; on
            # the server HEAD is always main's tip, so `is-ancestor` holds for every run on main
            # (a run on the tip included) and this hatch would swallow every red gate. It did:
            # the first cron reported "all 9 workflows green" while docs.yml's weekly sweep was
            # genuinely red. In server mode a red gate is a red gate.
            warns.append(f"{who}: latest run = {concl}, but its commit {run.get('headSha','')[:8]} "
                         f"is an ancestor of HEAD — your push may be the fix; {url}")
            return
        if pol.get("self_report") and _failed_only_about_itself(run, wf):
            notes.append(f"{who}: its own last run was red on its report alone, and this run judges "
                         f"every finding of that report again, so it is reported and not counted "
                         f"(#681). Liveness is still judged on the schedule run's age; {url}")
            return
        fails.append(f"{who}: latest run on {BRANCH} = {concl} — {url}")
        return
    # A `skipped` run is normally indistinguishable from a guard that silently no-opped, so it warns.
    # Allow it ONLY where a workflow documents that skipping is its correct behaviour, and only for
    # `skipped` — every other odd conclusion still warns, so this cannot mask a real break.
    if concl == "skipped" and pol.get("expected_skipped"):
        notes.append(f"{who}: skipped as expected ({pol['expected_skipped']}).")
        return
    # action_required / neutral / skipped / stale / None / anything new -> never a silent green
    warns.append(f"{who}: conclusion={concl!r} (not success) — investigate; {url}")


def _check_jobs(wf: str, pol: dict, drun: dict | None) -> None:
    """Judge each job of ``pol["jobs"]`` on the newest scheduled run it ran in, against its window.

    One workflow on two crons (#1946): mutmut.yml's nights skip its weekly job and its week skips
    the nightly ones, so the workflow's newest scheduled run says nothing about the job it skipped,
    and a green night hid a red or a missing week. Runs are read newest first, and a job not seen
    within its window of days has stopped. A newer green dispatch ran every job again; a newer run
    beside a cancelled job replaced nothing, since the week has a concurrency group of its own.
    """
    windows = dict(pol["jobs"])
    args = ["run", "list", "--workflow", wf, "--event", "schedule", "--status", "completed",
            "--limit", "20", "--json", RUN_FIELDS]
    if not pol["no_branch"]:
        args += ["--branch", BRANCH]
    runs, err = _gh_json(args)
    if err is not None:
        warns.append(f"{wf}: could not read its scheduled runs ({err}) — its jobs not judged.")
        return
    for run in runs or []:
        age = _age_days(run)
        for name, days in list(windows.items()):
            if age is not None and age > days:
                del windows[name]
                (fails if _SERVER else warns).append(
                    f"{wf} ({name}): no scheduled run of this job in the last {days}d — "
                    f"its cron may have stopped firing.")
        if not windows:
            return
        view, verr = _gh_json(["run", "view", str(run.get("databaseId", "")), "--json", "jobs"])
        if verr is not None:
            warns.append(f"{wf}: could not read the jobs of run {run.get('databaseId')} ({verr}) — "
                         f"not judged.")
            return
        for job in (view or {}).get("jobs") or []:
            name = job.get("name")
            if name not in windows or job.get("conclusion") in (None, "skipped"):
                continue
            del windows[name]
            if (drun is not None and drun.get("conclusion") == SUCCESS
                    and (drun.get("databaseId") or 0) > (run.get("databaseId") or 0)):
                if job["conclusion"] != SUCCESS:
                    notes.append(f"{wf} ({name}): last scheduled run was red but a newer manual "
                                 f"re-run on {BRANCH} is green — superseded.")
                continue
            _classify(wf, {**run, "conclusion": job["conclusion"], "url": job.get("url") or run.get("url", "")},
                      pol, who=f"{wf} ({name})", replaceable=False)
    for name in windows:
        notes.append(f"{wf} ({name}): not yet seen in a scheduled run — staleness not measurable.")


def _check_workflow(wf: str, pol: dict) -> None:
    run, err = _latest_completed(wf, no_branch=pol["no_branch"], event=pol.get("main_event"))
    if err is not None:
        warns.append(f"{wf}: could not read runs ({err}) — not blocking.")
        return
    if run is None:
        if pol.get("expected_red") or pol["no_branch"]:
            notes.append(f"{wf}: no completed push, scheduled or dispatched run yet (expected for a "
                         f"tag-driven / pull-request-only / not-yet-run workflow).")
        else:
            grace = pol.get("grace_days")
            age = _added_days_ago(os.path.join(WORKFLOW_DIR, wf)) if grace else None
            if grace and age is not None and age <= grace:
                notes.append(f"{wf}: added {age:.0f}d ago with no run on {BRANCH} yet (≤{grace}d grace) — "
                             f"dispatch it on {BRANCH} to seed a baseline before the grace ends.")
            elif pol.get("advisory") and not _SERVER:
                warns.append(f"{wf}: has NEVER completed a run on {BRANCH} (advisory — not blocking "
                             f"this push; the daily cron pages on it) — misconfigured or disabled?")
            else:
                fails.append(f"{wf}: has NEVER completed a run on {BRANCH} — misconfigured or disabled?")
        return
    _classify(wf, run, pol)

    # Cron liveness: judge the latest SCHEDULE run's conclusion + age — a green push run otherwise hides a
    # dead/failed weekly sweep. Staleness only WARNs here; grace until the first cron fires.
    if pol.get("stale_days"):
        srun, serr = _latest_completed(wf, no_branch=pol["no_branch"], event="schedule")
        if serr is None and srun is not None:
            # Superseded only by a newer MANUAL run: a workflow_dispatch re-runs the same job the
            # cron does, so its green verdict genuinely re-verifies the condition. A push run does
            # not qualify — docs.yml, for one, gates its link-rot job on
            # `event == schedule || workflow_dispatch`, so a green push run proves nothing about
            # the links the cron flagged.
            drun, derr = _latest_completed(wf, no_branch=pol["no_branch"], event="workflow_dispatch")
            superseded = (
                derr is None
                and drun is not None
                and (drun.get("conclusion") or "") == SUCCESS
                and drun.get("databaseId") is not None
                and srun.get("databaseId") is not None
                and drun["databaseId"] > srun["databaseId"]
            )
            if superseded and (srun.get("conclusion") or "") != SUCCESS:
                # The cron's last verdict is red, but a newer manual re-run of the same workflow
                # went green — the condition it flagged is fixed, only the cron has not re-verified
                # it yet. Real state, no action: a note, not a daily page. (Liveness is still
                # judged below on the schedule run's age.)
                notes.append(f"{wf}: last scheduled run was red but a newer manual re-run on "
                             f"{BRANCH} is green — superseded, awaiting the next cron to re-verify.")
            else:
                _classify(wf, srun, pol)
            age = _age_days(srun)
            if age is not None and age > pol["stale_days"]:
                # Locally a stale cron only warns (never block the push that fixes it); the
                # server-side cron hard-fails so the deadness is surfaced instead of decaying.
                (fails if _SERVER else warns).append(
                    f"{wf}: last scheduled (cron) run was {age:.0f}d ago (> {pol['stale_days']}d) — "
                    f"the cron may have stopped firing.")
            if pol.get("jobs"):
                _check_jobs(wf, pol, drun if derr is None else None)
        elif serr is None:
            notes.append(f"{wf}: weekly cron not yet observed (no schedule run) — staleness not measurable.")


def _check_drift() -> None:
    files = ({f for f in os.listdir(WORKFLOW_DIR) if f.endswith((".yml", ".yaml"))}
             if os.path.isdir(WORKFLOW_DIR) else set())
    for f in sorted(files - POLICY.keys()):
        fails.append(f"{f}: workflow file has no CI-health policy entry — add it to scripts/check_ci_health.py.")
    for f in sorted(POLICY.keys() - files):
        fails.append(f"{f}: policy entry has no matching workflow file — remove it or restore the workflow.")
    data, err = _gh_json(["workflow", "list", "--all", "--json", "name,path,state"])
    if err is None and isinstance(data, list):
        for w in data:
            base = os.path.basename(w.get("path", ""))
            if base in POLICY and w.get("state") != "active":
                fails.append(f"{base}: workflow state = {w.get('state')} (not active) — a disabled gate.")


def _check_ruleset() -> None:
    """Assert the default branch is genuinely protected by the expected checks and signed commits (#2126).

    Reads ``rules/branches/<BRANCH>`` — the rules GitHub *actually enforces* on merge, not a ruleset's
    stored config — so an inactive, evaluate-only, or plan-disabled ruleset (which enforces nothing) is
    caught. Closes the "present but inert" class: this ruleset silently gated nothing for days while the
    org was on Free (the endpoint 403s there), and no per-workflow check could see it.
    """
    code, out, err = _gh(["api", f"repos/{REPO}/rules/branches/{BRANCH}"])
    if code != 0:
        first = (err or out or f"exit {code}").strip().splitlines()[0] if (err or out) else f"exit {code}"
        if "403" in first or "Upgrade" in first:
            fails.append(f"branch ruleset: rules/branches/{BRANCH} → 403 ({first}) — rulesets are NOT "
                         f"enforcing (org lost Team, or repo went private without it). {BRANCH} is unprotected.")
        else:
            warns.append(f"branch ruleset: could not read rules/branches/{BRANCH} ({first}) — not blocking.")
        return
    try:
        rules = json.loads(out or "[]")
    except json.JSONDecodeError as exc:
        warns.append(f"branch ruleset: bad JSON from rules/branches/{BRANCH} ({exc}) — not blocking.")
        return
    # SIGNED COMMITS ARE REQUIRED (#1950, #2126). The rule is back on main since 11 October 2026,
    # now that the commits a stop brings are signed; a ruleset that drops it fails.
    if any(r.get("type") == "required_signatures" for r in rules):
        notes.append(f"branch ruleset: signed commits required on {BRANCH}.")
    else:
        fails.append(f"branch ruleset: signed commits are not required on {BRANCH} — the "
                     f"required_signatures rule is gone (#2126).")
    rsc = next((r for r in rules if r.get("type") == "required_status_checks"), None)
    if rsc is None:
        present = sorted({r.get("type") for r in rules}) or ["none"]
        fails.append(f"branch ruleset: no required-status-checks rule enforced on {BRANCH} "
                     f"(rules in effect: {present}) — CI is not a merge gate.")
        return
    checks = rsc.get("parameters", {}).get("required_status_checks", [])
    enforced = {c.get("context") for c in checks}
    # A REQUIRED CHECK WITHOUT A SOURCE accepts a status of that name from anyone who can post a
    # commit status — any token with `statuses: write`, any app. Pinned to GitHub Actions it can
    # only come from a workflow run (#1372). A ruleset setting nobody can fix from a branch: it warns
    # on a local push and fails the daily server sweep, the way a stale cron does.
    unpinned = sorted(c.get("context") for c in checks if c.get("integration_id") is None)
    if unpinned:
        (fails if _SERVER else warns).append(f"branch ruleset: {len(unpinned)} required check(s) on {BRANCH} accept a status "
                     f"from any source (no integration_id): {unpinned} — pin each to GitHub Actions.")
    missing = EXPECTED_REQUIRED_CHECKS - enforced
    if missing:
        fails.append(f"branch ruleset: required checks missing from the {BRANCH} ruleset "
                     f"{sorted(missing)} — those gates are not enforced on merge.")
    extra = enforced - EXPECTED_REQUIRED_CHECKS
    if extra:
        warns.append(f"branch ruleset: unexpected required checks on {BRANCH} {sorted(extra)} — "
                     f"update EXPECTED_REQUIRED_CHECKS if this is intended.")
    if not missing:
        notes.append(f"branch ruleset: active on {BRANCH}; enforcing all {len(EXPECTED_REQUIRED_CHECKS)} "
                     f"expected required checks.")


def _check_repo_settings() -> None:
    """Assert the two merge-hygiene repo settings are ON, and merge commits and rebase merges OFF.

    ``delete_branch_on_merge`` off once let 9 stale branches accumulate; ``allow_auto_merge`` off
    silently broke every Dependabot auto-merge (the workflow failed with 'Auto merge is not allowed
    for this repository', and only a red CI-health run surfaced it). Both are day-one settings in the
    migration plan — catch them here rather than letting the next Dependabot PR trip over them.
    """
    code, out, err = _gh(["api", f"repos/{REPO}"])
    if code != 0 or not out:
        first = (err or out or f"exit {code}").strip().splitlines()[0] if (err or out) else f"exit {code}"
        warns.append(f"repo settings: could not read repos/{REPO} ({first}) — not blocking.")
        return
    try:
        data = json.loads(out)
    except json.JSONDecodeError as exc:
        warns.append(f"repo settings: bad JSON from repos/{REPO} ({exc}) — not blocking.")
        return
    for key in ("allow_auto_merge", "delete_branch_on_merge"):
        if key not in data:
            # The field is omitted entirely for a token without push/admin scope — notably the
            # workflow GITHUB_TOKEN in server mode. Absent means "not visible", not "disabled";
            # asserting on it would fail the daily cron every day on a correctly-configured repo.
            notes.append(f"repo setting {key}: not visible to this token — assertion skipped.")
            continue
        if data.get(key) is not True:
            fails.append(
                f"repo setting {key} is not enabled — Settings → General "
                f"(or `gh api -X PATCH repos/{REPO} -f {key}=true`)."
            )
    if data.get("allow_auto_merge") is True and data.get("delete_branch_on_merge") is True:
        notes.append("repo settings: allow_auto_merge + delete_branch_on_merge both ON.")
    # The ruleset check relies on squash-only merging: GitHub signs the commit that lands (#2111).
    for key in ("allow_merge_commit", "allow_rebase_merge"):
        if key not in data:
            notes.append(f"repo setting {key}: not visible to this token — assertion skipped.")
        elif data[key] is not False:
            fails.append(
                f"repo setting {key} is on, but required signatures assume squash-only merging — "
                f"Settings → General (or `gh api -X PATCH repos/{REPO} -F {key}=false`)."
            )


def _check_security_settings() -> None:
    """Assert Dependabot alerts and secret-scanning push protection are ON (#1379).

    Both are repository settings, so no workflow run shows one switched off: a vulnerable
    dependency then raises no alert, and a pushed secret is not stopped at the push. The owner
    switched both on on 24 September 2026; this keeps them on.

    Both need ADMIN read. ``security_and_analysis`` is simply absent from ``repos/{REPO}`` for any
    other token, and ``vulnerability-alerts`` answers 404 alike for "off" and "not yours to see" —
    so the second is asked only once the first has shown that this token may look. The daily
    cron's GITHUB_TOKEN never may: there the check is noted as not run, never counted as a pass,
    and the pre-push run on the maintainer's token is the one that measures it.
    """
    code, out, err = _gh(["api", f"repos/{REPO}"])
    if code != 0 or not out:
        first = ((err or out).strip() or f"exit {code}").splitlines()[0]
        warns.append(f"security settings: could not read repos/{REPO} ({first}) — NOT RUN, not blocking.")
        return
    try:
        analysis = json.loads(out).get("security_and_analysis")
    except (json.JSONDecodeError, AttributeError) as exc:
        warns.append(f"security settings: bad JSON from repos/{REPO} ({exc}) — NOT RUN, not blocking.")
        return
    if not isinstance(analysis, dict):
        (notes if _SERVER else warns).append(
            "security settings: not visible to this token (admin read needed) — Dependabot alerts "
            "and push protection NOT RUN, which is not a pass.")
        return
    push = (analysis.get("secret_scanning_push_protection") or {}).get("status")
    if push != "enabled":
        fails.append(f"security settings: secret-scanning push protection is {push or 'absent'} — "
                     "turn it on under Settings → Advanced Security.")
    code, _, err = _gh(["api", f"repos/{REPO}/vulnerability-alerts"])
    if code == 0:
        if push == "enabled":
            notes.append("security settings: Dependabot alerts + secret-scanning push protection both ON.")
    elif "HTTP 404" in err:
        fails.append("security settings: Dependabot alerts are OFF — turn them on under "
                     "Settings → Advanced Security.")
    else:
        first = (err.strip() or f"exit {code}").splitlines()[0]
        warns.append(f"security settings: could not read vulnerability-alerts ({first}) — NOT RUN, "
                     "not blocking.")


# The bands an open alert may not sit in: CodeQL's `security_severity_level`, its CVSS grading.
# `rule.severity` (error/warning/note) grades code quality and is not read here.
_BLOCKING_ALERT_LEVELS = frozenset({"critical", "high"})


def _check_code_scanning() -> None:
    """Read the open high and critical code-scanning alerts on the default branch (#1617).

    The required ``Analyze (…)`` checks prove that CodeQL RAN: the analyze step uploads what it
    found and succeeds whatever that is, and a high alert merged through both with #1326. What it
    FOUND is read here, from the alerts themselves, so a dismissal in the Security tab counts —
    which a count taken from the SARIF would not. Making a finding block a merge is a
    ``code_scanning`` rule in the branch ruleset, a repository setting; until one exists this is
    the alarm. Locally it warns, like the scanners' own runs: an alert on main clears only after
    the fix merges, so failing here would block the push that carries the fix. The daily sweep
    fails and pages. ci-health.yml grants its token ``security-events: read``, so "could not read"
    is a failed sweep there, never a pass. One page: the 100 newest open alerts.
    """
    code, out, err = _gh(["api", f"repos/{REPO}/code-scanning/alerts?state=open&per_page=100"])
    if code != 0:
        first = ((err or out).strip() or f"exit {code}").splitlines()[0]
        warns.append(f"code scanning: could not read the open alerts ({first}) — NOT RUN, "
                     "not blocking.")
        return
    try:
        alerts = json.loads(out or "[]")
    except json.JSONDecodeError as exc:
        warns.append(f"code scanning: bad JSON from code-scanning/alerts ({exc}) — NOT RUN, "
                     "not blocking.")
        return
    if not isinstance(alerts, list):
        warns.append("code scanning: code-scanning/alerts did not answer with a list — NOT RUN, "
                     "not blocking.")
        return
    high = [a for a in alerts if isinstance(a, dict)
            and (a.get("rule") or {}).get("security_severity_level") in _BLOCKING_ALERT_LEVELS]
    if not high:
        notes.append(f"code scanning: no open high or critical alert on {BRANCH}.")
        return
    where: list[str] = []
    for alert in high:
        loc = (alert.get("most_recent_instance") or {}).get("location") or {}
        where.append(f"{(alert.get('rule') or {}).get('id', '?')} at "
                     f"{loc.get('path', '?')}:{loc.get('start_line', '?')}")
    (fails if _SERVER else warns).append(
        f"code scanning: {len(high)} open high/critical alert(s) on {BRANCH} — {'; '.join(where)}. "
        "A green Analyze check means CodeQL ran, not that it found nothing: fix or dismiss each "
        f"under Security → Code scanning (https://github.com/{REPO}/security/code-scanning).")


def _check_secondary_remote_sync() -> None:
    """WARN if GitHub's default branch and an optional secondary remote have drifted apart.

    OFF BY DEFAULT: this only runs when ``BALANCE_SECONDARY_REMOTE_HOST`` names the host of a
    second remote that is expected to carry the same ``main``. Unset (the normal single-remote
    setup) it returns immediately, so the check adds nothing to a plain clone.

    Where it is configured, the failure it catches is silent: a GitHub-side PR merge (especially
    auto-merge) never reaches the second remote, so the two ``main``s diverge commit by commit
    until someone notices. Distinguish a benign fast-forward lag (just behind — push it) from a
    genuine divergence (both carry unique commits — reconcile by hand); only the latter is a real
    problem. Read-only: ``git remote -v`` + ``git ls-remote`` on each URL.
    """
    secondary_host = os.environ.get("BALANCE_SECONDARY_REMOTE_HOST", "").strip()
    if not secondary_host:
        return  # not configured — single-remote setup
    urls = _remote_urls()
    gh_url = next((u for u in sorted(urls) if _is_github(u)), None)
    secondary_url = next((u for u in sorted(urls) if secondary_host in u), None)
    if not gh_url or not secondary_url:
        return  # the configured secondary remote isn't present here — nothing to compare
    secondary_label = _host(secondary_url)
    gh_sha = _ls_remote_sha(gh_url, BRANCH)
    sec_sha = _ls_remote_sha(secondary_url, BRANCH)
    if gh_sha is None or sec_sha is None:
        unreachable = "github" if gh_sha is None else secondary_label
        warns.append(f"secondary remote: could not read {BRANCH} from {unreachable} "
                     f"(ls-remote failed / offline / no creds) — not blocking.")
        return
    if gh_sha == sec_sha:
        notes.append(f"secondary remote: github + {secondary_label} agree on {BRANCH} ({gh_sha[:8]}).")
        return
    behind = _is_ancestor_of(sec_sha, gh_sha)  # secondary an ancestor of github → github ahead
    ahead = _is_ancestor_of(gh_sha, sec_sha)  # github an ancestor of secondary → secondary ahead
    if behind is None or ahead is None:
        warns.append(f"secondary remote: {BRANCH} differs (github {gh_sha[:8]} vs {secondary_label} "
                     f"{sec_sha[:8]}) but the commits aren't local to classify — "
                     f"run `git fetch --all` then re-check.")
    elif behind:
        warns.append(f"secondary remote: {secondary_label} is BEHIND github on {BRANCH} "
                     f"({sec_sha[:8]} → {gh_sha[:8]}) — a GitHub-side merge hasn't reached it. "
                     f"Fast-forward it: `git push origin {BRANCH}` (benign lag, not a divergence).")
    elif ahead:
        warns.append(f"secondary remote: {secondary_label} is AHEAD of github on {BRANCH} "
                     f"({gh_sha[:8]} → {sec_sha[:8]}) — a push reached it but not github; "
                     f"push it to github so they match.")
    else:
        warns.append(f"secondary remote: github and {secondary_label} have DIVERGED on {BRANCH} "
                     f"(github {gh_sha[:8]}, {secondary_label} {sec_sha[:8]}) — both carry unique "
                     f"commits. This is the real problem: reconcile by hand before it compounds.")


def _remote_branch_tips() -> dict[str, str] | None:
    """Map origin branch name → tip SHA (``git ls-remote --heads origin``), or None if unreadable.
    ``origin`` FETCHES from GitHub (enforced in main()), so these are GitHub's branch heads."""
    try:
        p = subprocess.run(
            ["git", "ls-remote", "--heads", "origin"],
            cwd=REPO_ROOT, capture_output=True, text=True, timeout=GH_TIMEOUT,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, check=False,
    )
    except subprocess.TimeoutExpired:
        return None
    if p.returncode != 0:
        return None
    tips: dict[str, str] = {}
    for line in p.stdout.splitlines():
        sha, _, ref = line.partition("\t")
        if ref.startswith("refs/heads/"):
            tips[ref[len("refs/heads/"):]] = sha
    return tips


def _compare_status(head_sha: str) -> str | None:
    """GitHub's compare status of ``BRANCH...head_sha``: 'behind'/'identical' → head is fully in the
    default branch; 'ahead'/'diverged' → head carries commits the default branch does not. None on
    error. Server-side, so it needs no local copy of head_sha (a stranded tip is usually unfetched)."""
    code, out, _ = _gh(["api", f"repos/{REPO}/compare/{BRANCH}...{head_sha}", "--jq", ".status"], timeout=20)
    if code != 0:
        return None
    return out.strip() or None


def _check_merged_pr_tips() -> None:
    """WARN when a MERGED PR's branch still carries commits that never reached the default branch.

    The 2026-07-17 incident: PR #39 was merged at click time while two more commits were still landing
    on its branch; GitHub merged the branch head as it was THEN, so the later commits stranded off main
    and needed a rescue PR. This surfaces that on the next preflight. Read-only, and skips the common
    non-strand shapes to stay quiet: a deleted branch (the healthy default after merge), a branch that
    still heads an OPEN PR (legit ongoing work / a reused branch), and fork PRs (their head lives in the
    fork, not origin). The stranded/merged distinction is GitHub's own compare status, so it needs no
    local copy of the (usually-unfetched) tip.
    """
    prs, err = _gh_json(["pr", "list", "--search", "is:merged sort:updated-desc", "--limit", "50",
                         "--json", "number,headRefName,headRefOid,isCrossRepository"])
    if err is not None or not isinstance(prs, list):
        warns.append(f"merged-PR strand check: could not list merged PRs ({err or 'unexpected shape'}) — not blocking.")
        return
    tips = _remote_branch_tips()
    if tips is None:
        warns.append("merged-PR strand check: could not read origin branches (ls-remote failed) — not blocking.")
        return
    open_prs, _ = _gh_json(["pr", "list", "--state", "open", "--limit", "100", "--json", "headRefName"])
    open_branches = {p.get("headRefName") for p in open_prs} if isinstance(open_prs, list) else set()

    seen: set[str] = set()
    for pr in prs:  # newest-merged first, so the first PR seen per branch is its most recent merge
        if pr.get("isCrossRepository"):
            continue
        branch = pr.get("headRefName") or ""
        if not branch or branch in seen:
            continue
        seen.add(branch)
        tip = tips.get(branch)
        if tip is None or tip == pr.get("headRefOid"):
            continue  # branch deleted, or its head is exactly what merged → nothing stranded
        if branch in open_branches:
            continue  # a still-open PR tracks these newer commits → not stranded
        if _compare_status(tip) in ("ahead", "diverged"):
            warns.append(
                f"merged-PR strand: branch '{branch}' (merged in #{pr.get('number')}) has commit "
                f"{tip[:8]} that is NOT on {BRANCH} — commits landed after the merge and stranded off "
                f"{BRANCH}. Open a follow-up PR for the tail, or delete the branch if it's obsolete.")


def _finish_server_mode() -> None:
    """In server mode, "checked nothing" must not read as "everything is fine".

    Locally every degraded path (no gh, offline, auth blip, per-workflow API error) warns and
    passes, so a flaky network never blocks a push. The daily cron has the opposite duty: it is
    the only thing watching, so a sweep that could not actually look must fail loudly rather than
    report green.
    """
    if not _SERVER:
        return
    blind = [w for w in warns if "could not read" in w or "not blocking" in w or "skipped" in w]
    if blind:
        fails.append(
            "server mode: the sweep could not complete every check "
            f"({len(blind)} degraded), so its green result would be meaningless — "
            "treat as a failed sweep and re-run."
        )


def _skip_ledger_path() -> str:
    """Where a use of the escape hatch is written down. Under `.git/` so it survives every branch and
    never dirties the tree; `CI_HEALTH_SKIP_LOG` overrides it (tests, a worktree)."""
    return os.environ.get("CI_HEALTH_SKIP_LOG") or os.path.join(REPO_ROOT, ".git", "ci-health-skips.log")


def _git_word(*args: str) -> str:
    try:
        out = subprocess.run(["git", "-C", REPO_ROOT, *args], capture_output=True, text=True, timeout=5)
        return out.stdout.strip() or "?"
    except (OSError, subprocess.TimeoutExpired):
        return "?"


def _record_skip() -> str:
    """Append one line per use of CI_HEALTH_SKIP=1: when, who, which branch and commit, and the reason
    given in CI_HEALTH_SKIP_REASON. An escape hatch that leaves no trace is, a month later,
    indistinguishable from a gate that never fired (2026-09-04). Never blocks the push itself: a
    ledger that cannot be written is reported, not enforced."""
    path = _skip_ledger_path()
    reason = os.environ.get("CI_HEALTH_SKIP_REASON", "").strip().replace("\t", " ").replace("\n", " ") or "-"
    who = os.environ.get("USER") or _git_word("config", "user.name")
    line = "\t".join([
        datetime.now(UTC).isoformat(timespec="seconds"),
        who,
        _git_word("rev-parse", "--abbrev-ref", "HEAD"),
        _git_word("rev-parse", "--short", "HEAD"),
        reason,
    ])
    try:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
    except OSError as exc:
        print(f"  ⚠ could not record the skip in {path}: {exc} — write it down yourself.")
    return path


def _print_skips() -> int:
    """`--skips`: list every recorded use of the escape hatch, oldest first."""
    path = _skip_ledger_path()
    if not os.path.exists(path):
        print(f"[ci-health] no recorded skips ({path} does not exist).")
        return 0
    with open(path, encoding="utf-8") as fh:
        lines = [ln.rstrip("\n") for ln in fh if ln.strip()]
    print(f"[ci-health] {len(lines)} recorded skip(s) in {path} — when · who · branch · commit · reason:")
    for ln in lines:
        print("  " + ln.replace("\t", " · "))
    return 0


def main() -> int:
    global BRANCH
    if "--skips" in sys.argv[1:]:
        return _print_skips()
    if os.environ.get("CI_HEALTH_SKIP") == "1":
        path = _record_skip()
        print(f"  ⚠ CI health check skipped (CI_HEALTH_SKIP=1) — recorded in {path}; "
              "re-enable it for the next push.")
        return 0
    if os.environ.get("GITHUB_ACTIONS") and not _SERVER:
        print("  · CI health check skipped inside GitHub Actions (the gates run directly here; "
              "the ci-health.yml cron opts back in via CI_HEALTH_SERVER=1).")
        return 0

    # Enforce that `origin` FETCHES from GitHub (the source of truth).
    # Fetching from anywhere else lets `origin/main` silently lag GitHub, so a branch cut off it starts
    # from a stale base (this bit us twice). Local + gh-independent, so it runs even offline. BLOCKING,
    # so a mis-set fetch URL can't quietly come back on another box. Pushurls are left untouched.
    origin_fetch = _origin_fetch_url()
    if origin_fetch is not None and not _is_github(origin_fetch):
        print(f"  ✗ CI health check FAILED — origin FETCHES from {_host(origin_fetch)}, not GitHub.")
        print("      `origin/main` will lag the real main; a branch cut off it starts from a stale base.")
        print(f"      Fix (both pushurls stay intact): git remote set-url origin https://github.com/{REPO}.git")
        return 1

    if _gh(["--version"])[0] == 127:
        print("  ⚠ gh not installed — skipping CI health check (install gh for pre-push CI visibility).")
        return 0
    if _gh(["auth", "status"])[0] != 0:
        print("  ⚠ gh not authenticated / offline — skipping CI health check (warn, not block).")
        return 0

    # Pin the repo + resolve the default branch (doubles as the auth probe). A resolution / auth-scope
    # error here is a CONFIG error, not a transient blip — abort LOUDLY so the guard can't silently
    # no-op. NOTE: `gh repo view` takes the repo POSITIONALLY, not via --repo.
    code, out, err = _gh(["repo", "view", REPO, "--json", "defaultBranchRef"])
    if code != 0 or not out:
        first = (err or "no output").strip().splitlines()[0]
        # A 5xx / timeout / rate-limit is GitHub being unavailable, not a misconfiguration, and a
        # push must survive that — on 2026-08-17 api.github.com answered 503 for minutes while
        # `gh auth status` still succeeded, so control reached here and every push on the box was
        # blocked by an outage. NOT in server mode: the daily cron's whole duty is to notice, so
        # "could not look" must stay a failed sweep there rather than a quiet green.
        if _is_transient(code, first) and not _SERVER:
            print(f"  ⚠ GitHub API unavailable ({first}) — skipping CI health check "
                  f"(warn, not block: an outage is what the local gate exists to survive).")
            return 0
        print(f"  ✗ CI health check: cannot resolve {REPO} via gh ({first}). "
              f"Auth scope (needs actions:read) or the repo pin is wrong — fix it, or set CI_HEALTH_SKIP=1.")
        return 1
    try:
        BRANCH = (json.loads(out).get("defaultBranchRef") or {}).get("name") or "main"
    except json.JSONDecodeError:
        BRANCH = "main"

    # The checks are mutually independent, latency-bound (one to five gh round-trips each) and
    # only append to the module-level fails/warns/notes lists — run them concurrently. Output
    # is printed sorted so the report stays deterministic regardless of completion order.
    checks: list = [_check_drift, _check_ruleset, _check_repo_settings, _check_security_settings,
                    _check_code_scanning, _check_secondary_remote_sync, _check_merged_pr_tips]
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(_check_workflow, wf, pol) for wf, pol in POLICY.items()]
        futures += [pool.submit(fn) for fn in checks]
        for fut in futures:
            fut.result()  # propagate any exception — a crashed check must not pass silently

    _finish_server_mode()

    # DEDUPED. A workflow with a cron is classified twice — once on its latest run, once on its
    # latest SCHEDULED run — so one condition printed the same line twice, in the report AND in the
    # failure block. Two identical bullets read as two problems; the report only has to survive
    # being read on the day something real is in it.
    for n in sorted(dict.fromkeys(notes)):
        print(f"  · {n}")
    for w in sorted(dict.fromkeys(warns)):
        print(f"  ⚠ {w}")
    if fails:
        print("\n  ✗ CI health check FAILED — a CI gate on the default branch is red/absent:")
        for f in dict.fromkeys(fails):
            print(f"      • {f}")
        print("    Fix the gate, or — only if you are knowingly pushing the fix — set CI_HEALTH_SKIP=1 for "
              "THIS push. Never --no-verify (that drops every gate).")
        return 1
    print(f"  ✓ CI health: all {len(POLICY)} workflows on {BRANCH} green or expected-red.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
