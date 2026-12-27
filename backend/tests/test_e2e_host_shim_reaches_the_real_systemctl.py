"""The E2E host shim's systemctl hands a reader's verb to the REAL systemctl, wherever the shim sits in PATH (#2138).

`uv run` puts the backend's own `.venv/bin` in front of PATH, so the shim directory the harness put first
is second by the time the backend calls `systemctl show`. The shim took its own directory off PATH only as
a prefix (`${PATH#dir:}`), found itself again and exec'd itself forever: on 6 October 2026 twenty-two of
them spun at ~18% CPU each for half an hour beside one local E2E run, and CI starts its backend the same way.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHIM = ROOT / "scripts" / "e2e_host_shim.sh"


def _install(tmp_path: Path) -> tuple[Path, Path]:
    shim_dir, log = tmp_path / "shim", tmp_path / "refusals.log"
    subprocess.run(["bash", str(SHIM), "install", str(shim_dir), str(log)], check=True, capture_output=True, text=True)
    real = tmp_path / "realbin"
    real.mkdir()
    fake = real / "systemctl"
    fake.write_text('#!/usr/bin/env bash\necho "real systemctl $*"\n')
    fake.chmod(0o755)
    return shim_dir, real


def _run(path: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["systemctl", *args], env={**os.environ, "PATH": path}, capture_output=True, text=True, timeout=10)


def test_a_read_verb_reaches_the_real_systemctl_when_another_directory_comes_first(tmp_path: Path) -> None:
    shim_dir, real = _install(tmp_path)
    venv = tmp_path / "venv-bin"
    venv.mkdir()
    done = _run(f"{venv}:{shim_dir}:{real}:/usr/bin:/bin", "show", "balance.service", "--property=ActiveState")
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "real systemctl show balance.service --property=ActiveState"


def test_a_read_verb_reaches_the_real_systemctl_when_the_shim_is_first(tmp_path: Path) -> None:
    shim_dir, real = _install(tmp_path)
    done = _run(f"{shim_dir}:{real}:/usr/bin:/bin", "is-active", "balance.service")
    assert done.stdout.strip() == "real systemctl is-active balance.service"


def test_without_a_real_systemctl_the_shim_ends_instead_of_calling_itself(tmp_path: Path) -> None:
    shim_dir, _real = _install(tmp_path)
    only_bash = tmp_path / "only-bash"
    only_bash.mkdir()
    (only_bash / "bash").symlink_to("/bin/bash")
    venv = tmp_path / "venv-bin"
    venv.mkdir()
    done = _run(f"{venv}:{shim_dir}:{only_bash}", "show", "x")
    assert done.returncode == 1
