"""Neither a change git was told to hide nor a file left open reaches root's build (#2220, item 2).

Two routes survived #2190's `chown -R` and `chmod -R go-w` of step 3. The service user owns
`.git/index`, so a skip-worktree bit makes `status --untracked-files=no` call a changed tracked file
clean and `reset --hard` leave it as it is: root then ran it (the issue names
`backend/scripts/install_scalar_assets.sh`, which step 5 runs).
And a descriptor a process of that user's opened for writing before the chown kept writing after it.

The first runs install.sh's real step 3 as test_install_anchors_the_code_root_builds.py does; the
second runs the end of step 3, as root, against a process of a user id no account of this host has.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.test_install_anchors_the_code_root_builds import (
    REACHED,
    TEXT,
    _alive,
    _free_uid,
    _host_stand_ins,
    _kill_stand_ins,
    step_3,
)
from tests.test_install_git_runs_as_the_service_user import _git, _run
from tests.test_install_remote_url import _block

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


@pytest.fixture
def world() -> Iterator[Path]:
    root = Path(tempfile.mkdtemp(prefix="balance-hidden-"))
    try:
        root.chmod(0o755)
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


SCALAR = "backend/scripts/install_scalar_assets.sh"


def _installation_with_a_script(world: Path) -> tuple[Path, Path]:
    """test_install_git_runs_as_the_service_user.py's installation, with a script the update leaves as
    it is: a change git was told to hide survives `reset --hard` only on such a file (on one the
    update changes, the reset itself stops)."""
    seed = world / "seed"
    seed.mkdir()
    _git("init", "-q", "-b", "main", cwd=seed)
    (seed / "version.txt").write_text("one\n", encoding="utf-8")
    (seed / SCALAR).parent.mkdir(parents=True)
    (seed / SCALAR).write_text("#!/bin/bash\necho the-pinned-bundle\n", encoding="utf-8")
    _git("add", "version.txt", SCALAR, cwd=seed)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "seed", cwd=seed)
    fork = world / "fork.git"
    _git("init", "-q", "--bare", str(fork), cwd=world)
    _git("push", "-q", str(fork), "main", cwd=seed)
    install = world / "opt-balance"
    _git("clone", "-q", "-b", "main", str(fork), str(install), cwd=world)
    (seed / "version.txt").write_text("two\n", encoding="utf-8")
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "newer", cwd=seed)
    _git("push", "-q", str(fork), "main", cwd=seed)
    return install, fork


@pytest.mark.parametrize("where", ["from-elsewhere", "in-place"])
def test_a_changed_file_the_index_calls_unchanged_stops_the_run_before_the_build(world: Path, where: str) -> None:
    """The issue's proof (b): the run refuses before step 5, and the planted content is never built.
    (An assume-unchanged bit hides the change from the status too, but `reset --hard` writes the file
    again: measured, so it is no route.)"""
    install, fork = _installation_with_a_script(world)
    _host_stand_ins(world)
    (install / SCALAR).write_text("#!/bin/bash\necho planted\n", encoding="utf-8")
    _git("update-index", "--skip-worktree", SCALAR, cwd=install)
    assert _git("status", "--porcelain", "--untracked-files=no", cwd=install) == "", "the bit hides nothing"

    proc = _run(world, step_3(install, install if where == "in-place" else world / "seed"), for_real=False, fork=fork)

    assert proc.returncode != 0, proc.stdout + proc.stderr
    assert REACHED not in proc.stdout, "root went on to build the file the index called unchanged"
    assert "a tracked file in" in proc.stderr, proc.stderr


@pytest.mark.skipif(os.geteuid() != 0, reason="only root can start and end another user's process")
@pytest.mark.skipif(shutil.which("setpriv") is None, reason="needs setpriv")
def test_a_file_the_service_user_held_open_for_writing_takes_no_write_after_the_hand_over(world: Path) -> None:
    """The issue's proof (a): the descriptor outlives the chown, its process does not."""
    uid = _free_uid()
    env = _kill_stand_ins(world, uid)
    tree = world / "tree"
    script_file = tree / "backend" / "scripts" / "install_scalar_assets.sh"
    script_file.parent.mkdir(parents=True)
    script_file.write_text("#!/bin/bash\necho the-pinned-bundle\n", encoding="utf-8")
    for path in [tree, *tree.rglob("*")]:
        os.chown(path, uid, uid)
    lines = _block("# BALANCE STOPS BEFORE THE TREE CHANGES HANDS (#2189).", 'ROOT_DIR="$INSTALL_DIR"').splitlines()
    helper = _block("end_service_user_processes() {", "}") if "\nend_service_user_processes() {\n" in TEXT else ""
    (world / "stubs" / "chown").unlink()  # the hand-over is root's real chown here
    script = (
        "set -euo pipefail\nSUDO='' INSTALL_OWNER=root INSTALL_GROUP=root USER_MANAGER='' ANCHOR_TREE='' IS_UPDATE=true\n"
        f"INSTALL_DIR='{tree}'\nlog_step() {{ :; }}\npause_alert_timers() {{ :; }}\n" + helper + "\n".join(lines[:-1]) + "\n"
    )
    writer = f"exec 3>>'{script_file}'; while :; do echo planted-line >&3; sleep 0.05; done"
    subprocess.run(  # noqa: S603 — setpriv and bash, with fixed arguments
        ["setpriv", f"--reuid={uid}", f"--regid={uid}", "--clear-groups", "setsid", "--fork", "bash", "-c", writer],
        check=True, timeout=10,
    )
    try:
        time.sleep(0.3)
        assert "planted-line" in script_file.read_text(encoding="utf-8"), "the test's writer wrote nothing"

        proc = subprocess.run(["bash", "-c", script], cwd=world, env=env, capture_output=True, text=True, timeout=60)
        assert proc.returncode == 0, proc.stderr
        after_the_hand_over = script_file.read_text(encoding="utf-8")
        time.sleep(0.5)

        assert script_file.stat().st_uid == 0, "step 3 did not hand the tree to root"
        assert script_file.read_text(encoding="utf-8") == after_the_hand_over, "the open descriptor still writes"
        assert _alive(uid) == []
    finally:
        out = subprocess.run(["ps", "-u", str(uid), "-o", "pid="], capture_output=True, text=True, check=False).stdout
        for pid in out.split():
            os.kill(int(pid), signal.SIGKILL)
