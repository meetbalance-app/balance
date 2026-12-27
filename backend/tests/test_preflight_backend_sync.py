"""The preflight syncs the backend env as the user who owns it, never as root over another's (#1853).

Measured 30 September 2026: the pre-push hook runs the preflight as whoever pushes, which on the live
checkout is root, and the sync there reinstalled the project package into the venv of a service
that runs as `balance`, leaving root-owned files in it. These run the REAL sync step
(`scripts/lib/sync_backend_env.sh`) over a throwaway backend directory with a stand-in `uv` that
records which user ran it and writes a file into the venv, the way an install does. No real venv
is touched.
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

REPO_ROOT = Path(__file__).resolve().parents[2]
SYNC = REPO_ROOT / "scripts" / "lib" / "sync_backend_env.sh"

# Stands in for `uv sync`: says who ran it, and installs one file into the venv as that user.
FAKE_UV = """#!/bin/sh
id -u > .venv/synced-by
: > .venv/installed-file
"""


def _nobody() -> pwd.struct_passwd | None:
    try:
        return pwd.getpwnam("nobody")
    except KeyError:
        return None


@pytest.fixture
def tree() -> Iterator[Path]:
    """A backend directory with an empty venv and a fake `uv` beside it, in a world-readable place:
    the sync may run as another user, and pytest's own tmp_path is readable by root alone."""
    root = Path(tempfile.mkdtemp(prefix="balance-sync-"))
    try:
        root.chmod(0o755)
        (root / "bin").mkdir(mode=0o755)
        uv = root / "bin" / "uv"
        uv.write_text(FAKE_UV, encoding="utf-8")
        uv.chmod(0o755)
        (root / "backend" / ".venv").mkdir(parents=True)
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _chown_tree(path: Path, uid: int, gid: int) -> None:
    os.chown(path, uid, gid)
    for dirpath, dirnames, filenames in os.walk(path):
        for name in dirnames + filenames:
            os.chown(os.path.join(dirpath, name), uid, gid)


def _run_sync(tree: Path, path: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PATH": f"{tree / 'bin'}:{path}"}
    return subprocess.run(
        ["bash", str(SYNC), str(tree / "backend")], env=env, capture_output=True, text=True
    )


def _root_owned(venv: Path) -> list[str]:
    return sorted(str(p.relative_to(venv)) for p in venv.rglob("*") if p.stat().st_uid == 0)


def test_the_sync_runs_as_whoever_runs_it_when_they_own_the_env(tree: Path) -> None:
    proc = _run_sync(tree, os.environ.get("PATH", ""))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    synced_by = tree / "backend" / ".venv" / "synced-by"
    assert synced_by.read_text(encoding="utf-8").strip() == str(os.getuid())


@pytest.mark.skipif(os.geteuid() != 0, reason="simulates root syncing another user's venv; needs root")
@pytest.mark.skipif(_nobody() is None, reason="needs a `nobody` user to own the throwaway venv")
@pytest.mark.skipif(shutil.which("runuser") is None, reason="the owner's sync goes through runuser")
def test_root_syncs_another_users_env_as_that_user_and_leaves_no_root_file(tree: Path) -> None:
    nobody = _nobody()
    assert nobody is not None
    _chown_tree(tree / "backend", nobody.pw_uid, nobody.pw_gid)

    proc = _run_sync(tree, os.environ.get("PATH", ""))

    assert proc.returncode == 0, proc.stdout + proc.stderr
    venv = tree / "backend" / ".venv"
    assert _root_owned(venv) == [], "root wrote into a venv another user owns"
    assert (venv / "synced-by").read_text(encoding="utf-8").strip() == str(nobody.pw_uid)


@pytest.mark.skipif(os.geteuid() != 0, reason="simulates root syncing another user's venv; needs root")
@pytest.mark.skipif(_nobody() is None, reason="needs a `nobody` user to own the throwaway venv")
def test_without_runuser_root_skips_the_sync_and_says_so(tree: Path) -> None:
    path = "/usr/bin:/bin"
    if shutil.which("runuser", path=path) is not None:
        pytest.skip("runuser sits on the minimal PATH of this system; cannot hide it")
    nobody = _nobody()
    assert nobody is not None
    _chown_tree(tree / "backend", nobody.pw_uid, nobody.pw_gid)

    proc = _run_sync(tree, path)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    venv = tree / "backend" / ".venv"
    assert not (venv / "synced-by").exists(), "the sync ran although no one but root could run it"
    assert _root_owned(venv) == []
    assert "NOT synced" in proc.stdout and "nobody" in proc.stdout
