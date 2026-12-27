"""A `until:` marker may not be older than the issue it names (#580).

THE RED HERE IS SYNTHETIC, AND THAT IS THE FINDING. All 23 markers this corpus has ever carried
are younger than their issue — the closest by 53 minutes (#473) and 3h12m (#463) — so there is no
commit to anchor this on the way `test_check_i18n_variant_siblings.py` anchors on `72704d5e`. A
test that can only be written against invented data is a test of a rule nobody has broken.

It is kept because the rule is real and costs one field on a `gh` call the gate already makes, and
because a guessed issue number expires the paragraph against the wrong defect. It is NOT kept as
evidence that #580's paragraph would have been caught: that one was marked three hours after a
correctly numbered issue and was simply false when written.

The gate's own `main()` runs here rather than a re-implementation of the comparison — the defect
class this repo keeps finding is a test that agrees with a copy of the logic instead of the logic.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def _gate():
    spec = importlib.util.spec_from_file_location(
        "check_help_provisional", REPO / "scripts" / "check_help_provisional.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


ISSUE_OPENED = "2026-08-21T12:00:00Z"


def _pin(module, monkeypatch: pytest.MonkeyPatch, marker: str) -> None:
    monkeypatch.setattr(sys, "argv", ["check_help_provisional.py"])
    monkeypatch.delenv("HELP_PROVISIONAL_SKIP", raising=False)
    monkeypatch.setattr(module, "provisional", lambda: [(999, "budgets-and-envelopes", 119, "Why")])
    # THREE fields, not two: `issue_facts` also returns the issue BODY since the second
    # condition landed (#478), and `main()` reads it. A stub one field short is how that change
    # first broke this file — with an IndexError, not a wrong verdict.
    monkeypatch.setattr(module, "issue_facts", lambda _n: ("OPEN", ISSUE_OPENED, ""))
    monkeypatch.setattr(module, "marker_added", lambda _p, _i: marker)


def test_a_marker_written_before_its_issue_fails(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    module = _gate()
    _pin(module, monkeypatch, marker="2026-08-21T11:00:00+00:00")  # an hour too early

    assert module.main() == 1
    err = capsys.readouterr().err
    assert "older than the issue it names" in err
    assert "#999" in err


def test_a_marker_written_after_its_issue_passes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture
) -> None:
    # THE HALF THAT KEEPS IT HONEST: one minute the right way round, so the assertion is about the
    # comparison rather than about the gate having any opinion at all.
    module = _gate()
    _pin(module, monkeypatch, marker="2026-08-21T12:01:00+00:00")

    assert module.main() == 0
    assert "older than the issue" not in capsys.readouterr().err


def test_the_two_sides_are_compared_in_the_same_zone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # git stamps the AUTHOR's offset and GitHub always sends `Z`. Every real marker in this corpus
    # is `+02:00`, so a naive string or a naive datetime compares 22:29 against 19:17 and calls a
    # marker three hours LATE three hours EARLY. That is the whole reason `_utc` exists.
    module = _gate()
    _pin(module, monkeypatch, marker="2026-08-21T13:30:00+02:00")  # = 11:30Z, genuinely early

    assert module.main() == 1, "an offset-carrying stamp was compared without normalising it"


def test_the_real_corpus_has_no_marker_older_than_its_issue() -> None:
    """Not a mock: the live files, git and GitHub. Red here means the docstring above is stale.

    IT SAYS WHEN IT MEASURED NOTHING. On CI `gh` is not authenticated (and until #705 the backend
    job checked out at depth 1), so every marker falls through unreadable — and a loop that
    checks nothing passes exactly like a loop that checked everything. It counts, and skips out
    loud at zero.
    """
    module = _gate()
    markers = module.provisional()
    if not markers:
        # ZERO IS THE GOAL STATE, not a failure. Every provisional paragraph has been retired,
        # which is what the marker is for; this test simply has nothing to measure and says so
        # rather than passing quietly or holding the build hostage to a paragraph existing.
        pytest.skip("the corpus carries no `until:` marker — nothing to date")

    checked = 0
    for issue, page, _line, _heading in markers:
        facts, when = module.issue_facts(issue), module.marker_added(page, issue)
        if not facts or not when:
            continue
        checked += 1
        assert module._utc(when) >= module._utc(facts[1]), f"#{issue} on {page}"

    if not checked:
        pytest.skip(
            f"none of the {len(markers)} marker(s) could be dated — no GitHub, or a shallow clone"
        )


# ── the second condition (#478) ────────────────────────────────────────────────────────────────
#
# NOT REACHED BY CI, AND THAT IS WHY THESE EXIST. `main()`'s second-condition block runs only when
# `branch_range()` finds a local `main` to compare against; the backend job has none to offer (a
# PR head carries `origin/main` only, and a push to `main` IS main — the full history fetched
# since #705 changes neither), so on CI it is skipped entirely and the whole path was invisible
# there. It broke the moment it landed — a stub returning two fields where the code now reads
# three — and nothing said so until a full local gate ran. These pin the pieces directly instead.
#
# The paths here are SYNTHETIC on purpose: what is under test is the resolver and the window, not
# which real file happens to sit where.


def _fake_git(changed: list[str], log: str = ""):
    def git(*args: str) -> str:
        if args and args[0] == "diff":
            return "\n".join(changed)
        if args and args[0] == "log":
            return log
        return ""

    return git


MARKERS = [(999, "budgets-and-envelopes", 119, "Why Spent can differ")]
APP_FILE = "frontend/src/components/dashboard/some-card.tsx"


def test_a_branch_that_changes_a_file_the_issue_names_demands_a_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module = _gate()
    monkeypatch.setattr(module, "git", _fake_git([APP_FILE]))

    hits = module.moved("A..B", MARKERS, {999: f"the fix is in `{APP_FILE}`"}, [APP_FILE])

    assert hits == [(999, "budgets-and-envelopes", 119, "Why Spent can differ", [APP_FILE], False)]


def test_opening_the_page_is_not_the_escape(monkeypatch: pytest.MonkeyPatch) -> None:
    # The narrower rule, and the measured case is why: in the pull request that prompted #478 the
    # partial fix, the page and the marker were ONE commit, and the prose was false on arrival.
    module = _gate()
    monkeypatch.setattr(
        module, "git", _fake_git([APP_FILE, "docs/help/budgets-and-envelopes.md"])
    )

    hits = module.moved("A..B", MARKERS, {999: f"the fix is in `{APP_FILE}`"}, [APP_FILE])

    assert hits and hits[0][5] is False, "the page appearing in the diff must not count as read"


def test_a_recorded_read_is_the_escape(monkeypatch: pytest.MonkeyPatch) -> None:
    module = _gate()
    monkeypatch.setattr(
        module, "git", _fake_git([APP_FILE], log="Help-reviewed: budgets-and-envelopes\n")
    )

    hits = module.moved("A..B", MARKERS, {999: f"the fix is in `{APP_FILE}`"}, [APP_FILE])

    assert hits and hits[0][5] is True


def test_a_tsx_path_resolves_by_suffix() -> None:
    """`ts` before `tsx` in the alternation stopped at a file tracked by nothing.

    It was a silent miss, not an error: one issue resolved fine and the one beside it resolved to
    nothing at all, which reads exactly like a working extractor.
    """
    module = _gate()
    body = "the label is drawn at `dashboard/some-card.tsx:103`"

    assert module.issue_paths(body, [APP_FILE]) == [APP_FILE]


def test_only_the_app_trees_count() -> None:
    # An issue cites its scripts, its hooks and its docs as context, and none of those change what
    # the app does — which is what the marked paragraph describes.
    module = _gate()
    body = "see `scripts/check_help_provisional.py` and `frontend/src/lib/x.test.tsx`"
    tree = ["scripts/check_help_provisional.py", "frontend/src/lib/x.test.tsx"]

    assert module.issue_paths(body, tree) == []
