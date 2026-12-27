"""`deploy-review.sh` will not build or serve from the live tree (#1380).

It builds and serves from whichever checkout holds it, so run from `/opt/balance` it built into the
tree both live services run from. It now refuses that tree before it does anything. The live tree
cannot be put in a test's temp dir, so the script takes `BALANCE_LIVE_TREE` as ONE MORE tree to
refuse, an addition that cannot lift the refusal of `/opt/balance`, and that is how these tests
reach the line. Every tool the script runs after the guard is a stub on PATH that records it ran, so
nothing here can build, stop or start a server.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "frontend" / "harness" / "design" / "deploy-review.sh"
_TOOLS = ("git", "npm", "node", "ss", "setsid", "curl", "python3")


@pytest.fixture
def clone(tmp_path: Path) -> Path:
    """A checkout-shaped tree holding the script, and a recording stub for every tool it runs."""
    design = tmp_path / "tree" / "frontend" / "harness" / "design"
    design.mkdir(parents=True)
    shutil.copy(SCRIPT, design / SCRIPT.name)
    stubs = tmp_path / "bin"
    stubs.mkdir()
    for tool in _TOOLS:
        (stubs / tool).write_text(f'#!/usr/bin/env bash\necho {tool} >> "$TOOLS_RAN"\n')
        (stubs / tool).chmod(0o755)
    return tmp_path


def _run(clone: Path, **extra: str) -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items() if key != "BALANCE_LIVE_TREE"}
    env |= {
        "PATH": f"{clone / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}",
        "TOOLS_RAN": str(clone / "tools.ran"),
        **extra,
    }
    return subprocess.run(
        ["bash", str(clone / "tree" / "frontend" / "harness" / "design" / SCRIPT.name)],
        env=env, capture_output=True, text=True, timeout=30,
    )


def test_the_live_tree_is_refused_before_anything_runs(clone: Path) -> None:
    proc = _run(clone, BALANCE_LIVE_TREE=str(clone / "tree"))

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "is the live tree" in proc.stderr
    assert not (clone / "tools.ran").exists()


def test_another_clone_gets_past_the_guard(clone: Path) -> None:
    """The twin: a tree that is not live passes the guard and stops where a bare clone must, at the
    missing harness config, so the refusal above is about the tree and not about every tree."""
    proc = _run(clone)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "is the live tree" not in proc.stderr
    assert "no harness/design/local.config.json" in proc.stderr
    assert not (clone / "tools.ran").exists()
