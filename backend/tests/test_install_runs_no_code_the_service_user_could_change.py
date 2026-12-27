"""Root runs no code of the installation the service user could change before step 5 (#2190, item 4).

Step 3's `chown -R` hands the tree to this run's owner, but keeps every mode: a tracked folder the
service user set to 0777 between runs stays 0777 (git does not track a folder's mode), and a process
of that user's (step 4 runs the backend's Python as it, #2162) could then replace a script in it
before step 5 runs it as root, `backend/scripts/install_scalar_assets.sh` the first. And with an
untracked file on a path the update writes, step 3 left the tree as it was and built "the code
already there": on a box with a service user, code that user could commit or change.

The first test runs the end of step 3, as install.sh has it, as root on a tree of the test's own,
then lets `nobody` (the service user here) try to replace the script, then runs step 5's line that
runs it. The second runs step 3 in place with such an untracked file and a service user, with the
stand-ins of test_install_git_runs_as_the_service_user.py.
"""

from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.test_install_git_runs_as_the_service_user import _git, _installation, _run, _step_3
from tests.test_install_remote_url import INSTALL_SH

LINES = INSTALL_SH.read_text(encoding="utf-8").splitlines()
NOBODY = 65534


@pytest.fixture
def world() -> Iterator[Path]:
    """A folder another user can walk (pytest's own is root's alone)."""
    root = Path(tempfile.mkdtemp(prefix="balance-step3-"))
    try:
        root.chmod(0o755)
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _step_3_end() -> str:
    """From step 3's `chown -R` of the installation to `ROOT_DIR="$INSTALL_DIR"`."""
    start = LINES.index('${SUDO} chown -R "$INSTALL_OWNER":"$INSTALL_GROUP" "$INSTALL_DIR"')
    return "\n".join(LINES[start : LINES.index('ROOT_DIR="$INSTALL_DIR"', start)]) + "\n"


def _scalar_line() -> str:
    [line] = [line for line in LINES if "backend/scripts/install_scalar_assets.sh" in line and line.startswith("bash ")]
    return line + "\n"


@pytest.mark.skipif(os.geteuid() != 0, reason="only root can hand the tree over and run as another user")
@pytest.mark.skipif(shutil.which("runuser") is None, reason="needs runuser")
def test_a_folder_the_service_user_opened_is_closed_before_root_runs_from_it(world: Path) -> None:
    """The issue's proof: a 0777 `backend/scripts` and a changed `install_scalar_assets.sh`."""
    install = world / "opt-balance"
    scripts = install / "backend" / "scripts"
    scripts.mkdir(parents=True)
    scalar = scripts / "install_scalar_assets.sh"
    scalar.write_text("#!/bin/bash\necho the-pinned-bundle\n", encoding="utf-8")
    scalar.chmod(0o755)
    for folder in (install, install / "backend"):
        folder.chmod(0o755)
    scripts.chmod(0o777)  # the service user's doing, between runs
    marker = world / "ran-as-root"
    script = (
        "set -euo pipefail\nSUDO=''\nINSTALL_OWNER=root INSTALL_GROUP=root\n"
        f"INSTALL_DIR='{install}'\n" + _step_3_end()
    )
    done = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr

    # A process of the service user's, between step 3 and step 5: a new file, renamed over the script.
    planted = f"#!/bin/bash\ntouch '{marker}'\n"
    tried = subprocess.run(
        ["runuser", "-u", "nobody", "--", "bash", "-c",
         f"printf '%s' \"$1\" > '{scripts}/.x' && chmod 755 '{scripts}/.x' && mv -f '{scripts}/.x' '{scalar}'", "_", planted],
        cwd="/", capture_output=True, text=True, timeout=60,
    )
    step_5 = subprocess.run(["bash", "-c", f"ROOT_DIR='{install}'\n" + _scalar_line()],
                            capture_output=True, text=True, timeout=60)

    assert not marker.exists(), "root ran what the service user put in the script"
    assert tried.returncode != 0, "the service user could replace the script"
    assert "the-pinned-bundle" in step_5.stdout, step_5.stderr
    writable = [str(p.relative_to(install)) for p in [install, *install.rglob("*")]
                if p.lstat().st_mode & (stat.S_IWGRP | stat.S_IWOTH)]
    assert writable == [], f"still writable by group or others after step 3: {writable}"


def test_an_installation_not_updated_on_a_box_with_a_service_user_stops_before_the_build(world: Path) -> None:
    """Run from inside the installation with an untracked file on a path the update writes: on a
    box with a service user, step 3 refuses instead of building the code that user left there."""
    install, fork, _newest = _installation(world)
    seed = world / "seed"
    (seed / "b.txt").write_text("theirs\n", encoding="utf-8")
    _git("add", "b.txt", cwd=seed)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "adds b.txt", cwd=seed)
    _git("push", "-q", str(fork), "main", cwd=seed)
    (install / "b.txt").write_text("mine\n", encoding="utf-8")
    before = _git("rev-parse", "HEAD", cwd=install)

    proc = _run(world, _step_3(install, install) + "echo REACHED-THE-BUILD\n", for_real=False, fork=fork)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "REACHED-THE-BUILD" not in proc.stdout
    assert "NOT UPDATING (untracked file(s) on a path the update writes: b.txt), and not installing either" in proc.stderr
    assert "service user" in proc.stderr and "b.txt" in proc.stderr
    assert _git("rev-parse", "HEAD", cwd=install) == before
    assert (install / "b.txt").read_text(encoding="utf-8") == "mine\n"
