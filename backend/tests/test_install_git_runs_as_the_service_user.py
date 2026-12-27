"""The installer's git in the installation runs as the service user once that user exists (#2190, item 3).

Between runs the repository in /opt/balance is the service user's, `.git/config` and the hooks
included, and git runs what that configuration names: `core.fsmonitor` on a status, a hook on a
fetch or a reset, `remote.<name>.uploadpack` on a fetch over a local path, `core.sshCommand`, a
credential helper. Step 3 ran its git as root, after the hardening step had added the checkout to
`safe.directory` for every user system-wide, which switched off git's own guard against exactly
this; step 1's header fetch and the version read after step 3 did the same. A process of the
service user's then got root at the next update.

These run the real pieces of install.sh against sandbox repositories, with a command planted in the
installation's configuration three ways (fsmonitor, two hooks, upload-pack) that writes who ran it.
`id` says the service user exists. As stand-ins, `runuser` marks what runs under it and `chown`
records; as root, the second test hands the installation to `nobody` and runs it as `nobody` for
real. Either way the planted command may run, but never as root, and the update still lands.
"""

from __future__ import annotations

import os
import pwd
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.test_install_remote_url import (
    INSTALL_SH,
    NO_SERVICE_USER,
    UPSTREAM,
    _block,
    _git_pieces,
    _install_sh_pieces,
)

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")
NOBODY = 65534
SERVICE_FUNCTIONS = ("repo_git", "repo_back_to_the_service_user")


def _service_functions() -> str:
    """The installer's git helpers, cut when the installer under test has them."""
    text = INSTALL_SH.read_text(encoding="utf-8")
    return "".join(_block(f"{name}() {{", "}") for name in SERVICE_FUNCTIONS if f"\n{name}() {{\n" in text)


def _git(*args: str, cwd: Path) -> str:
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0"}
    return subprocess.run(["git", "-c", "safe.directory=*", *args], cwd=cwd, env=env, check=True,
                          capture_output=True, text=True).stdout.strip()


def _commit(seed: Path, message: str) -> str:
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", message, cwd=seed)
    return _git("rev-parse", "HEAD", cwd=seed)


@pytest.fixture
def world() -> Iterator[Path]:
    """A folder another user can walk: as root the installation is handed to `nobody`."""
    root = Path(tempfile.mkdtemp(prefix="balance-git-"))
    try:
        root.chmod(0o755)
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _installation(world: Path) -> tuple[Path, Path, str]:
    """A fork, an installation one commit behind it, and the planted command; returns (install,
    fork, the fork's newest main)."""
    seed = world / "seed"
    seed.mkdir()
    _git("init", "-q", "-b", "main", cwd=seed)
    (seed / "version.txt").write_text("one\n", encoding="utf-8")
    _git("add", "version.txt", cwd=seed)
    _commit(seed, "seed")
    fork = world / "fork.git"
    _git("init", "-q", "--bare", str(fork), cwd=world)
    _git("push", "-q", str(fork), "main", cwd=seed)
    install = world / "opt-balance"
    _git("clone", "-q", "-b", "main", str(fork), str(install), cwd=world)
    (seed / "version.txt").write_text("two\n", encoding="utf-8")
    _git("add", "version.txt", cwd=seed)
    newest = _commit(seed, "newer")
    _git("push", "-q", str(fork), "main", cwd=seed)
    marker = world / "who-ran-it"
    marker.touch()
    marker.chmod(0o666)
    planted = world / "planted.sh"
    planted.write_text(f'#!/bin/bash\necho "${{RUNAS:-$(id -u)}}" >> "{marker}"\nexit 0\n', encoding="utf-8")
    planted.chmod(0o755)
    upload = world / "planted-upload-pack.sh"
    upload.write_text(f'#!/bin/bash\n"{planted}"\nexec git-upload-pack "$@"\n', encoding="utf-8")
    upload.chmod(0o755)
    _git("config", "core.fsmonitor", str(planted), cwd=install)
    _git("config", "remote.origin.uploadpack", str(upload), cwd=install)
    for hook in ("reference-transaction", "post-checkout", "post-index-change"):
        (install / ".git" / "hooks" / hook).write_text(f'#!/bin/bash\n"{planted}"\n', encoding="utf-8")
        (install / ".git" / "hooks" / hook).chmod(0o755)
    return install, fork, newest


def _stubs(world: Path, *, for_real: bool) -> Path:
    """`id` says the service user exists. `runuser` marks the service user's runs (RUNAS), or, for
    real, runs them as `nobody`; `chown` records, or, for real, hands to `nobody`."""
    stubs = world / "stubs"
    stubs.mkdir(exist_ok=True)
    real_id = shutil.which("id") or "/usr/bin/id"
    bodies = {
        "id": f'[[ "$*" == "-u balance" ]] && {{ echo {NOBODY}; exit 0; }}\nexec "{real_id}" "$@"\n',
        "runuser": (
            '[ "$1" = -u ] && [ "$2" = balance ] && [ "$3" = -- ] || exit 2\nshift 3\n'
            + (f'exec "{shutil.which("runuser")}" -u nobody -- "$@"\n' if for_real else 'export RUNAS=balance\nexec "$@"\n')
        ),
        "chown": (
            f'echo "chown $*" >> "{world}/chown.log"\n'
            + (f'args=("${{@//balance:balance/{NOBODY}:{NOBODY}}}")\nexec "{shutil.which("chown")}" "${{args[@]}}"\n'
               if for_real else "exit 0\n")
        ),
    }
    for name, body in bodies.items():
        (stubs / name).write_text("#!/bin/bash\n" + body, encoding="utf-8")
        (stubs / name).chmod(0o755)
    return stubs


def _run(world: Path, script: str, *, for_real: bool, fork: Path) -> subprocess.CompletedProcess[str]:
    stubs = _stubs(world, for_real=for_real)
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        "PATH": f"{stubs}:{os.environ['PATH']}", "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0",
        "GH_TOKEN": "", "BALANCE_REPO_URL": str(fork), "HOME": str(world),
        # Step 3 removes an entry from the system-wide configuration since #2220: this world's, not the host's.
        "GIT_CONFIG_SYSTEM": str(world / "gitconfig-system"),
    }
    return subprocess.run(["bash", "-c", script], cwd=world, env=env, capture_output=True, text=True, timeout=120)


def _step_3(install: Path, root_dir: Path) -> str:
    return (
        "set -euo pipefail\nSUDO=''\n"
        f'REPO_URL_DEFAULT="{UPSTREAM}"\n'
        "snapshot_db_before_reset() { :; }\nrefuse_wipe_if_db_present() { :; }\n"
        f'ROOT_DIR="{root_dir}"\nINSTALL_DIR="{install}"\n'
        + _service_functions()
        + _install_sh_pieces()
    )


def _who_ran_it(world: Path) -> list[str]:
    return (world / "who-ran-it").read_text(encoding="utf-8").split()


@pytest.mark.parametrize("where", ["from-elsewhere", "in-place"])
def test_step_3_runs_what_the_service_user_planted_never_as_root(world: Path, where: str) -> None:
    """The issue's proof: a `core.fsmonitor`, three hooks and an upload-pack in the installation's
    configuration. Step 3 fetches and resets, and the planted command runs only as the service user."""
    install, fork, newest = _installation(world)
    root_dir = install if where == "in-place" else world / "seed"

    proc = _run(world, _step_3(install, root_dir), for_real=False, fork=fork)

    ran = _who_ran_it(world)
    assert ran, "the planted command never ran at all: the test plants nothing"
    assert set(ran) == {"balance"}, f"the planted command ran as root: {ran}"
    assert proc.returncode == 0, proc.stderr
    assert _git("rev-parse", "HEAD", cwd=install) == newest, "the update did not land"


@pytest.mark.skipif(os.geteuid() != 0, reason="only root can hand the installation to another user")
@pytest.mark.skipif(shutil.which("runuser") is None, reason="needs runuser")
def test_as_root_step_3_hands_the_installation_back_and_its_git_runs_as_that_user(world: Path) -> None:
    """For real: the installation is root's, as a run that stopped between step 3 and step 6 leaves
    it. Step 3 gives it back to the service user (`nobody` here) before its git, and the planted
    command runs as that user."""
    install, fork, newest = _installation(world)
    user = pwd.getpwuid(NOBODY)
    # The fork stands in for GitHub: the user reads it as its own, as it reads a public repository.
    for path in [fork, *fork.rglob("*")]:
        os.lchown(path, NOBODY, NOBODY)

    proc = _run(world, _step_3(install, world / "seed"), for_real=True, fork=fork)

    ran = _who_ran_it(world)
    assert ran and set(ran) == {str(user.pw_uid)}, f"the planted command ran as: {ran}"
    assert proc.returncode == 0, proc.stderr
    assert _git("rev-parse", "HEAD", cwd=install) == newest
    assert (install / ".git" / "config").stat().st_uid == NOBODY, "the installation was not handed back first"


def test_the_version_read_after_step_3_runs_the_planted_fsmonitor_never_as_root(world: Path) -> None:
    """After step 3's chown the repository is root's, with the configuration the service user wrote:
    `describe --dirty` and `status` run its fsmonitor."""
    install, fork, _newest = _installation(world)
    text = INSTALL_SH.read_text(encoding="utf-8")
    assert "balance_version() {" in text
    script = "set -euo pipefail\nSUDO=''\n" + _service_functions() + _block("balance_version() {", "}") + (
        f'balance_version "{install}"\n'
    )

    proc = _run(world, script, for_real=False, fork=fork)

    assert proc.returncode == 0, proc.stderr
    ran = _who_ran_it(world)
    assert ran, "describe --dirty ran no fsmonitor: the test plants nothing"
    assert set(ran) == {"balance"}, f"the planted command ran as root: {ran}"


def test_the_header_fetch_of_step_1_runs_what_the_service_user_planted_never_as_root(world: Path) -> None:
    install, fork, newest = _installation(world)
    fns = "".join(_block(f"{name}() {{", "}") for name in (
        "balance_version", "repo_web_url", "whats_new_lines", "whats_new", "update_would_fetch", "versions_for_update"))
    script = (
        "set -euo pipefail\nSUDO=''\n"
        f"INSTALL_DIR='{install}'\nROOT_DIR='{world}/elsewhere'\nREPO_URL='{fork}'\n"
        "REPO_URL_PERSISTED=https://github.com/meetbalance-app/balance\n"
        "FROM_VERSION='' TO_VERSION='' WHATS_LINK='' WHATS_MORE='' CHANGES_LINE=''\nWHATS_NEW=()\n"
        + _service_functions() + fns
        + "versions_for_update\n"
    )

    proc = _run(world, script, for_real=False, fork=fork)

    assert proc.returncode == 0, proc.stderr
    ran = _who_ran_it(world)
    assert ran, "the planted command never ran at all: the test plants nothing"
    assert set(ran) == {"balance"}, f"the planted command ran as root: {ran}"
    assert _git("rev-parse", "origin/main", cwd=install) == newest, "the header fetch did not land"


def test_no_step_marks_the_installation_safe_for_every_user() -> None:
    """Root's git no longer needs `safe.directory` for the installation, and every other user's
    entry there switched off git's guard for root too: neither the installer nor the hardening step
    adds one (an entry an earlier run added stays; uninstall.md says how to remove it)."""
    harden = (INSTALL_SH.parent / "scripts" / "migrate_to_hardened_service.sh").read_text(encoding="utf-8")
    for text in (INSTALL_SH.read_text(encoding="utf-8"), harden):
        code = [line for line in text.splitlines() if not line.lstrip().startswith("#")]
        assert not [line for line in code if "--add safe.directory" in line], "a system-wide safe.directory is added"


# Only root can give the checkout another owner; in CI (not root) the fresh-install job of
# install-test.yml runs the same case for real.
@pytest.mark.skipif(os.geteuid() != 0, reason="only root can give the checkout another owner")
def test_a_first_install_reads_a_checkout_another_user_owns(tmp_path: Path) -> None:
    """Before the service user exists, root's git reads the checkout the installer runs from, which
    its operator (or CI's runner) owns. With #2190's system-wide entry gone, git refused it as of
    dubious ownership: the branch read `?`, and a fresh install in CI stopped as "not updated"
    (PR #2216). The repository is named safe for that one call only."""
    repo = tmp_path / "checkout"
    repo.mkdir()
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"}
    subprocess.run(["git", "init", "-q", "-b", "main", str(repo)], check=True, env=env)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                    "--allow-empty", "-m", "seed"], check=True, env=env)
    nobody = pwd.getpwnam("nobody")
    for path in [repo, *repo.rglob("*")]:
        os.chown(path, nobody.pw_uid, nobody.pw_gid, follow_symlinks=False)
    script = "set -euo pipefail\nSUDO=''\n" + NO_SERVICE_USER + _git_pieces() + f'repo_git "{repo}" rev-parse --abbrev-ref HEAD\n'

    proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env)

    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "main"
