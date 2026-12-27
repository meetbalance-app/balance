"""#2170 item 8 — apply_update.sh says what it does on --help, and refuses an argument it does not know.

The script read no argument at all, so `apply_update.sh --help` ran a whole update, as root where
root typed it. These tests run a copy of the WHOLE script (not under its own name: the suite
refuses to start a process that names it) with `id` and `git` stand-ins first on the PATH. The
stand-in git notes every call and fails, so on the old script the run stopped at its first git
call, having touched nothing; the test asks that git is never called at all.
"""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_update_stops_on_a_branch import APPLY_UPDATE


def _run(tmp_path: Path, *args: str) -> tuple[subprocess.CompletedProcess[str], Path]:
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    calls = tmp_path / "git-calls"
    (stubs / "git").write_text(f'#!/bin/sh\necho "git $*" >> "{calls}"\nexit 1\n', encoding="utf-8")
    (stubs / "id").write_text("#!/bin/sh\necho 1000\n", encoding="utf-8")
    for stub in stubs.iterdir():
        stub.chmod(0o755)
    tree = tmp_path / "install" / "scripts"
    tree.mkdir(parents=True)
    copy = tree / "updater-under-test.sh"
    shutil.copy(APPLY_UPDATE, copy)
    env = {"PATH": f"{stubs}:/usr/bin:/bin", "HOME": str(tmp_path), "LANG": "C.UTF-8"}
    proc = subprocess.run(["bash", str(copy), *args], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=30)
    return proc, calls


@pytest.mark.parametrize("flag", ["--help", "-h"])
def test_help_prints_the_usage_and_touches_nothing(tmp_path: Path, flag: str) -> None:
    proc, calls = _run(tmp_path, flag)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert proc.stdout.startswith("usage: "), proc.stdout
    assert "updating.md" in proc.stdout
    assert not calls.exists(), calls.read_text(encoding="utf-8")
    assert sorted(p.name for p in (tmp_path / "install").rglob("*")) == ["scripts", "updater-under-test.sh"]


@pytest.mark.parametrize("args", [("--dry-run",), ("main",), ("--help-me",)])
def test_an_unknown_argument_exits_2_and_touches_nothing(tmp_path: Path, args: tuple[str, ...]) -> None:
    proc, calls = _run(tmp_path, *args)
    assert proc.returncode == 2, proc.stdout + proc.stderr
    assert f"unknown argument '{args[0]}'" in proc.stderr
    assert not calls.exists(), calls.read_text(encoding="utf-8")
