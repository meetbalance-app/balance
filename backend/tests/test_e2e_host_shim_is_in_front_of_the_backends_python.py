"""The E2E harnesses prove the host shim in front of the backend's python, not of `uv run` (#2165, item 5).

`scripts/e2e_local.sh`, `scripts/api_fuzz.sh` and CI's E2E job read the PATH of the LOWEST pid whose
command line names the backend. That is `uv run`, the wrapper, whose PATH starts with the shim; the
python under it, the process that runs the handlers, gets the venv in front from `uv run`. So the
proof passed whatever the python had ahead of the shim, and it hid the shim's self-exec loop (#2138).

`e2e_host_shim.sh in-front <shim-dir> <port>` reads every process of that backend, and refuses when a
directory ahead of the shim in any one's PATH holds a name the shim holds. Here a stand-in wrapper
starts a child that puts a directory of its own in front, as `uv run` puts the venv: a directory
holding `sudo` is refused, the venv's kind of directory passes.
"""

from __future__ import annotations

import os
import re
import signal
import subprocess
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SHIM = ROOT / "scripts" / "e2e_host_shim.sh"
# The wrapper starts the child with the PATH it is handed, then waits; neither ends on its own.
_WRAPPER = 'PATH="$CHILD_PATH" bash -c "sleep 30; :" child "$@" & wait'


def _install(tmp_path: Path) -> Path:
    shim_dir = tmp_path / "shim"
    subprocess.run(
        ["bash", str(SHIM), "install", str(shim_dir), str(tmp_path / "refusals.log")],
        check=True, capture_output=True, text=True,
    )
    return shim_dir


def _bin_dir(tmp_path: Path, name: str, *executables: str) -> Path:
    directory = tmp_path / name
    directory.mkdir()
    for executable in executables:
        (directory / executable).write_text("#!/bin/sh\nexit 0\n")
        (directory / executable).chmod(0o755)
    return directory


@contextmanager
def _backend(shim_dir: Path, child_path: str) -> Iterator[str]:
    """A stand-in for `uv run uvicorn …` on a port no real backend has: a wrapper whose PATH starts
    with the shim, and under it a child with `child_path`, each naming the backend's command line."""
    port = f"9{uuid.uuid4().int % 10**8:08d}"
    wrapper = subprocess.Popen(
        ["bash", "-c", _WRAPPER, "wrapper", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", port],
        env={"PATH": f"{shim_dir}:/usr/bin:/bin", "CHILD_PATH": child_path},
        start_new_session=True,
    )
    try:
        for _ in range(200):
            found = subprocess.run(
                ["pgrep", "-f", f"uvicorn app.main:app --host 127.0.0.1 --port {port}"],
                capture_output=True, text=True, check=False,
            )
            if len(found.stdout.split()) == 2:
                break
            time.sleep(0.05)
        else:
            pytest.fail("the stand-in wrapper and its child did not both start")
        yield port
    finally:
        os.killpg(wrapper.pid, signal.SIGKILL)
        wrapper.wait(timeout=10)


def _in_front(shim_dir: Path, port: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SHIM), "in-front", str(shim_dir), port],
        env={"PATH": "/usr/bin:/bin"}, capture_output=True, text=True, timeout=30, check=False,
    )


def test_a_child_that_puts_a_sudo_ahead_of_the_shim_is_refused(tmp_path: Path) -> None:
    shim_dir = _install(tmp_path)
    ahead = _bin_dir(tmp_path, "ahead", "sudo")
    with _backend(shim_dir, f"{ahead}:{shim_dir}:/usr/bin:/bin") as port:
        done = _in_front(shim_dir, port)
    assert done.returncode == 1, done.stdout + done.stderr
    assert f"sudo in {ahead}" in done.stderr


def test_the_venv_ahead_of_the_shim_passes(tmp_path: Path) -> None:
    """`uv run`'s own shape: the venv's bin, which holds no name the shim holds, then the shim."""
    shim_dir = _install(tmp_path)
    venv = _bin_dir(tmp_path, "venv-bin", "python", "uvicorn")
    with _backend(shim_dir, f"{venv}:{shim_dir}:/usr/bin:/bin") as port:
        done = _in_front(shim_dir, port)
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize(
    "child_path",
    ["/usr/bin:/bin", ":{shim}:/usr/bin:/bin"],
    ids=["a-child-without-the-shim", "an-empty-entry-ahead-of-the-shim"],
)
def test_a_child_whose_path_the_shim_cannot_be_proved_in_is_refused(tmp_path: Path, child_path: str) -> None:
    shim_dir = _install(tmp_path)
    with _backend(shim_dir, child_path.format(shim=shim_dir)) as port:
        done = _in_front(shim_dir, port)
    assert done.returncode == 1, done.stdout + done.stderr


def test_no_backend_on_the_port_is_refused(tmp_path: Path) -> None:
    done = _in_front(_install(tmp_path), f"9{uuid.uuid4().int % 10**8:08d}")
    assert done.returncode == 1
    assert "no backend process" in done.stderr


@pytest.mark.parametrize(
    "harness", ["scripts/e2e_local.sh", "scripts/api_fuzz.sh", ".github/workflows/ci.yml"]
)
def test_each_harness_proves_the_shim_with_that_check(harness: str) -> None:
    text = (ROOT / harness).read_text(encoding="utf-8")
    assert re.search(r"e2e_host_shim\.sh in-front ", text), f"{harness} does not prove the shim with in-front"
