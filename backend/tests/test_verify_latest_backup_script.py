"""How `scripts/verify_latest_backup.sh` starts the restore drill (#1364).

THE VENV'S PYTHON, NEVER `uv run`. The weekly unit runs the script as `balance`, and a bare
`uv run` syncs the environment first: on a box whose `balance_backend-*.dist-info` was owned by
root it failed with Permission denied, on every run from 21 September on, and the fix that made the
script call `.venv/bin/python` had nothing to stop a later edit from undoing it. These tests run the
REAL script in a repo-shaped tree (it finds `backend/` from its own path). The tree holds a stub
`backend/.venv/bin/python` that records how it was called, and a stub `uv` on `PATH` that fails the
way the box did. A script that went back to `uv run` reaches the failing stub and exits 1.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "verify_latest_backup.sh"


@pytest.fixture
def fake_tree(tmp_path: Path) -> Path:
    """The script in place, two daily snapshots (the newest is the one to drill), a stub venv
    Python and a stub `uv` that must never run."""
    (tmp_path / "scripts").mkdir()
    shutil.copy(SCRIPT, tmp_path / "scripts" / "verify_latest_backup.sh")
    auto = tmp_path / "backend" / "data" / "backups" / "auto"
    auto.mkdir(parents=True)
    (auto / "balance_20260901.db").write_bytes(b"older")
    (auto / "balance_20260915.db").write_bytes(b"newest")
    os.utime(auto / "balance_20260901.db", (1, 1))
    venv_bin = tmp_path / "backend" / ".venv" / "bin"
    venv_bin.mkdir(parents=True)
    # Records its working directory and arguments, then exits with $PY_EXIT (0 unless a test
    # makes the drill fail).
    python = venv_bin / "python"
    python.write_text(
        "#!/usr/bin/env bash\n"
        'printf \'%s\\n\' "$PWD" "$@" > "$PY_ARGS"\n'
        'exit "${PY_EXIT:-0}"\n'
    )
    python.chmod(0o755)
    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    uv = stub_bin / "uv"
    uv.write_text(
        "#!/usr/bin/env bash\n"
        'touch "$UV_RAN"\n'
        "echo 'error: failed to remove balance_backend-0.1.0.dist-info/INSTALLER: "
        "Permission denied' >&2\n"
        "exit 2\n"
    )
    uv.chmod(0o755)
    return tmp_path


def _run(fake_tree: Path, **extra: str) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "PATH": f"{fake_tree / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}",
        "PY_ARGS": str(fake_tree / "python.args"),
        "UV_RAN": str(fake_tree / "uv.ran"),
        **extra,
    }
    return subprocess.run(
        ["bash", str(fake_tree / "scripts" / "verify_latest_backup.sh")],
        env=env, capture_output=True, text=True,
    )


def test_the_drill_runs_on_the_venv_python_and_never_through_uv(fake_tree: Path) -> None:
    proc = _run(fake_tree)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "[backup-verify] OK" in proc.stdout
    assert not (fake_tree / "uv.ran").exists(), "the script called uv"
    cwd, *args = (fake_tree / "python.args").read_text().splitlines()
    assert Path(cwd).resolve() == (fake_tree / "backend").resolve()
    newest = fake_tree / "backend" / "data" / "backups" / "auto" / "balance_20260915.db"
    assert args == ["-m", "scripts.restore_drill", "--db-path", str(newest)]


def test_a_drill_that_fails_fails_the_script(fake_tree: Path) -> None:
    proc = _run(fake_tree, PY_EXIT="1")

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "[backup-verify] FAILED" in proc.stdout
    assert "[backup-verify] OK" not in proc.stdout


def test_the_unit_carries_no_uv_cache_for_a_script_that_never_runs_uv() -> None:
    """The weekly unit gave uv a cache directory (#564) because the script ended in `uv run`. The
    script runs the venv's Python now, so the lines were dead — and a dead line that says the
    script uses uv is the next reader's reason to put `uv run` back."""
    unit = (REPO / "deploy" / "systemd" / "balance-backup-verify.service").read_text(encoding="utf-8")
    assert "UV_CACHE_DIR" not in unit
    assert "CacheDirectory" not in unit


def test_the_unit_says_the_drill_works_beside_the_copy() -> None:
    """The unit said the drill's scratch went to /tmp (#2171, item 1); the drill works beside the
    copy it opens (`run_restore_drill`, `test_restore_drill.py`), a plain one as an encrypted one."""
    unit = (REPO / "deploy" / "systemd" / "balance-backup-verify.service").read_text(encoding="utf-8")
    comment = " ".join(line.lstrip("#").strip() for line in unit.splitlines() if line.startswith("#"))
    scratch = comment.split("its scratch work (", 1)[1].split(")", 1)[0]

    assert scratch.startswith("a hidden folder beside the copy it drills, under backend/data/backups/auto/")
