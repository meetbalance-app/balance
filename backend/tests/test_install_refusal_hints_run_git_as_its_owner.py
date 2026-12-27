"""The installer's refusal tells root a git command that runs on that tree (#2223, item 2).

Run from inside /opt/balance on another branch, a detached HEAD or a main with changed files, step 3
stops (#1362) and says how to put the tree right: `git -C /opt/balance switch main`, or `status`.
Since #2190 root no longer marks the installation a safe.directory for every user, so once the
`balance` user owns the tree that line, typed as root, ends in "detected dubious ownership".
updating.md already says `sudo runuser -u balance -- git -C /opt/balance ...`. Where no service user
exists yet the tree is root's own, and the plain line is the one that works.

These run the real clone/reset block (test_install_remote_url's harness) once with a service user,
whose git runs through a stand-in runuser as this process's user, and once without one; and read
install.md's sentence against it.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

from tests.test_install_git_dir_holds_nothing_that_waits import runuser_shim
from tests.test_install_remote_url import (
    INSTALL_SH,
    NO_SERVICE_USER,
    UPSTREAM,
    _git,
    _install_one_behind,
    _install_sh_pieces,
    _seed_commits_a_file,
)

INSTALL_MD = INSTALL_SH.parent / "docs" / "self-hosting" / "install.md"
RUN_AS = "sudo setsid -w runuser -u balance -- git"

# A box where the service user exists: `id -u balance` answers with this process's uid, so the
# hand-back finds nothing to chown, and runuser runs its command as this process.
SERVICE_USER = (
    f'id() {{ if [[ "$*" == "-u balance" ]]; then echo {os.getuid()}; return 0; fi; command id "$@"; }}\n'
    'runuser() { shift 3; "$@"; }\n'
)


@pytest.fixture
def world(tmp_path: Path) -> dict[str, Path]:
    """test_install_remote_url's sandbox: a seed repository on main and a bare fork of it."""
    seed = tmp_path / "seed"
    seed.mkdir()
    _git("init", "-q", cwd=seed)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "seed", cwd=seed)
    _git("branch", "-M", "main", cwd=seed)
    fork = tmp_path / "fork.git"
    _git("init", "-q", "--bare", str(fork), cwd=tmp_path)
    _git("push", "-q", str(fork), "main", cwd=seed)
    return {"seed": seed, "fork": fork, "tmp": tmp_path}


def _refusal(sandbox: dict[str, Path], install_dir: Path, *, service_user: bool) -> str:
    script = (
        "set -euo pipefail\n"
        'SUDO=""\n'
        + (SERVICE_USER if service_user else NO_SERVICE_USER)
        + f'REPO_URL_DEFAULT="{UPSTREAM}"\n'
        "snapshot_db_before_reset() { :; }\n"
        "refuse_wipe_if_db_present() { :; }\n"
        f'ROOT_DIR="{install_dir}"\n'
        f'INSTALL_DIR="{install_dir}"\n'
        + _install_sh_pieces()
        + 'echo "REACHED-THE-BUILD"\n'
    )
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0",
           "GH_TOKEN": "", "BALANCE_REPO_URL": str(sandbox["fork"]),
           # repo_git's runuser is started by root's timeout (#2731): a program, not the function.
           "PATH": f"{runuser_shim(sandbox['tmp'] / 'runuser-bin')}:{os.environ['PATH']}"}
    proc = subprocess.run(["bash", "-c", script], cwd=sandbox["tmp"], env=env, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 1 and "REACHED-THE-BUILD" not in proc.stdout, proc.stderr
    assert "stops here (#1362)" in proc.stderr, proc.stderr
    return proc.stderr


def test_on_another_branch_the_hint_runs_git_as_the_service_user(world: dict[str, Path]) -> None:
    install_dir, _ = _install_one_behind(world)
    _git("switch", "-q", "-c", "feature", cwd=install_dir)

    stderr = _refusal(world, install_dir, service_user=True)

    assert f"({RUN_AS} -C {install_dir} switch main)" in stderr, stderr
    assert f"(git -C {install_dir}" not in stderr, "root's own git fails on the service user's tree"


def test_with_changed_files_the_hint_runs_git_as_the_service_user(world: dict[str, Path]) -> None:
    _seed_commits_a_file(world, "a.txt", "one\n")
    install_dir, _ = _install_one_behind(world)
    (install_dir / "a.txt").write_text("edited\n", encoding="utf-8")

    stderr = _refusal(world, install_dir, service_user=True)

    assert f"({RUN_AS} -C {install_dir} status)" in stderr, stderr
    assert f"(git -C {install_dir}" not in stderr


def test_without_a_service_user_the_hint_is_roots_own_git(world: dict[str, Path]) -> None:
    """A first run from a clone in /opt/balance: the tree is root's, and runuser has no user to run as."""
    install_dir, _ = _install_one_behind(world)
    _git("switch", "-q", "-c", "feature", cwd=install_dir)

    stderr = _refusal(world, install_dir, service_user=False)

    assert f"(git -C {install_dir} switch main)" in stderr, stderr
    assert "runuser" not in stderr


def test_install_md_gives_the_service_users_git_for_a_tree_it_owns() -> None:
    text = " ".join(INSTALL_MD.read_text(encoding="utf-8").split())
    assert f"`{RUN_AS} -C /opt/balance switch main`" in text
    for bare in re.finditer(r"(?<!-- )`git -C /opt/balance (?:status|switch)[^`]*`", text):
        before = text[max(0, bare.start() - 80):bare.start()]
        assert "before the `balance` user exists" in before, f"a bare root git for the service user's tree: {bare.group(0)}"
