"""The coverage shards combine into one measurement when each ran in a different checkout.

CI's coverage shards run on the self-hosted runner's slots, and every slot checks the repository
out under its own path (`/opt/gh-runner/slot-<n>/_work/...`); the `backend` job that combines them
runs in yet another slot. With absolute paths in the data files, `coverage combine` kept one copy
of every source file per slot: the report either stopped at "No source for code" for a slot whose
checkout was gone, or counted each slot's quarter of the suite as a separate file and measured 74%
against the floor of 91. Every push to main on the runner went red that way on 14 October 2026.
On GitHub-hosted runners every job checks out under the same path, which is why it never showed.

This runs the live `[tool.coverage.*]` configuration of backend/pyproject.toml in two copies of a
small `app` package under different absolute paths, deletes both, and combines and reports in a
third: the merge has to see one file, measured by both shards together.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

PYPROJECT = Path(__file__).resolve().parents[1] / "pyproject.toml"

MODULE = """\
def first(x):
    if x:
        return 1
    return 2


def second(x):
    if x:
        return 3
    return 4
"""

# Each shard exercises one half of the module: alone it measures half, combined all of it.
SHARD_CALLS = {
    "a": "from app.calc import first\nfirst(True)\nfirst(False)\n",
    "b": "from app.calc import second\nsecond(True)\nsecond(False)\n",
}


def _env(data_file: Path) -> dict[str, str]:
    # This test may itself run under pytest-cov: its variables must not reach the child processes.
    env = {k: v for k, v in os.environ.items() if not k.startswith(("COV_CORE_", "COVERAGE_"))}
    env["COVERAGE_FILE"] = str(data_file)
    return env


def _coverage(cwd: Path, data_file: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "coverage", *args],
        cwd=cwd,
        env=_env(data_file),
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )


def _checkout(root: Path) -> Path:
    backend = root / "_work" / "balance" / "balance" / "backend"
    (backend / "app").mkdir(parents=True)
    (backend / "app" / "__init__.py").write_text("", encoding="utf-8")
    (backend / "app" / "calc.py").write_text(MODULE, encoding="utf-8")
    return backend


def test_shards_from_different_checkouts_combine_into_one_measurement(tmp_path: Path) -> None:
    rcfile = f"--rcfile={PYPROJECT}"
    data = tmp_path / "data"
    data.mkdir()

    for slot, calls in SHARD_CALLS.items():
        backend = _checkout(tmp_path / f"slot-{slot}")
        (backend / "shard.py").write_text(calls, encoding="utf-8")
        ran = _coverage(backend, data / f".coverage.shard-{slot}", "run", rcfile, "shard.py")
        assert ran.returncode == 0, ran.stderr

    # The shards' checkouts are not there when the combining job runs (another slot, or cleaned).
    for slot in SHARD_CALLS:
        shutil.rmtree(tmp_path / f"slot-{slot}")

    combiner = _checkout(tmp_path / "slot-c")
    combined = data / ".coverage"
    shards = sorted(str(p) for p in data.glob(".coverage.shard-*"))
    merged = _coverage(combiner, combined, "combine", rcfile, *shards)
    assert merged.returncode == 0, merged.stderr

    report = _coverage(combiner, combined, "report", rcfile, "--fail-under=0", "--show-missing")
    assert report.returncode == 0, report.stdout + report.stderr
    rows = [line for line in report.stdout.splitlines() if "calc.py" in line]
    assert len(rows) == 1, report.stdout
    assert rows[0].split()[0] == os.path.join("app", "calc.py"), report.stdout

    total = _coverage(
        combiner, combined, "report", rcfile, "--fail-under=0", "--format=total", "--precision=2"
    )
    assert total.returncode == 0, total.stdout + total.stderr
    assert total.stdout.strip() == "100.00", report.stdout
