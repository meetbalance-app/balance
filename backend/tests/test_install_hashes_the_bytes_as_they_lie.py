"""Root's anchor compares the bytes on disk, never what a `.gitattributes` makes of them (#2220, items 1, 2, 4).

Step 3's check after the hand-over, and step 5's after the service user's build, hashed the work
tree with `git update-index --add --info-only`. That reads every `.gitattributes` in the tree, the
untracked ones the service user may leave there too (the chown keeps them, the kill does not remove
them), and git converts a file by them before it hashes it: `text` turns CRLF into LF and
`working-tree-encoding` turns UTF-16 into UTF-8. A tracked file whose bytes differ from the commit's
then hashed as the commit's, and root ran the bytes on disk. Root's python3 now hashes them as they
lie.

The first test runs install.sh's real step 3 as test_install_hidden_changes_and_open_files_stop_the_run.py
does (a skip-worktree bit keeps the changed file through the reset); the second runs the real step 5
as test_install_builds_as_the_service_user.py does, with a build that leaves the attribute behind.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.test_install_anchors_the_code_root_builds import REACHED, TEXT, _host_stand_ins, step_3
from tests.test_install_builds_as_the_service_user import UNIT, _stand_ins, _step_5, _tree
from tests.test_install_git_runs_as_the_service_user import _git, _run
from tests.test_install_hidden_changes_and_open_files_stop_the_run import (
    SCALAR,
    _installation_with_a_script,
)
from tests.test_install_remote_url import _block

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")

HONEST = "#!/bin/bash\necho the-pinned-bundle\n"
# What the service user leaves next to the file: an attribute, and the file's bytes it converts to HONEST.
PLANTS = {
    "eol": ("text eol=crlf", HONEST.replace("\n", "\r\n").encode()),
    "working-tree-encoding": ("working-tree-encoding=UTF-16", HONEST.encode("utf-16")),
}


@pytest.fixture
def world() -> Iterator[Path]:
    root = Path(tempfile.mkdtemp(prefix="balance-bytes-"))
    try:
        root.chmod(0o755)
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


@pytest.mark.parametrize("attribute", sorted(PLANTS))
@pytest.mark.parametrize("where", ["from-elsewhere", "in-place"])
def test_an_untracked_gitattributes_does_not_make_a_changed_file_match_in_step_3(
    world: Path, where: str, attribute: str
) -> None:
    install, fork = _installation_with_a_script(world)
    _host_stand_ins(world)
    line, planted = PLANTS[attribute]
    (install / SCALAR).write_bytes(planted)
    (install / SCALAR).parent.joinpath(".gitattributes").write_text(f"*.sh {line}\n", encoding="utf-8")
    _git("update-index", "--skip-worktree", SCALAR, cwd=install)
    # What git itself makes of the file is the commit's: only its bytes tell it apart.
    assert _git("hash-object", SCALAR, cwd=install) == _git("rev-parse", f"HEAD:{SCALAR}", cwd=install)

    proc = _run(world, step_3(install, install if where == "in-place" else world / "seed"), for_real=False, fork=fork)

    assert (install / SCALAR).read_bytes() == planted, "the reset wrote the file again: the test proves nothing"
    assert proc.returncode != 0, proc.stdout + proc.stderr
    assert REACHED not in proc.stdout, "root went on to build bytes the commit does not hold"
    assert "a tracked file in" in proc.stderr, proc.stderr


def test_an_untracked_gitattributes_the_build_left_does_not_make_a_changed_unit_match_in_step_5(world: Path) -> None:
    """The build of the service user's leaves `frontend/.gitattributes` and the unit file step 6
    installs as root with CRLF line ends: the re-check on the way back stops the run."""
    tree = _tree(world)
    env = _stand_ins(world, for_real=os.geteuid() == 0, tamper=False)
    with (world / "stubs" / "npm").open("a", encoding="utf-8") as npm:
        npm.write('if [ "$*" = "run build" ] && [ -f balance-frontend.service ]; then\n'
                  "  echo '*.service text eol=crlf' > .gitattributes\n"
                  "  sed -i 's/$/\\r/' balance-frontend.service\n"
                  "fi\n")

    proc = subprocess.run(["bash", "-c", _step_5(world, tree, anchored=True)], cwd=world, env=env,
                          capture_output=True, text=True, timeout=60)

    assert b"\r\n" in (tree / UNIT).read_bytes(), "the stand-in build changed nothing: the test proves nothing"
    assert _git("hash-object", UNIT, cwd=tree) == _git("rev-parse", f"HEAD:{UNIT}", cwd=tree)
    assert proc.returncode != 0, proc.stdout + proc.stderr
    assert "REACHED-STEP-6" not in proc.stdout
    assert "a tracked file in" in proc.stderr, proc.stderr


def test_an_honest_checkout_with_the_repositorys_own_attributes_still_matches(world: Path) -> None:
    """Hashing the bytes as they lie keeps an honest tree a match: this repository's own
    `.gitattributes` (text=auto, eol=lf) and a checkout of it, at a commit with a symlink and an
    executable file, as `git archive` writes them."""
    seed = world / "seed"
    seed.mkdir()
    _git("init", "-q", "-b", "main", cwd=seed)
    shutil.copy(Path(__file__).resolve().parents[2] / ".gitattributes", seed / ".gitattributes")
    (seed / "scripts").mkdir()
    (seed / "scripts" / "run.sh").write_text(HONEST, encoding="utf-8")
    (seed / "scripts" / "run.sh").chmod(0o755)
    (seed / "landing").mkdir()
    (seed / "landing" / "install.sh").symlink_to("../scripts/run.sh")
    (seed / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    _git("add", ".", cwd=seed)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "seed", cwd=seed)
    tree = world / "checkout"
    tree.mkdir()
    archive = subprocess.run(["git", "-C", str(seed), "archive", "HEAD"], capture_output=True, check=True).stdout
    subprocess.run(["tar", "-x", "-C", str(tree)], input=archive, check=True)
    anchor = world / "anchor"
    anchor.mkdir()
    (anchor / "paths").write_bytes(subprocess.run(["git", "-C", str(seed), "ls-tree", "-r", "-z", "--name-only", "HEAD"],
                                                  capture_output=True, check=True).stdout)
    helpers = "".join(_block(f"{name}() {{", "}") for name in ("anchor_git", "anchor_tree_refusal")
                      if f"\n{name}() {{\n" in TEXT)
    script = (f"set -euo pipefail\nSUDO='' INSTALL_DIR='{tree}' ANCHOR_DIR='{anchor}'\n"
              f"ANCHOR_TREE='{_git('rev-parse', 'HEAD^{tree}', cwd=seed)}'\n" + helpers
              + 'refusal="$(anchor_tree_refusal)"\necho "REFUSAL[$refusal]"\n')

    proc = subprocess.run(["bash", "-c", script], cwd=world, capture_output=True, text=True, timeout=60)

    assert proc.returncode == 0, proc.stderr
    assert "REFUSAL[]" in proc.stdout, proc.stdout
