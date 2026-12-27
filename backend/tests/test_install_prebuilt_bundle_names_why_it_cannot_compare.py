"""--match-tree names why it cannot read the tree's repository, instead of blaming the bundle (#2261).

`scripts/install_prebuilt_bundle.sh --match-tree` copies the tree's .git/HEAD and refs into a
repository of its own and diffs there (#2233). Where .git is a file (a worktree's, a submodule's) or
keeps its refs in a reftable there is nothing to copy, and the helper refused saying the bundle was
not built from this tree (item 2). A FIFO named HEAD was copied as a FIFO and held the diff up, and
an alternates file sent it to another object store (item 4). Each is now measured before the copy,
and the refusal names it; the bundle is not served.

These run the REAL helper on the sandbox tree of test_install_prebuilt_bundle_match_tree.py, with a
bundle built from the commit the tree is on, so only what the repository holds can refuse it. Each
run is killed whole when it overruns its bound.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
from pathlib import Path

import pytest

from tests.test_install_prebuilt_bundle_match_tree import _git, frontend_bundle, make_tree

pytestmark = pytest.mark.skipif(
    any(shutil.which(tool) is None for tool in ("git", "tar", "sha256sum")),
    reason="needs git, tar and sha256sum",
)
CANNOT = "--match-tree cannot read which commit this tree is on: "
BLAMES_THE_BUNDLE = "is not the one this bundle was built from"
BOUND = 30


def _helper(tmp_path: Path, tree: Path, bundle: Path) -> tuple[int, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update({"GIT_CONFIG_GLOBAL": "/dev/null", "BALANCE_SERVICE_USER": "no-such-user-2261"})
    proc = subprocess.Popen(
        ["bash", str(tree / "scripts" / "install_prebuilt_bundle.sh"), "--file", str(bundle), "--match-tree"],
        cwd=tmp_path, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
    )
    try:
        out, err = proc.communicate(timeout=BOUND)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        return -1, "overran its bound"
    return proc.returncode, out + err


def _bundle_of(tmp_path: Path, commit: str) -> Path:
    return frontend_bundle(tmp_path / "artefacts", "balance-frontend-0.3.9.tar.gz", commit, "this")


def _refused_for(tmp_path: Path, tree: Path, commit: str, cause: str) -> None:
    code, said = _helper(tmp_path, tree, _bundle_of(tmp_path, commit))
    assert code == 1, said
    assert CANNOT + cause in said
    assert BLAMES_THE_BUNDLE not in said
    assert not (tree / "frontend" / ".next" / "standalone").exists()


def test_a_tree_whose_git_is_a_file_is_named_not_the_bundle(tmp_path: Path) -> None:
    """A worktree: its .git is a file that names the repository it belongs to."""
    tree, _, after = make_tree(tmp_path)
    worktree = tmp_path / "worktree"
    _git("worktree", "add", "-q", str(worktree), after, cwd=tree)

    _refused_for(tmp_path, worktree, after, "its .git is a file that names a repository elsewhere")


def test_a_repository_on_reftable_is_named_not_the_bundle(tmp_path: Path) -> None:
    tree, _, after = make_tree(tmp_path)
    shutil.rmtree(tree / ".git" / "logs")  # git 2.47 does not move reflogs to reftable
    migrated = subprocess.run(["git", "refs", "migrate", "--ref-format=reftable"], cwd=tree, capture_output=True, text=True,
                              env={**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null"})
    if migrated.returncode != 0:
        pytest.skip(f"this git cannot move a repository to reftable: {migrated.stderr.strip()}")

    _refused_for(tmp_path, tree, after, "its repository keeps its refs in a reftable")


def test_a_fifo_head_is_refused_within_its_bound(tmp_path: Path) -> None:
    tree, _, after = make_tree(tmp_path)
    (tree / ".git" / "HEAD").unlink()
    os.mkfifo(tree / ".git" / "HEAD")

    _refused_for(tmp_path, tree, after, ".git/HEAD is neither a file nor a folder")


def test_an_alternate_object_store_is_refused(tmp_path: Path) -> None:
    """The diff borrowed the tree's objects, and with them whatever store its alternates named."""
    tree, _, after = make_tree(tmp_path)
    (tmp_path / "other-objects").mkdir()
    (tree / ".git" / "objects" / "info").mkdir(exist_ok=True)
    (tree / ".git" / "objects" / "info" / "alternates").write_text(f"{tmp_path / 'other-objects'}\n", encoding="utf-8")

    _refused_for(tmp_path, tree, after, "its repository borrows objects from another store")
