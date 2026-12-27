"""#1320 — a healthy update tags the commit it deployed, and a tag it cannot write changes nothing.

The owner's yes of 28 September 2026: `apply_update.sh` calls `scripts/tag_deployed_main.py` after the
smoke check passed, through the venv's python and without `--push`, so each deployed `main` gets its
local `deploy-<UTC>-<sha>` tag — the anchor a later contraction migration can check an install has
passed. These run the REAL end of apply_update.sh (from the smoke step through its `fi`), with its own
`set` line, status writer and ERR trap, in a sandbox git tree, through the harness of
`test_update_recovers_inside_a_function.py`.
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

from tests.test_update_recovers_inside_a_function import SMOKE_STEP, _git, _run, _tree
from tests.test_update_stops_on_a_branch import REPO_ROOT, _block

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")

TAG_SCRIPT = REPO_ROOT / "scripts" / "tag_deployed_main.py"


def _healthy_tree(tmp_path: Path, *, venv: bool = True, tag_script: str | None = None) -> tuple[Path, str, str]:
    """A tree whose update passes the smoke check, with the tag script (the real one, or `tag_script`)
    and, when `venv`, a venv python beside it."""
    tree, before, after = _tree(tmp_path, "the-new-version")
    (tree / "scripts").mkdir()
    (tree / "scripts" / "smoke_check.sh").write_text("exit 0\n", encoding="utf-8")
    target = tree / "scripts" / "tag_deployed_main.py"
    if tag_script is None:
        shutil.copy(TAG_SCRIPT, target)
    else:
        target.write_text(tag_script, encoding="utf-8")
    if venv:
        (tree / "backend" / ".venv" / "bin").mkdir(parents=True)
        (tree / "backend" / ".venv" / "bin" / "python").symlink_to(sys.executable)
    return tree, before, after


def _status(tree: Path) -> dict[str, str]:
    return json.loads((tree / "backend" / "data" / "update_status.json").read_text(encoding="utf-8"))


def test_a_healthy_update_tags_the_commit_it_deployed(tmp_path: Path) -> None:
    tree, before, after = _healthy_tree(tmp_path)

    proc, _ = _run(tmp_path, tree, before, _block(SMOKE_STEP, "fi"))

    assert proc.returncode == 0, proc.stderr
    assert "[update] Done — healthy." in proc.stdout
    tags = _git("tag", "--points-at", after, cwd=tree).split()
    assert len(tags) == 1 and tags[0].startswith("deploy-"), tags
    assert tags[0].endswith(_git("rev-parse", "--short", after, cwd=tree))
    assert _status(tree)["status"] == "ok"


def test_a_tag_it_cannot_write_is_said_and_the_update_stays_healthy(tmp_path: Path) -> None:
    tree, before, after = _healthy_tree(tmp_path, tag_script="raise SystemExit(1)\n")

    proc, _ = _run(tmp_path, tree, before, _block(SMOKE_STEP, "fi"))

    assert proc.returncode == 0, proc.stderr
    assert "REACHED-THE-END" in proc.stdout
    assert "could not tag this deploy (#1320)" in proc.stderr
    assert "❌ Update FAILED" not in proc.stdout, "a failed tag rolls nothing back"
    assert _git("rev-parse", "HEAD", cwd=tree) == after
    assert _status(tree)["status"] == "ok"


def test_without_a_venv_there_is_no_tag_and_nothing_to_say(tmp_path: Path) -> None:
    """The brake's own rule for a tree it cannot run in: skip, and say nothing that reads as a fault."""
    tree, before, after = _healthy_tree(tmp_path, venv=False)

    proc, _ = _run(tmp_path, tree, before, _block(SMOKE_STEP, "fi"))

    assert proc.returncode == 0, proc.stderr
    assert _git("tag", "--points-at", after, cwd=tree) == ""
    assert "could not tag" not in proc.stderr
