"""A pull request answers for every open issue it touches, not only for the ones it closes.

THE CASE THAT BUILT THIS (4 September 2026). PR #758 named #754 and #756 in its body and in its
commits, wrote `Closes: none — … #754 (Geldstroom) and #756 (ambiguous words) each keep their own
record`, repaired both, and both stayed open for five days — until a night-loop task set out to fix
#756 again and an audit of the whole open list found #754. The old check accepted that body: a
`none` with a reason was the end of the question. The new half asks the question per issue the
PR names: closed on the Closes line, or explained on its own `Refs (open): #N — <reason>` line, or
refused.

The fixtures below are #758's real body and commit subjects, trimmed to the lines that matter.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[2]
CHECK_SCRIPT = REPO_ROOT / "scripts" / "check_pr_closes_line.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_pr_closes_line_touched", CHECK_SCRIPT)
    assert spec and spec.loader, f"cannot load {CHECK_SCRIPT}"
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


#: PR #758 as it was merged: a `none` line whose reason names the two issues it repaired.
BODY_758 = """## What & why

Preferences move to the server; along the way the money-flow sentences stop naming savings and
four ambiguous translations are corrected.

Closes: none — #752 is the measurement this builds on and stays open until the owner closes it himself; #754 (Geldstroom) and #756 (ambiguous words) each keep their own record.
"""

COMMITS_758 = [
    "preferences: a choice belongs to the reader, not to the browser (#758)",
    "i18n: the money-flow card says what it reads, not what it never consulted (#754)\n\nThe three sentences no longer name savings.",
    "i18n: a bill is a recurring charge, never a draft law (#756)",
    "deploy: the update path survives the flip to public (#755)",
]

STATES = {752: "open", 754: "open", 755: "open", 756: "open", 758: None}


def _state(n: int) -> str | None:
    return STATES.get(n)


def test_the_body_that_left_two_repaired_issues_open_is_refused() -> None:
    m = _load()
    code, message = m.check_touched(BODY_758, COMMITS_758, [], _state)
    assert code == 1
    for issue in ("#752", "#754", "#755", "#756"):
        assert issue in message, message
    assert "Refs (open): #752" in message


def test_the_old_half_still_accepts_that_body_on_its_own() -> None:
    """The premise: the refusal above comes from the new half, not from a body the old check
    would have refused anyway."""
    m = _load()
    code, _ = m.check(BODY_758)
    assert code == 0


def test_a_reason_per_issue_clears_it() -> None:
    m = _load()
    body = BODY_758 + (
        "\nRefs (open): #752 — the measurement this builds on; the owner closes it himself\n"
        "Refs (open): #754 — the card's denominator is still #764's decision\n"
        "Refs (open): #755 — the update path is a STOP area and travels as its own patch\n"
        "Refs (open): #756 — the gate over the ambiguous words is not written yet\n"
    )
    code, message = m.check_touched(body, COMMITS_758, [], _state)
    assert code == 0, message
    assert "explains 4" in message


def test_closing_an_issue_clears_it_too() -> None:
    m = _load()
    body = BODY_758.replace("Closes: none — #752", "Closes: #754, closes #756\n\nRefs (open): #752 — #752")
    body += "\nRefs (open): #755 — the update path is a STOP area and travels as its own patch\n"
    code, message = m.check_touched(body, COMMITS_758, [], _state)
    assert code == 0, message
    assert "closes 2" in message


def test_a_closed_issue_may_be_cited_freely() -> None:
    m = _load()
    states = {**STATES, 754: "closed", 755: "closed", 756: "closed", 752: "closed"}
    code, message = m.check_touched(BODY_758, COMMITS_758, [], states.get)
    assert code == 0, message


def test_a_number_that_is_no_issue_is_ignored() -> None:
    """A pull request number, a colour, a heading: `issue_state` answers None and nothing is
    asked about it."""
    m = _load()
    body = "Closes: none — colours and headings only\n"
    added = ['  color: "#123456";', "# 1 heading", "see #758 for the preferences move"]
    code, message = m.check_touched(body, [], added, _state)
    assert code == 0, message


def test_an_issue_named_only_in_an_added_line_counts() -> None:
    """The diff is one of the three places a PR names an issue: `# see #754` in a new comment is
    the PR saying what it is about."""
    m = _load()
    body = "Closes: none — a comment in the code names the issue this settles\n"
    code, message = m.check_touched(body, [], ["  // the denominator question of #754"], _state)
    assert code == 1
    assert "#754" in message


def test_a_refs_open_line_without_a_reason_is_refused() -> None:
    m = _load()
    body = BODY_758 + "\nRefs (open): #754\n"
    code, message = m.check_touched(body, COMMITS_758, [], _state)
    assert code == 1
    assert "without an issue or without a reason" in message


def test_the_instrument_finds_the_references() -> None:
    """Without this, every green above could be a `references` that reads nothing."""
    m = _load()
    assert m.references(BODY_758, *COMMITS_758) == {752, 754, 755, 756, 758}
    assert m.closing_targets("Closes: #754, closes #756\nCloses: none — x") == {754, 756}
    explained, malformed = m.refs_open("Refs (open): #754 — a reason long enough\nRefs (open): #9\n")
    assert explained == {754: "a reason long enough"}
    assert malformed == ["Refs (open): #9"]


def test_main_runs_the_second_half_from_files(tmp_path: Path) -> None:
    """The CI wiring: body, commits, diff and issue states from files, one exit code."""
    m = _load()
    body = tmp_path / "body.md"
    body.write_text(BODY_758, encoding="utf-8")
    commits = tmp_path / "commits.txt"
    commits.write_text("\n\n".join(COMMITS_758), encoding="utf-8")
    diff = tmp_path / "pr.diff"
    diff.write_text("--- a/x\n+++ b/x\n+ a line\n", encoding="utf-8")
    states = tmp_path / "states.json"
    states.write_text('{"752": "open", "754": "open", "755": "open", "756": "open"}', encoding="utf-8")
    argv = sys.argv
    sys.argv = [
        "check_pr_closes_line.py", "--body-file", str(body), "--commits-file", str(commits),
        "--diff-file", str(diff), "--issue-states-file", str(states), "--author", "mfrelink",
    ]
    try:
        assert m.main() == 1
        states.write_text('{"752": "closed", "754": "closed", "755": "closed", "756": "closed"}', encoding="utf-8")
        assert m.main() == 0
    finally:
        sys.argv = argv


# ── The ORACLE itself, which nothing measured until 9 September 2026 ───────────────────────────
#
# `test_a_number_that_is_no_issue_is_ignored` above hands `check_touched` a stub that answers None
# for a pull request number, and asserts the caller does the right thing with it. That is the
# CONTRACT, and it was kept. What no test asked was whether the real `live_issue_state` honours it
# — and it did not: issues and pull requests share one numbering space, so `gh issue view <PR>`
# succeeds and reports `"state": "OPEN"`. Every pull request that wrote its own number down was
# then told to close itself. The two cases below measure the oracle, not its caller.


def _stub_gh(module: ModuleType, payload: str, code: int = 0, err: str = "") -> None:
    module._gh = lambda _args: (code, payload, err)


def test_the_oracle_calls_a_pull_request_number_no_issue() -> None:
    m = _load()
    _stub_gh(m, '{"number":951,"state":"OPEN","url":"https://github.com/o/r/pull/951"}')

    assert m.live_issue_state(951) is None


def test_the_oracle_still_reads_a_real_issue() -> None:
    m = _load()
    _stub_gh(m, '{"number":754,"state":"OPEN","url":"https://github.com/o/r/issues/754"}')

    assert m.live_issue_state(754) == "open"


def test_the_oracle_reads_a_closed_issue_as_closed() -> None:
    m = _load()
    _stub_gh(m, '{"number":740,"state":"CLOSED","url":"https://github.com/o/r/issues/740"}')

    assert m.live_issue_state(740) == "closed"


def test_the_oracle_asks_for_the_url_at_all() -> None:
    """The distinction is only available if the call requests it — a `--json state,number` asks
    GitHub for exactly the two fields that cannot tell the two kinds apart."""
    m = _load()
    seen: list[list[str]] = []

    def _record(args: list[str]) -> tuple[int, str, str]:
        seen.append(args)
        return 0, '{"number":1,"state":"OPEN","url":"https://github.com/o/r/issues/1"}', ""

    m._gh = _record
    m.live_issue_state(1)

    assert seen, "the oracle must actually ask GitHub"
    assert "url" in seen[0][-1], f"the json field list has no url: {seen[0]}"


def test_a_number_that_is_nothing_at_all_is_no_issue() -> None:
    m = _load()
    _stub_gh(m, "", code=1, err="GraphQL: Could not resolve to an issue or pull request with the number of 123456.")

    assert m.live_issue_state(123456) is None


# ── #1995: a state gh could not read is no answer, and a keyword closes only the reference after it ──


def test_a_state_gh_could_not_read_is_not_no_issue() -> None:
    """It read as "not an issue", so a run whose gh failed (a 502, no token, a timeout) passed every
    open issue it could not look up."""
    m = _load()
    _stub_gh(m, "", code=1, err="HTTP 502: Bad Gateway")

    assert m.live_issue_state(754) == "unreadable"


def test_a_pull_request_naming_an_issue_whose_state_is_unreadable_is_refused() -> None:
    m = _load()
    states = {754: "unreadable"}

    code, message = m.check_touched("Closes: none — groundwork only", ["Fix (#754)"], [], states.get)

    assert code == 1
    assert "#754" in message and "could not be read" in message


def test_a_keyword_before_prose_closes_nothing() -> None:
    """`Closes: #495, #465 — fixes the totals` carried two keywords for two issues, and GitHub closed
    one: the second keyword stands before words, not before a reference."""
    m = _load()

    code, message = m.check("Closes: #495, #465 — fixes the totals\n")

    assert code == 1
    assert "1 of them follow a closing keyword" in message
    assert m.check("Closes: #495, closes #465 — fixes the totals\n")[0] == 0
