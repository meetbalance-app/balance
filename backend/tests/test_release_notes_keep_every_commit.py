"""The release notes carry every commit except the dependency bumps (#1375).

This repo writes `area: sentence` subjects, and a two-word area is not a conventional type: with
`filter_unconventional = true` git-cliff 2.10.1 left 225 of the 1,064 non-bump commits out of the
notes (measured 24 September 2026). The owner decided the same day that the notes hold every commit
and that the automated `chore(deps)` bumps stay out.

A release text has a limit: since #1366 the body takes what fits from the top. Since #1990 nothing
is attached beside it, because the first tag's full notes were the whole history.
"""
from __future__ import annotations

import tomllib
from pathlib import Path

CLIFF = Path(__file__).resolve().parents[2] / "cliff.toml"
RELEASE = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "release.yml"


def _git() -> dict:
    return tomllib.loads(CLIFF.read_text(encoding="utf-8"))["git"]


def test_a_subject_that_is_not_a_conventional_type_is_kept() -> None:
    assert _git()["filter_unconventional"] is False
    assert _git()["filter_commits"] is False


def test_only_the_bumps_and_the_release_preparation_are_skipped() -> None:
    skipped = {p["message"] for p in _git()["commit_parsers"] if p.get("skip")}
    assert r"^chore\(deps.*\)" in skipped
    assert r"^chore\(release\): prepare for" in skipped
    assert skipped <= {r"^chore\(deps.*\)", r"^chore\(release\): prepare for", r"^chore\(pr\)", r"^chore\(pull\)"}


def test_every_kept_commit_has_a_group() -> None:
    parsers = _git()["commit_parsers"]
    assert parsers[-1] == {"message": ".*", "group": "<!-- 12 -->Other"}


def test_the_notes_of_the_tag_become_the_body_and_nothing_else() -> None:
    # git-cliff writes the tag's notes outside the workspace, the cap script makes the body of them,
    # and the body is the one notes file handed to the publishing job (#1366, #1990).
    text = RELEASE.read_text(encoding="utf-8")
    assert 'git-cliff --current --strip header -o "$RUNNER_TEMP/release-notes-generated.md"' in text
    assert 'python3 scripts/cap_release_notes.py "$RUNNER_TEMP/release-notes-generated.md" release-notes.md' in text
    handed = text.split("name: release-files", 1)[1].split("retention-days:", 1)[0]
    assert [name for name in handed.split() if "notes" in name] == ["release-notes.md"]


def test_each_commit_is_one_line_its_subject() -> None:
    # The whole message put each build's own report into v0.4.0's release text, 120 kB of it (#2161).
    body = tomllib.loads(CLIFF.read_text(encoding="utf-8"))["changelog"]["body"]
    assert 'commit.message | split(pat="\n") | first' in body
    assert "commit.message | upper_first" not in body
