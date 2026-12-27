"""The daily net: a merge that named an open issue and left it open gets one comment; a merge
that changed a file an open issue names gets a report line and nothing more.

THE TWO CASES OF 4 SEPTEMBER 2026, as fixtures:

  * #754 via #758 — the pull request NAMED #754 in its body and commits, wrote "keeps its own
    record" on the `none` line, repaired it, and the issue stayed open. The number is the thread:
    one comment on #754, once.
  * #730 via #797 — the pull request never mentioned #730. It changed
    `report-subscriptions-panel.tsx`, which the issue names; that is the only thread there was,
    and it is a report line, not a comment: a file is a weaker signal than a number.

And the sweep is never red: `main()` returns 0 with findings on the table.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "check_merged_unclosed.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_merged_unclosed", SCRIPT)
    assert spec and spec.loader, f"cannot load {SCRIPT}"
    module = importlib.util.module_from_spec(spec)
    # Registered BEFORE it runs: the script's dataclasses resolve their (string) annotations
    # through `sys.modules[cls.__module__]`, and an unregistered module answers None there.
    sys.modules["check_merged_unclosed"] = module
    spec.loader.exec_module(module)
    return module


PR_758 = {
    "number": 758,
    "sha": "ea629cf5",
    "body": "Closes: none — #752 is the measurement this builds on; #754 (Geldstroom) and #756 each keep their own record.",
    "commits": [
        "preferences: a choice belongs to the reader, not to the browser (#758)",
        "i18n: the money-flow card says what it reads (#754)",
    ],
    "added_lines": ['"readingCrossed": "daar waren je inkomsten op"'],
    "files": ["frontend/src/lib/i18n/messages/nl.json"],
}

PR_797 = {
    "number": 797,
    "sha": "a7ae680e",
    "body": "Closes nothing — #789 stays open for the other blocks.",
    "commits": ["reports(builder): each action gets what her regels.json gives it (#789)"],
    "added_lines": ["    mergeKey: \"block-deleted\","],
    "files": [
        "frontend/src/components/reports/builder/report-builder-studio.tsx",
        "frontend/src/components/reports/builder/report-subscriptions-panel.tsx",
    ],
}

ISSUE_754 = {"number": 754, "state": "open", "body": "Geldstroom schreef een tekort toe aan spaargeld.", "comments": []}
ISSUE_756 = {"number": 756, "state": "open", "body": "Vertalingen nemen de verkeerde betekenis.", "comments": []}
ISSUE_752 = {"number": 752, "state": "open", "body": "Voorkeuren.", "comments": []}
ISSUE_730 = {
    "number": 730,
    "state": "open",
    "body": "Een blok verwijderen is één klik. Gemeten in `report-subscriptions-panel.tsx`: geen weg terug.",
    "comments": [],
}
ISSUE_789 = {"number": 789, "state": "open", "body": "De bouwer tegen haar register.", "comments": []}


def _run(m: ModuleType, prs: list[dict], issues: list[dict]):
    found = m.findings([m.MergedPR(**p) for p in prs], [m.Issue(**i) for i in issues])
    posted: list[tuple[int, str]] = []
    text = m.report(found, "2026-09-03", lambda issue, body: posted.append((issue, body)))
    return found, posted, text


def test_an_issue_named_by_a_merge_and_left_open_gets_one_comment() -> None:
    m = _load()
    found, posted, text = _run(m, [PR_758], [ISSUE_752, ISSUE_754, ISSUE_756])
    named = sorted(f.issue for f in found if f.kind == "named")
    assert named == [752, 754, 756]
    assert sorted(issue for issue, _ in posted) == [752, 754, 756]
    body = dict(posted)[754]
    assert "ea629cf5" in body and "#758" in body and m.MARKER.format(sha="ea629cf5") in body
    assert "3 open issue(s) named by a merge" in text and "3 commented now" in text


def test_the_comment_is_posted_once() -> None:
    m = _load()
    already = {**ISSUE_754, "comments": [m.comment_text(758, "ea629cf5")]}
    found, posted, text = _run(m, [PR_758], [already])
    assert [f.already for f in found if f.issue == 754] == [True]
    assert posted == []
    assert "0 commented now, 1 commented on an earlier run" in text


def test_a_refs_open_line_on_the_pull_request_silences_the_comment() -> None:
    m = _load()
    pr = {**PR_758, "body": PR_758["body"] + "\nRefs (open): #754 — the denominator stays #764's decision\n"}
    found, posted, _ = _run(m, [pr], [ISSUE_754])
    assert [f for f in found if f.issue == 754] == []
    assert posted == []


def test_a_closed_issue_is_not_a_finding() -> None:
    m = _load()
    found, posted, _ = _run(m, [PR_758], [{**ISSUE_754, "state": "closed"}])
    assert found == [] and posted == []


def test_a_file_the_merge_changed_is_a_report_line_and_no_comment() -> None:
    """#730 via #797: no number anywhere, one file in common."""
    m = _load()
    found, posted, text = _run(m, [PR_797], [ISSUE_730, ISSUE_789])
    by_kind = {(f.issue, f.kind) for f in found}
    assert (730, "file") in by_kind
    assert (730, "named") not in by_kind
    assert [issue for issue, _ in posted] == [789], "a file overlap posts nothing; only the named #789 gets a comment"
    assert "#730 names frontend/src/components/reports/builder/report-subscriptions-panel.tsx" in text
    assert "changed by #797" in text
    # #789 is named and open, and #797's body carries no Refs (open) line for it → a comment.
    assert (789, "named") in by_kind


def test_the_sweep_is_never_red(tmp_path: Path) -> None:
    m = _load()
    fixture = tmp_path / "cases.json"
    fixture.write_text(
        json.dumps({"since": "2026-09-03", "prs": [PR_758, PR_797], "issues": [ISSUE_754, ISSUE_730, ISSUE_789]}),
        encoding="utf-8",
    )
    argv = sys.argv
    sys.argv = ["check_merged_unclosed.py", "--fixture", str(fixture), "--dry-run"]
    try:
        assert m.main() == 0
    finally:
        sys.argv = argv


# Numbers built at runtime, so the lines this test adds name no real issue to the pull-request check.
PR_NUMBER, ISSUE = 1522, 77


def _github_with_a_pull_request_of(files: int):
    """`gh` as GitHub answers it for one merged pull request of `files` files: `pr view` lists the
    first 100, `pr diff` is refused above 300, and `pulls/{n}/files` pages through every one."""
    names = [f"docs/page-{i:03}.md" for i in range(1, files + 1)]

    def run(cmd, **_kwargs):
        args = [a for a in cmd[1:] if a not in ("--repo", "meetbalance-app/balance")]
        out = ""
        if args[:2] == ["pr", "list"]:
            out = json.dumps([{"number": PR_NUMBER, "body": "The night series.", "mergeCommit": {"oid": "5957a24dd000"}}])
        elif args[:2] == ["pr", "view"]:
            fields = args[args.index("--json") + 1].split(",")
            view = {"commits": [{"messageHeadline": "docs: the night series", "messageBody": ""}]}
            if "files" in fields:
                view["files"] = [{"path": name} for name in names[:100]]
            out = json.dumps(view)
        elif args[:2] == ["pr", "diff"] and files > 300:
            return subprocess.CompletedProcess(cmd, 1, "", "HTTP 406: the diff exceeded the maximum number of files (300)")
        elif args[:1] == ["api"] and "/files" in args[1]:
            # The last file names the issue in a line it adds.
            added = dict.fromkeys(names, "text") | {names[-1]: f"see #{ISSUE}"}
            out = "\n".join(json.dumps([name, f"@@ -0,0 +1 @@\n+{added[name]}"]) for name in names)
        elif args[:2] == ["issue", "list"]:
            out = json.dumps([{"number": ISSUE, "body": "A page."}])
        elif args[:2] == ["issue", "view"]:
            out = json.dumps({"comments": []})
        return subprocess.CompletedProcess(cmd, 0, out, "")

    return run


def test_the_sweep_reads_every_file_of_a_pull_request_of_301(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """#1594: `gh pr diff` is refused above 300 files and the sweep crashed on a merge of 318,
    reading nothing that day; `gh pr view` stopped at 100 files besides."""
    m = _load()
    monkeypatch.setattr(m.subprocess, "run", _github_with_a_pull_request_of(301))
    monkeypatch.setattr(sys, "argv", ["check_merged_unclosed.py", "--since-days", "1", "--dry-run"])
    assert m.main() == 0
    out = capsys.readouterr().out
    assert f"#{ISSUE} named by #{PR_NUMBER}" in out, "the number in the 301st file's added line was read"
    [pr] = m.live_prs("2026-09-25")
    assert len(pr.files) == 301


def test_a_server_error_is_asked_again_and_another_failure_is_not(monkeypatch: pytest.MonkeyPatch) -> None:
    """One HTTP 500 on a heavy day's diff turned the nightly sweep red; it is asked again. A refusal
    that is not the server's (a 404, a 406) still fails at once, and a 500 that lasts still fails."""
    m = _load()
    monkeypatch.setattr(m.time, "sleep", lambda _s: None)
    github = _github_with_a_pull_request_of(3)
    calls: list[int] = []

    def flaky(answers: list[str]):
        def run(cmd, **kwargs):
            if cmd[:2] == ["gh", "api"]:
                calls.append(1)
                if answers:
                    return subprocess.CompletedProcess(cmd, 1, "", answers.pop(0))
            return github(cmd, **kwargs)
        return run

    busy = "gh: Server Error: Sorry, this diff is temporarily unavailable due to heavy server load. (HTTP 500)"
    monkeypatch.setattr(m.subprocess, "run", flaky([busy]))
    names, _ = m.pr_files(PR_NUMBER)
    assert len(names) == 3 and len(calls) == 2

    calls.clear()
    monkeypatch.setattr(m.subprocess, "run", flaky(["gh: Not Found (HTTP 404)"]))
    with pytest.raises(RuntimeError, match="HTTP 404"):
        m.pr_files(PR_NUMBER)
    assert len(calls) == 1

    calls.clear()
    monkeypatch.setattr(m.subprocess, "run", flaky([busy] * m.GH_TRIES))
    with pytest.raises(RuntimeError, match="HTTP 500"):
        m.pr_files(PR_NUMBER)
    assert len(calls) == m.GH_TRIES


def test_the_instrument_reads_names_from_all_three_places() -> None:
    """Body, commits and added lines each carry a number on their own; the union is what counts."""
    m = _load()
    pr = m.MergedPR(1, "0000000", "Closes: none — see body #11", ["commit (#12)"], ["// #13"], [])
    found = m.findings([pr], [m.Issue(n, "open") for n in (11, 12, 13)])
    assert sorted(f.issue for f in found) == [11, 12, 13]
