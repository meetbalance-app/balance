"""The release body fits GitHub's limit, and it is all the notes a release carries (#1366, #1990).

The first tag has no tag before it, so git-cliff writes the whole history into its notes, over
1 MB against GitHub's 125,000 characters for a release text. The body keeps whole lines from the
top, where the in-app updater reads. A full notes file was attached beside it until #1990; the
tail now points at no file.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import cap_release_notes as notes  # noqa: E402 — scripts/ is on sys.path only from the line above

GITHUB_LIMIT = 125_000
# The first release's shape: one heading and a long run of entries, with characters of more than
# one byte (an em dash, a diaeresis, an arrow), so bytes and characters differ.
HISTORY = "### Other\n\n" + "".join(f"- import: change {i} — naïve → kept\n" for i in range(60_000))


def test_notes_that_fit_are_the_body_unchanged() -> None:
    text = "### Features\n\n- import: one change\n"
    assert notes.cap(text) == text


def test_a_whole_history_is_cut_under_the_limit() -> None:
    assert len(HISTORY) > 1_000_000
    body = notes.cap(HISTORY)
    assert len(body.encode("utf-8")) <= notes.LIMIT_BYTES < GITHUB_LIMIT
    assert body.endswith(notes.TAIL)
    # Nothing is attached beside the body since #1990, so the tail names no file to look for.
    assert ".md" not in notes.TAIL and "attached" not in notes.TAIL


def test_the_body_is_the_top_of_the_notes_in_whole_lines() -> None:
    kept = notes.cap(HISTORY).removesuffix(notes.TAIL)
    assert kept.startswith("### Other\n\n- import: change 0 — naïve → kept\n")
    assert HISTORY.startswith(kept)
    assert kept.endswith("\n")
    # As much as fits: the next whole line would have gone over.
    next_line = HISTORY[len(kept):].split("\n", 1)[0] + "\n"
    assert len((kept + next_line + notes.TAIL).encode("utf-8")) > notes.LIMIT_BYTES


def test_main_writes_the_body_and_leaves_the_full_notes(tmp_path: Path) -> None:
    full = tmp_path / "release-notes-full.md"
    body = tmp_path / "release-notes.md"
    full.write_text(HISTORY, encoding="utf-8")
    assert notes.main([str(full), str(body)]) == 0
    assert full.read_text(encoding="utf-8") == HISTORY
    assert body.read_text(encoding="utf-8") == notes.assemble(HISTORY)


# ── The hand-written notes go above the list (#1791) ───────────────────────────────────────────
#
# A release carried only the generated list of commits. `docs/releases/v<version>.md`, when it
# exists for the tag, is the text a reader meets first: above the heading and the list, and first in
# the 1000 characters the in-app updater shows.

RELEASE = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "release.yml"
INTRO = "Balance 0.3.0 is the first tagged release.\n\nNothing to do on a rolling install.\n"


def test_the_hand_written_notes_come_before_the_list() -> None:
    body = notes.assemble("### Features\n\n- import: one change\n", INTRO)
    assert body == (
        "Balance 0.3.0 is the first tagged release.\n\nNothing to do on a rolling install.\n\n"
        + notes.HEADING
        + "### Features\n\n- import: one change\n"
    )


def test_without_hand_written_notes_the_body_is_the_heading_and_the_list() -> None:
    text = "### Features\n\n- import: one change\n"
    assert notes.assemble(text) == notes.HEADING + text
    assert notes.assemble(text, "  \n") == notes.HEADING + text


def test_the_hand_written_notes_count_against_the_limit() -> None:
    body = notes.assemble(HISTORY, INTRO)
    assert body.startswith(INTRO.strip() + "\n\n" + notes.HEADING + "### Other\n")
    assert len(body.encode("utf-8")) <= notes.LIMIT_BYTES
    assert body.endswith(notes.TAIL)


def test_main_puts_the_file_for_the_tag_above_the_list(tmp_path: Path) -> None:
    full = tmp_path / "release-notes-full.md"
    body = tmp_path / "release-notes.md"
    full.write_text("### Features\n\n- import: one change\n", encoding="utf-8")
    (tmp_path / "v0.3.0.md").write_text(INTRO, encoding="utf-8")
    assert notes.main([str(full), str(body), str(tmp_path / "v0.3.0.md")]) == 0
    assert body.read_text(encoding="utf-8") == notes.assemble(full.read_text(encoding="utf-8"), INTRO)


def test_a_pre_release_reads_the_notes_of_the_release_it_rehearses(tmp_path: Path) -> None:
    # The pre-release tag is the dry run of the release (releases-and-versioning.md): it shows the
    # text the release will carry unless it has a file of its own.
    full = tmp_path / "release-notes-full.md"
    body = tmp_path / "release-notes.md"
    full.write_text("### Features\n\n- import: one change\n", encoding="utf-8")
    (tmp_path / "v0.3.0.md").write_text(INTRO, encoding="utf-8")
    assert notes.main([str(full), str(body), str(tmp_path / "v0.3.0-rc.1.md")]) == 0
    assert body.read_text(encoding="utf-8").startswith(INTRO.strip())

    (tmp_path / "v0.3.0-rc.1.md").write_text("The dry run.\n", encoding="utf-8")
    assert notes.main([str(full), str(body), str(tmp_path / "v0.3.0-rc.1.md")]) == 0
    assert body.read_text(encoding="utf-8").startswith("The dry run.\n\n" + notes.HEADING)


# ── And they are required (#2161) ──────────────────────────────────────────────────────────────
#
# v0.4.0 went out as the list alone: nothing asked for its file. A tag without notes, or with an
# empty file, is refused, in the release's first step and again where the body is written.


def test_main_refuses_a_tag_without_its_notes_and_writes_nothing(tmp_path: Path) -> None:
    full = tmp_path / "release-notes-full.md"
    body = tmp_path / "release-notes.md"
    full.write_text("### Features\n\n- import: one change\n", encoding="utf-8")
    assert notes.main([str(full), str(body), str(tmp_path / "v9.9.9.md")]) == 1
    assert not body.exists()

    (tmp_path / "v9.9.9.md").write_text("  \n", encoding="utf-8")
    assert notes.main([str(full), str(body), str(tmp_path / "v9.9.9.md")]) == 1
    assert not body.exists()


def test_check_finds_the_notes_of_the_tag_or_of_the_release_it_rehearses(tmp_path: Path) -> None:
    tag = str(tmp_path / "v0.3.0.md")
    rehearsal = str(tmp_path / "v0.3.0-rc.1.md")
    assert notes.main(["--check", tag]) == 1
    assert notes.main(["--check", rehearsal]) == 1

    (tmp_path / "v0.3.0.md").write_text("", encoding="utf-8")
    assert notes.main(["--check", tag]) == 1, "an empty file is no notes"

    (tmp_path / "v0.3.0.md").write_text(INTRO, encoding="utf-8")
    assert notes.main(["--check", tag]) == 0
    assert notes.main(["--check", rehearsal]) == 0


def test_the_release_refuses_a_tag_without_notes_before_it_builds() -> None:
    text = RELEASE.read_text(encoding="utf-8")
    bundle = text.split("\n  bundle:\n", 1)[1].split("\n  verify-bundle:\n", 1)[0]
    check = 'run: python3 scripts/cap_release_notes.py --check "docs/releases/${RELEASE_TAG}.md"'
    assert check in bundle
    assert bundle.index(check) < bundle.index("npm ci"), "refused before anything is built"


def test_make_release_refuses_a_tag_without_notes_before_it_tags() -> None:
    target = (RELEASE.parents[2] / "Makefile").read_text(encoding="utf-8").split("\nrelease:", 1)[1]
    check = "python3 scripts/cap_release_notes.py --check docs/releases/v$(V).md"
    assert check in target
    assert target.index(check) < target.index("git tag v$(V)")


def test_the_release_reads_the_file_named_after_its_tag() -> None:
    text = RELEASE.read_text(encoding="utf-8")
    assert (
        'python3 scripts/cap_release_notes.py "$RUNNER_TEMP/release-notes-generated.md" '
        'release-notes.md "docs/releases/${RELEASE_TAG}.md"'
    ) in text
    # The heading comes from the script now, under the hand-written notes; the body must not say it
    # a second time above them.
    body = text.split("body: |", 1)[1].split("files: |", 1)[0]
    assert "What's changed" not in body
    assert body.lstrip().startswith("${{ steps.release_notes.outputs.notes }}")


def test_the_first_release_has_its_notes() -> None:
    from app.core.version import APP_VERSION

    draft = Path(__file__).resolve().parents[2] / "docs" / "releases" / f"v{APP_VERSION}.md"
    assert draft.read_text(encoding="utf-8").strip()
