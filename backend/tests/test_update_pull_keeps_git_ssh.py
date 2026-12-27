"""#2170 item 7 — the update's pull keeps the ssh program GIT_SSH names.

The pull step builds its ssh command so it can add BatchMode (#2084): GIT_SSH_COMMAND, else
core.sshCommand, else plain `ssh`. Handing git that command as GIT_SSH_COMMAND outranks GIT_SSH,
so an operator who set GIT_SSH (and no core.sshCommand) pulled with plain ssh and the wrong key.
Git's own order is GIT_SSH_COMMAND, then core.sshCommand, then GIT_SSH, then ssh. These tests run
the REAL pull step of apply_update.sh on both update channels against an ssh remote, with a
stand-in for each ssh that notes how it was called and refuses, as a host without the key does.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_progress_during_long_steps import _pull_step, _update_script, _update_tree

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is not installed")

# Notes its arguments beside itself, then refuses as ssh does without a key.
NOTING_SSH = """#!/bin/bash
printf '%s\\n' "$@" > "$(dirname "$0")/$(basename "$0").args"
echo "Permission denied (publickey)." >&2
exit 255
"""


def _stub(folder: Path, name: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    stub = folder / name
    stub.write_text(NOTING_SSH, encoding="utf-8")
    stub.chmod(0o755)
    return stub


def _pull(tmp: Path, channel: str, extra_env: dict[str, str], ssh_command: str | None = None) -> tuple[int, str, Path]:
    tree = _update_tree(tmp)
    env = {"PATH": f"{tmp / 'path'}:/usr/local/bin:/usr/bin:/bin", "HOME": str(tmp), "LANG": "C.UTF-8",
           "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", **extra_env}

    def git(*args: str) -> None:
        subprocess.run(["git", "-C", str(tree), *args], env={**env, "GIT_TERMINAL_PROMPT": "0"}, check=True, capture_output=True)

    git("init", "-q", "-b", "main")
    git("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-q", "--allow-empty", "-m", "start")
    git("config", "branch.main.remote", "origin")
    git("config", "branch.main.merge", "refs/heads/main")
    git("remote", "add", "origin", "ssh://git@203.0.113.7/balance.git")
    if ssh_command is not None:
        git("config", "core.sshCommand", ssh_command)
    script = _update_script(tree, _pull_step(channel) + "step_done\n")
    proc = subprocess.run(["bash", str(script)], cwd=tree, env=env, capture_output=True, text=True, timeout=60)
    return proc.returncode, proc.stdout + proc.stderr, tree


@pytest.mark.parametrize("channel", ["", "main"], ids=["releases", "main"])
def test_a_git_ssh_program_is_the_ssh_the_pull_runs(tmp_path: Path, channel: str) -> None:
    plain = _stub(tmp_path / "path", "ssh")
    wrapper = _stub(tmp_path / "deploy key", "ssh-with-key")  # a space in its path, as an operator may have
    code, out, _ = _pull(tmp_path, channel, {"GIT_SSH": str(wrapper)})
    assert code != 0, out
    assert not Path(f"{plain}.args").exists(), "plain ssh ran instead of the program GIT_SSH names"
    args = Path(f"{wrapper}.args").read_text(encoding="utf-8").splitlines()
    assert "BatchMode=yes" in args, args
    assert "git@203.0.113.7" in args, args


def test_core_ssh_command_still_wins_over_git_ssh_as_in_git(tmp_path: Path) -> None:
    configured = _stub(tmp_path / "configured", "ssh")
    wrapper = _stub(tmp_path / "other", "ssh-with-key")
    code, out, _ = _pull(tmp_path, "main", {"GIT_SSH": str(wrapper)}, ssh_command=f"{configured} -i /etc/balance/deploy-key/id_ed25519")
    assert code != 0, out
    assert not Path(f"{wrapper}.args").exists()
    args = Path(f"{configured}.args").read_text(encoding="utf-8").splitlines()
    assert args[:2] == ["-i", "/etc/balance/deploy-key/id_ed25519"] and "BatchMode=yes" in args, args


def test_without_any_of_them_the_pull_runs_plain_ssh_in_batch_mode(tmp_path: Path) -> None:
    plain = _stub(tmp_path / "path", "ssh")
    code, out, _ = _pull(tmp_path, "main", {})
    assert code != 0, out
    args = Path(f"{plain}.args").read_text(encoding="utf-8").splitlines()
    assert "BatchMode=yes" in args, args
