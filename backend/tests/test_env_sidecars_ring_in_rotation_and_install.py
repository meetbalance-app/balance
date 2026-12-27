"""The rotation and the installer keep the same ring of two `.env` sidecars (#1115).

The heal has its own case in `test_heal_env_defaults.py`; these two drive the other writers:
`rotate_secret.py --auto` against the CLI harness of `test_rotate_secret_cli.py`, and the
installer's `.env` block through the fences `test_install_remote_url.py` established.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import rotate_secret
from tests.test_install_remote_url import _block
from tests.test_rotate_secret_cli import PLACEHOLDER, _make_db


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    (tmp_path / ".gitignore").write_text("**/.env\n**/.env.*\n!**/.env*.example\n")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    env_file = tmp_path / ".env"
    db_file = tmp_path / "balance.db"
    env_file.write_text(f"SECRET_KEY={PLACEHOLDER}\nDATABASE_URL=sqlite+aiosqlite:///{db_file}\n")
    _make_db(db_file, PLACEHOLDER)
    monkeypatch.setattr(rotate_secret, "ENV_FILE", env_file)
    monkeypatch.setattr(rotate_secret, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(rotate_secret, "DEFAULT_DATABASE_URL", f"sqlite+aiosqlite:///{db_file}")
    return SimpleNamespace(root=tmp_path, env=env_file, db=db_file)


def test_a_successful_rotation_leaves_a_ring_of_two_per_family(repo: SimpleNamespace) -> None:
    for stamp in ("20260901T000000Z", "20260902T000000Z"):
        (repo.root / f".env.bak.{stamp}").write_text("SECRET_KEY=old\n")
    for stamp in ("20260901T000000Z", "20260902T000000Z", "20260903T000000Z"):
        (repo.root / f".env.newkey.{stamp}").write_text("stale\n")

    assert rotate_secret.main(["--auto"]) == 0

    # Since #1115 the new copy and the new stash land in `.env-backups/` beside the file; the
    # copies from before the move lie beside the file. The ring rule counts one family across both.
    ring = repo.root / ".env-backups"
    baks = sorted(p.name for p in [*repo.root.glob(".env.bak.*"), *ring.glob(".env.bak.*")])
    assert len(baks) == 2 and ".env.bak.20260901T000000Z" not in baks, "the new copy plus the newest old one"
    assert len(list(ring.glob(".env.bak.*"))) == 1, "this rotation's copy is in the ring"
    stashes = [*repo.root.glob(".env.newkey.*"), *ring.glob(".env.newkey.*")]
    assert len(stashes) == 2, "two stale stashes stay, the oldest went"


def test_the_installer_keeps_the_newest_two_of_its_own_backups(tmp_path: Path) -> None:
    backend = tmp_path / "backend"
    backend.mkdir()
    (backend / ".env").write_text("SECRET_KEY=now\n")
    for stamp in ("20260901T000000Z", "20260902T000000Z", "20260903T000000Z"):
        (backend / f".env.bak.{stamp}").write_text("SECRET_KEY=old\n")
    script = (
        "set -euo pipefail\n"
        f'BACKEND_DIR="{backend}"\n'
        + _block('if [[ ! -f "$BACKEND_DIR/.env" ]]; then', "fi")
    )
    proc = subprocess.run(["bash", "-c", script], cwd=tmp_path, env={**os.environ}, capture_output=True, text=True)

    assert proc.returncode == 0, proc.stderr
    # Since #1115 the installer writes into `.env-backups/` and prunes THAT ring; the three copies
    # beside the file are from before the move and are the Python pruner's, on the next heal or
    # rotation — an installer that reached across would delete what it did not write.
    ring = backend / ".env-backups"
    in_ring = sorted(p.name for p in ring.glob(".env.bak.*"))
    assert len(in_ring) == 1 and in_ring[0] > ".env.bak.20260903T000000Z", "this run's copy, in the ring"
    assert len(list(backend.glob(".env.bak.*"))) == 3, "the older copies beside the file are left to the Python pruner"
    assert proc.stdout.count("pruned an older .env backup") == 0
