"""No root run adds /opt/balance to git's system-wide safe.directory, and the installer removes it (#2220, item 6).

An entry in /etc/gitconfig switches git's ownership guard off for root against a repository the
service user controls: root's git then runs that user's hooks and `core.fsmonitor`. install.sh
dropped the entry in #2190, but `scripts/apply_update.sh` still added it on a root run (a legacy
install's update, before its hardening), and the entries earlier runs added stayed on every box.

The first test runs the top of apply_update.sh as root with a stand-in for git that records every
call; the second runs the head of the installer's step 3 against a system configuration file of
the test's own (GIT_CONFIG_SYSTEM).
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_install_remote_url import INSTALL_SH, NO_SERVICE_USER
from tests.test_update_stops_on_a_branch import APPLY_UPDATE

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")


def _stub(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/bash\n" + body, encoding="utf-8")
    path.chmod(0o755)


@pytest.mark.skipif(os.geteuid() != 0, reason="the entry was added only by a root run; bash's EUID cannot be stood in for")
def test_a_root_update_adds_no_system_wide_safe_directory(tmp_path: Path) -> None:
    """The issue's proof: apply_update.sh's top, as root on an install with no service user yet."""
    lines = APPLY_UPDATE.read_text(encoding="utf-8").splitlines()
    top = "\n".join(lines[: next(i for i, line in enumerate(lines) if line.startswith('REPO_ROOT="$(git'))]) + "\n"
    calls = tmp_path / "git.log"
    _stub(tmp_path / "stubs" / "git", f'echo "git $*" >> "{calls}"\nexit 0\n')
    _stub(tmp_path / "stubs" / "id", '[ "$*" = "-u balance" ] && exit 1\n[ "$*" = "-u" ] && { echo 0; exit 0; }\nexec /usr/bin/id "$@"\n')
    env = {**os.environ, "PATH": f"{tmp_path / 'stubs'}:{os.environ['PATH']}"}

    done = subprocess.run(["bash", "-c", top + 'echo "REACHED-THE-PULL"\n', "update-under-test"], cwd=tmp_path, env=env,
                          capture_output=True, text=True, timeout=60)

    assert done.returncode == 0, done.stderr
    assert "REACHED-THE-PULL" in done.stdout
    recorded = calls.read_text(encoding="utf-8").splitlines() if calls.exists() else []
    assert [c for c in recorded if "--system" in c and "--add" in c and "safe.directory" in c] == [], recorded


def test_no_script_root_runs_adds_one() -> None:
    """Neither the installer, its hardening step nor the update adds one, outside a comment."""
    for script in (INSTALL_SH, APPLY_UPDATE, INSTALL_SH.parent / "scripts" / "migrate_to_hardened_service.sh"):
        code = [line for line in script.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#")]
        assert [line for line in code if "--add safe.directory" in line] == [], script.name


def test_the_installer_removes_the_entry_an_earlier_run_added_and_keeps_the_others(tmp_path: Path) -> None:
    """The issue's second half: step 3 of the next install removes /opt/balance from the system-wide
    safe.directory and leaves every other entry, and a box without the entry (or the file) goes on."""
    lines = INSTALL_SH.read_text(encoding="utf-8").splitlines()
    start = lines.index("step_download() {") + 1
    head = "\n".join(lines[start : lines.index('NOT_UPDATED=""', start)]) + "\n"
    install = tmp_path / "opt-balance"  # no checkout there: the head of step 3 reads no repository
    system = tmp_path / "gitconfig"
    system.write_text(f"[safe]\n\tdirectory = /srv/other\n\tdirectory = {install}\n\tdirectory = {install}\n",
                      encoding="utf-8")
    env = {**os.environ, "GIT_CONFIG_SYSTEM": str(system)}
    script = (f"set -euo pipefail\nSUDO=''\nINSTALL_DIR='{install}'\nlog_step() {{ :; }}\n" + NO_SERVICE_USER
              + head + 'echo "REACHED"\n')

    for _ in range(2):  # the second run finds no entry, and goes on
        done = subprocess.run(["bash", "-c", script], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
        assert done.returncode == 0, done.stderr
        assert "REACHED" in done.stdout
        kept = subprocess.run(["git", "config", "--system", "--get-all", "safe.directory"], env=env,
                              capture_output=True, text=True, check=False).stdout.split()
        assert kept == ["/srv/other"], kept
