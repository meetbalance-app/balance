"""Every git read of the installer's root run in the service user's tree ends within a bound (#2731).

git_dir_odd (#2261) measures the service user's .git before each read, and that user could still hold
the read up after it: a FIFO made between the check and git's read, an `include.path` in the
repository's configuration that points to a FIFO outside .git, a core.fsmonitor or core.sshCommand
command that never ends. Each held root's run for as long as nobody wrote to the FIFO or killed the
command. repo_git now runs every call under `timeout` (a local call reads no system or global
configuration and runs no fsmonitor and no ssh command), refuses a repository configuration that
includes another file, and says when a call overran; step 1's own read of .git/config and the
prebuilt helper's copy and diff are bounded too.

These cut the functions from install.sh, with the service user stood in by the test's own user as in
test_install_git_dir_holds_nothing_that_waits.py, or run the real helper as
test_install_prebuilt_bundle_names_why_it_cannot_compare.py does. A `timeout` first on PATH makes
every bound the code names two seconds, so a bounded call ends well within the test's own bound; a
read with no bound at all overruns it, and its session is killed whole. A race the test cannot time
is stood in for by a check that found nothing: git_dir_odd redefined to find nothing, or a `find`
that lists nothing for the helper's repository_unreadable.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import signal
import subprocess
from pathlib import Path

import pytest

from tests.test_install_git_dir_holds_nothing_that_waits import SERVICE_USER, _clone, runuser_shim
from tests.test_install_prebuilt_bundle_match_tree import make_tree
from tests.test_install_prebuilt_bundle_names_why_it_cannot_compare import (
    BLAMES_THE_BUNDLE,
    _bundle_of,
    _helper,
)
from tests.test_install_remote_url import _block, _git

pytestmark = pytest.mark.skipif(
    any(shutil.which(tool) is None for tool in ("git", "timeout", "tar", "sha256sum")),
    reason="needs git, timeout, tar and sha256sum",
)
BOUND = 20
OVERRAN = "did not end within"


def _shims(tmp_path: Path, *, find_nothing: bool = False) -> Path:
    """A bin folder whose `timeout` turns every duration it is handed into two seconds (and a kill
    after one), whose `runuser` runs as the caller, and, when asked, whose `find` lists nothing."""
    real = shutil.which("timeout")
    assert real
    bin_dir = runuser_shim(tmp_path / "shim-bin")
    (bin_dir / "timeout").write_text(
        "#!/bin/bash\nargs=()\n"
        'while [[ "$1" == -* ]]; do\n'
        '  case "$1" in -k) args+=(-k 1); shift 2 ;; -s) args+=(-s "$2"); shift 2 ;; *) args+=("$1"); shift ;; esac\n'
        'done\n'
        f'shift\nexec {real} "${{args[@]}}" 2 "$@"\n',
        encoding="utf-8",
    )
    (bin_dir / "timeout").chmod(0o755)
    if find_nothing:
        (bin_dir / "find").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        (bin_dir / "find").chmod(0o755)
    return bin_dir


def _bounded(script: str, cwd: Path, shims: Path) -> tuple[int, str]:
    """Run `script` with the shims first on PATH; (exit code, stderr), or (-1, …) past BOUND seconds."""
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
           "PATH": f"{shims}:{os.environ['PATH']}", "RUNUSER_PARENTS": str(cwd / "runuser-parents")}
    proc = subprocess.Popen(["bash", "-c", script], cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, start_new_session=True)
    try:
        _, err = proc.communicate(timeout=BOUND)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        return -1, "overran its bound"
    return proc.returncode, err


def _repo_git(checkout: Path, tmp_path: Path, *args: str, checked: bool = True) -> tuple[int, str]:
    """repo_git as the service user; with `checked=False` git_dir_odd found nothing (the race)."""
    pieces = "".join(_block(f"{name}() {{", "}") for name in ("git_dir_odd", "repo_git"))
    race = "" if checked else "git_dir_odd() { return 1; }\n"
    quoted = " ".join(f"'{arg}'" for arg in args)
    script = f"set -euo pipefail\nSUDO=''\nGIT_CRED_DIR=''\n{SERVICE_USER}{pieces}{race}repo_git \"{checkout}\" {quoted}\n"
    return _bounded(script, checkout.parent, _shims(tmp_path))


def test_a_fifo_made_after_the_check_ends_the_read_at_its_bound(tmp_path: Path) -> None:
    """HEAD became a FIFO after git_dir_odd looked: the read ends at its bound and says so."""
    checkout = _clone(tmp_path)
    head = checkout / ".git" / "HEAD"
    head.unlink()
    os.mkfifo(head)

    code, err = _repo_git(checkout, tmp_path, "rev-parse", "HEAD", checked=False)

    assert code not in (0, -1), err
    assert f"git rev-parse in {checkout} {OVERRAN} 120 seconds" in err


def test_step_1_reads_the_origin_within_a_bound(tmp_path: Path) -> None:
    """Step 1's root read of .git/config: the file became a FIFO after its git_dir_odd. The run goes
    on with the URL it had, and the next read refuses what it finds."""
    checkout = _clone(tmp_path)
    config = checkout / ".git" / "config"
    config.unlink()
    os.mkfifo(config)
    pieces = "".join(_block(f"{name}() {{", "}") for name in ("strip_url_credentials", "repo_url_from_existing_origin"))
    script = (
        "set -euo pipefail\nSUDO=''\nunset BALANCE_REPO_URL\n"
        f"INSTALL_DIR='{checkout}'\nREPO_URL_DEFAULT=https://example.invalid/balance.git\nREPO_URL=\"$REPO_URL_DEFAULT\"\n"
        "take_url_credential() { :; }\ntoken_for_repo() { :; }\n"
        f'{pieces}repo_url_from_existing_origin\necho "url=$REPO_URL" >&2\n'
    )

    code, err = _bounded(script, tmp_path, _shims(tmp_path))

    assert code == 0, err
    assert "url=https://example.invalid/balance.git" in err


@pytest.mark.parametrize("section", ["include", 'includeIf "gitdir:/"'], ids=["include", "includeIf"])
def test_a_configuration_that_includes_a_fifo_is_refused_unread(tmp_path: Path, section: str) -> None:
    """An include outside .git, which git_dir_odd does not look at: refused, named, before git starts.
    The same clone without it is read as before."""
    checkout = _clone(tmp_path)
    code, err = _repo_git(checkout, tmp_path, "rev-parse", "HEAD")
    assert code == 0, err

    fifo = tmp_path / "elsewhere"
    os.mkfifo(fifo)
    with (checkout / ".git" / "config").open("a", encoding="utf-8") as config:
        config.write(f"[{section}]\n\tpath = {fifo}\n")

    code, err = _repo_git(checkout, tmp_path, "rev-parse", "HEAD")

    assert code == 1, err
    assert "names another file for git to read" in err and "reads nothing there" in err


def test_a_status_runs_no_fsmonitor_of_the_service_user(tmp_path: Path) -> None:
    """core.fsmonitor names a hook that never ends: the status runs without it."""
    checkout = _clone(tmp_path)
    ran = tmp_path / "fsmonitor-ran"
    hook = tmp_path / "fsmonitor"
    hook.write_text(f"#!/bin/sh\ntouch '{ran}'\nexec sleep 600\n", encoding="utf-8")
    hook.chmod(0o755)
    _git("config", "core.fsmonitor", str(hook), cwd=checkout)

    code, err = _repo_git(checkout, tmp_path, "status", "--porcelain", "--untracked-files=no")

    assert code == 0, err
    assert not ran.exists()


def test_a_fetch_whose_ssh_command_never_ends_ends_at_its_bound(tmp_path: Path) -> None:
    """A fetch keeps core.sshCommand (the deploy key is one), and a command that never ends is
    killed with its children at the fetch's bound."""
    checkout = _clone(tmp_path)
    ran = tmp_path / "ssh-ran"
    ssh = tmp_path / "ssh"
    ssh.write_text(f"#!/bin/sh\ntouch '{ran}'\nexec sleep 600\n", encoding="utf-8")
    ssh.chmod(0o755)
    _git("remote", "set-url", "origin", "ssh://example.invalid/balance.git", cwd=checkout)
    _git("config", "core.sshCommand", str(ssh), cwd=checkout)

    code, err = _repo_git(checkout, tmp_path, "-c", "credential.helper=", "fetch", "origin", "--prune")

    assert code not in (0, -1), err
    assert ran.exists(), "the fetch ran the repository's core.sshCommand"
    assert f"git fetch in {checkout} {OVERRAN} 600 seconds" in err


def test_the_bound_is_roots_not_the_service_users(tmp_path: Path) -> None:
    """A bound that ran as the service user, that user could stop (`kill -STOP`), and root's run
    waited on: every runuser of repo_git is started by root's `timeout`."""
    checkout = _clone(tmp_path)

    code, err = _repo_git(checkout, tmp_path, "rev-parse", "HEAD")

    assert code == 0, err
    parents = (checkout.parent / "runuser-parents").read_text(encoding="utf-8").split()
    assert parents and set(parents) == {"timeout"}, parents


def test_a_process_left_holding_the_output_does_not_hold_the_read(tmp_path: Path) -> None:
    """A process of the service user's that left the killed group (setsid) and holds git's output:
    root reads that output from a file of its own, not a pipe the process keeps open."""
    checkout = _clone(tmp_path)
    held = tmp_path / "holder.pid"
    ssh = tmp_path / "ssh"
    ssh.write_text(
        f"#!/bin/sh\nsetsid sleep 60 >/proc/$PPID/fd/1 2>/dev/null </dev/null &\necho $! >'{held}'\nexec sleep 600\n",
        encoding="utf-8",
    )
    ssh.chmod(0o755)
    _git("remote", "set-url", "origin", "ssh://example.invalid/balance.git", cwd=checkout)
    _git("config", "core.sshCommand", str(ssh), cwd=checkout)
    pieces = "".join(_block(f"{name}() {{", "}") for name in ("git_dir_odd", "repo_git"))
    script = (
        f"set -euo pipefail\nSUDO=''\nGIT_CRED_DIR=''\n{SERVICE_USER}{pieces}"
        f'out="$(repo_git "{checkout}" fetch origin)" || echo "fetch ended: $?" >&2\n'
    )
    try:
        code, err = _bounded(script, tmp_path, _shims(tmp_path))
    finally:
        if held.exists():
            with contextlib.suppress(OSError, ValueError):
                os.kill(int(held.read_text(encoding="utf-8").strip()), signal.SIGKILL)

    assert code == 0, err
    assert held.exists(), "the ssh command started its holder"
    assert "fetch ended:" in err and OVERRAN in err


def test_the_prebuilt_helper_ends_its_compare_at_its_bound(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """--match-tree: HEAD became a FIFO after repository_unreadable looked. The copy and the diff end
    at their bound, the refusal says so, and the bundle is not served."""
    tree, _, after = make_tree(tmp_path)
    bundle = _bundle_of(tmp_path, after)
    head = tree / ".git" / "HEAD"
    head.unlink()
    os.mkfifo(head)
    monkeypatch.setenv("PATH", f"{_shims(tmp_path, find_nothing=True)}:{os.environ['PATH']}")

    code, said = _helper(tmp_path, tree, bundle)

    assert code == 1, said
    assert "--match-tree did not finish reading this tree's repository within 120 seconds" in said
    assert BLAMES_THE_BUNDLE not in said
    assert not (tree / "frontend" / ".next" / "standalone").exists()
