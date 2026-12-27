"""Nothing in the service user's .git holds the installer's run up (#2261 item 4).

git opens what a repository's .git holds, as whichever user runs it: a FIFO named HEAD held root's
run until someone wrote to it, a link sent the read anywhere, objects/info/alternates to another
object store. That folder is the service user's between runs. repo_git now asks git_dir_odd first
and refuses, and step 1 stops the run with the name of what it found before its first read of it.

These cut repo_git and git_dir_odd from install.sh and run them with the service user stood in by
the test's own user (`id` says it exists, `runuser` runs the command as the caller), each in a
session of its own that is killed whole when it overruns its bound: a git left waiting on a FIFO
goes with it.
"""

from __future__ import annotations

import os
import signal
import subprocess
from pathlib import Path

import pytest

from tests.test_install_remote_url import INSTALL_SH, _block, _git

# The service user exists, and its runs are the caller's own.
SERVICE_USER = (
    'id() { if [[ "$*" == "-u balance" ]]; then echo 65534; return 0; fi; command id "$@"; }\n'
    'runuser() { [ "$1" = -u ] && [ "$3" = -- ] || return 2; shift 3; "$@"; }\n'
)
BOUND = 15


def runuser_shim(folder: Path) -> Path:
    """A bin folder whose `runuser` runs the command as the caller, for a call root's `timeout`
    starts (#2731), which runs a program, not the function above. Where RUNUSER_PARENTS names a
    file, it notes there the name of the process that started it."""
    folder.mkdir(exist_ok=True)
    (folder / "runuser").write_text(
        '#!/bin/bash\n[ "$1" = -u ] && [ "$3" = -- ] || exit 2\n'
        'if [ -n "${RUNUSER_PARENTS:-}" ]; then ps -o comm= -p "$PPID" >>"$RUNUSER_PARENTS"; fi\n'
        'shift 3\nexec "$@"\n',
        encoding="utf-8",
    )
    (folder / "runuser").chmod(0o755)
    return folder


def _bounded(script: str, cwd: Path) -> tuple[int, str]:
    """Run `script`; (exit code, stderr), or (-1, …) when it overran BOUND seconds."""
    env = {**os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0",
           "PATH": f"{runuser_shim(cwd / 'runuser-bin')}:{os.environ['PATH']}"}
    proc = subprocess.Popen(["bash", "-c", script], cwd=cwd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, start_new_session=True)
    try:
        _, err = proc.communicate(timeout=BOUND)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        return -1, "overran its bound"
    return proc.returncode, err


def _read_head(checkout: Path) -> tuple[int, str]:
    pieces = "".join(_block(f"{name}() {{", "}") for name in ("git_dir_odd", "repo_git"))
    script = f"set -euo pipefail\nSUDO=''\nGIT_CRED_DIR=''\n{SERVICE_USER}{pieces}repo_git \"{checkout}\" rev-parse HEAD\n"
    return _bounded(script, checkout.parent)


def _clone(tmp_path: Path) -> Path:
    seed = tmp_path / "seed"
    _git("init", "-q", "-b", "main", str(seed), cwd=tmp_path)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "one", cwd=seed)
    checkout = tmp_path / "opt-balance"
    _git("clone", "-q", str(seed), str(checkout), cwd=tmp_path)
    # A hook that is a link is no reason to refuse: no read runs a hook.
    (checkout / ".git" / "hooks" / "post-checkout").symlink_to(tmp_path / "nowhere")
    return checkout


def _fifo_head(dot: Path, tmp_path: Path) -> str:
    (dot / "HEAD").unlink()
    os.mkfifo(dot / "HEAD")
    return "HEAD is neither a file nor a folder"


def _fifo_config(dot: Path, tmp_path: Path) -> str:
    (dot / "config").unlink()
    os.mkfifo(dot / "config")
    return "config is neither a file nor a folder"


def _linked_config(dot: Path, tmp_path: Path) -> str:
    (tmp_path / "elsewhere-config").write_bytes((dot / "config").read_bytes())
    (dot / "config").unlink()
    (dot / "config").symlink_to(tmp_path / "elsewhere-config")
    return "config is neither a file nor a folder"


def _alternates(dot: Path, tmp_path: Path) -> str:
    (tmp_path / "other-objects").mkdir()
    (dot / "objects" / "info" / "alternates").write_text(f"{tmp_path / 'other-objects'}\n", encoding="utf-8")
    return "alternates names another object store"


def _a_gitfile(dot: Path, tmp_path: Path) -> str:
    dot.rename(tmp_path / "moved.git")
    dot.write_text(f"gitdir: {tmp_path / 'moved.git'}\n", encoding="utf-8")
    return ".git is not a folder"


@pytest.mark.parametrize("plant", [_fifo_head, _fifo_config, _linked_config, _alternates, _a_gitfile],
                         ids=["a-fifo-head", "a-fifo-config", "a-linked-config", "alternates", "a-gitfile"])
def test_root_reads_nothing_from_a_git_dir_that_could_hold_it_up(tmp_path: Path, plant) -> None:
    """The issue's proof: a FIFO HEAD ends the read with a refusal within its bound, not a wait. A
    plain clone (a hook that is a link included) is read as before."""
    checkout = _clone(tmp_path)
    code, err = _read_head(checkout)
    assert code == 0, err

    said = plant(checkout / ".git", tmp_path)
    code, err = _read_head(checkout)

    assert code == 1, err
    assert said in err and "reads nothing there" in err


def test_step_1_stops_the_run_before_its_first_read_of_the_git_dir() -> None:
    """repo_url_from_existing_origin reads .git/config with root's own git: the check comes first."""
    step_1 = _block("step_check() {", "}")
    asked = step_1.find('&& odd="$(git_dir_odd "$INSTALL_DIR")"; then')
    assert asked != -1, "step 1 asks git_dir_odd"
    assert asked < step_1.index("\nrepo_url_from_existing_origin\n")
    assert "exit 1" in step_1[asked : step_1.index("\nrepo_url_from_existing_origin\n")]
    assert INSTALL_SH.read_text(encoding="utf-8").count("\nrepo_url_from_existing_origin\n") == 1
