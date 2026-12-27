"""The prebuilt bundle's tree check runs nothing the tree's git configuration names (#2233, item 1).

`scripts/install_prebuilt_bundle.sh --match-tree` compared the bundle's commit with HEAD through
`git -C <tree> diff`, and install.sh runs the helper as root in a tree whose `.git` the service user
wrote. Git runs what a repository's configuration names: on a diff of two commits, a promisor remote
it fetches a missing object from runs its transport (an `ext::` command) as root. The diff now runs
in an empty repository of the helper's own, which borrows the tree's objects and copies its refs.

These run the REAL helper on a sandbox tree (test_install_prebuilt_bundle_match_tree.py's), whose
`.git/config` names a planted command as `core.fsmonitor`, `diff.external`, a diff driver's command
and textconv (`.git/info/attributes` gives every path that driver) and the transport of a promisor
remote: the command writes a marker, and the verdict is the one the plain diff gives.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_install_prebuilt_bundle_match_tree import (
    _git,
    frontend_bundle,
    landing_bundle,
    make_tree,
)

pytestmark = pytest.mark.skipif(
    any(shutil.which(tool) is None for tool in ("git", "tar", "sha256sum")),
    reason="needs git, tar and sha256sum",
)
REFUSED = "this tree's {component} is not the one this bundle was built from"
# A commit this tree's repository does not hold: a bundle packed from another clone's frontend.
ELSEWHERE = "1234567890abcdef1234567890abcdef12345678"


def _plant(tree: Path, tmp_path: Path) -> Path:
    """The tree's git configuration names a command that writes a marker; returns the marker."""
    marker = tmp_path / "planted-ran"
    planted = tmp_path / "planted.sh"
    planted.write_text(f'#!/bin/sh\necho "$0 $*" >> "{marker}"\nexit 0\n', encoding="utf-8")
    planted.chmod(0o755)
    for key, value in (
        ("core.fsmonitor", str(planted)),
        ("diff.external", str(planted)),
        ("diff.planted.command", str(planted)),
        ("diff.planted.textconv", str(planted)),
        # A partial clone whose promisor remote runs the planted command as its transport.
        ("core.repositoryformatversion", "1"),
        ("extensions.partialClone", "origin"),
        ("remote.origin.url", f"ext::{planted} %S"),
        ("remote.origin.promisor", "true"),
        ("protocol.ext.allow", "always"),
    ):
        _git("config", key, value, cwd=tree)
    (tree / ".git" / "info").mkdir(exist_ok=True)
    (tree / ".git" / "info" / "attributes").write_text("* diff=planted\n", encoding="utf-8")
    return marker


def _helper(tmp_path: Path, tree: Path, bundle: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    # A user that does not exist, so the helper skips its chown.
    env.update({"GIT_CONFIG_GLOBAL": "/dev/null", "BALANCE_SERVICE_USER": "no-such-user-2233"})
    return subprocess.run(
        ["bash", str(tree / "scripts" / "install_prebuilt_bundle.sh"), "--file", str(bundle), "--match-tree", *extra],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120,
    )


def _ran(marker: Path) -> str:
    return marker.read_text(encoding="utf-8") if marker.exists() else ""


def test_a_bundle_built_from_a_commit_the_tree_lacks_is_refused_without_fetching_it(tmp_path: Path) -> None:
    """The issue's proof: the missing commit sent the diff to the promisor remote, whose transport
    ran the planted command. Now nothing runs, and the bundle is refused as before."""
    tree, _, _ = make_tree(tmp_path)
    marker = _plant(tree, tmp_path)
    bundle = frontend_bundle(tmp_path / "artefacts", "balance-frontend-0.3.9.tar.gz", ELSEWHERE, "elsewhere")

    proc = _helper(tmp_path, tree, bundle)

    assert _ran(marker) == "", f"the tree's git configuration ran a command: {_ran(marker)}"
    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert REFUSED.format(component="frontend") in proc.stderr
    assert not (tree / "frontend" / ".next" / "standalone").exists()


@pytest.mark.parametrize("built", ["this", "another"])
def test_the_verdict_is_the_plain_diffs_and_nothing_the_configuration_names_runs(tmp_path: Path, built: str) -> None:
    tree, before, after = make_tree(tmp_path)
    marker = _plant(tree, tmp_path)
    commit = after if built == "this" else before
    bundle = frontend_bundle(tmp_path / "artefacts", "balance-frontend-0.3.9.tar.gz", commit, built)

    proc = _helper(tmp_path, tree, bundle)

    assert _ran(marker) == "", f"the tree's git configuration ran a command: {_ran(marker)}"
    if built == "this":
        assert proc.returncode == 0, proc.stderr
        assert (tree / "frontend" / ".next" / "standalone" / "marker.txt").read_text(encoding="utf-8") == "this"
    else:
        assert proc.returncode == 1, proc.stdout + proc.stderr
        assert REFUSED.format(component="frontend") in proc.stderr


def test_a_landing_whose_paths_one_commit_lacks_compares_as_before(tmp_path: Path) -> None:
    """The landing compares landing/ and install.sh, which this tree's commits do not hold: a path
    neither commit has is the same in both, as `git diff` said."""
    tree, _, after = make_tree(tmp_path)
    marker = _plant(tree, tmp_path)
    bundle = landing_bundle(tmp_path / "artefacts", "balance-landing-0.3.9.tar.gz", after, "landing")

    proc = _helper(tmp_path, tree, bundle, "--landing")

    assert _ran(marker) == ""
    assert proc.returncode == 0, proc.stderr
    assert (tree / "landing" / "dist" / "index.html").read_text(encoding="utf-8") == "landing"


def test_refs_packed_away_still_name_head(tmp_path: Path) -> None:
    """HEAD is read through the tree's refs as git keeps them, loose or packed."""
    tree, _, after = make_tree(tmp_path)
    _git("pack-refs", "--all", "--prune", cwd=tree)
    assert not any((tree / ".git" / "refs" / "heads").iterdir()), "the branch is in packed-refs only"
    bundle = frontend_bundle(tmp_path / "artefacts", "balance-frontend-0.3.9.tar.gz", after, "packed")

    proc = _helper(tmp_path, tree, bundle)

    assert proc.returncode == 0, proc.stderr
