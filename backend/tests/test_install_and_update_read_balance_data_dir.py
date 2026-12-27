"""The installer's database path and the update's clean-up follow BALANCE_DATA_DIR (#2262 item 2).

The app writes into `BALANCE_DATA_DIR` when it is set (core/config.data_dir), and
scripts/database_path.sh finds the database there. install.sh's `app_database` named
backend/data/balance.db regardless, and apply_update.sh's clean-up looked for the new homes of
attachments and certificates only under backend/data, so with the variable set it said nothing had
moved and kept the old trees for ever. Both now take database_path.sh's rule.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

from tests.test_apply_update_legacy_attachments import COUNTER, DATABASE_PATH, _database, _function
from tests.test_install_remote_url import _block


def _tree(tmp: Path) -> Path:
    (tmp / "scripts").mkdir(parents=True)
    shutil.copy(DATABASE_PATH, tmp / "scripts" / "database_path.sh")
    (tmp / "backend").mkdir()
    (tmp / "backend" / ".env").write_text("OTHER=1\n", encoding="utf-8")
    # The backend's Python and the row counter, without which the clean-up keeps the old tree.
    (tmp / "backend" / "scripts").mkdir()
    shutil.copy(COUNTER, tmp / "backend" / "scripts" / COUNTER.name)
    python = tmp / "backend" / ".venv" / "bin" / "python"
    python.parent.mkdir(parents=True)
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
    python.chmod(0o755)
    return tmp


def _env(data: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k != "DATABASE_URL"}
    env["BALANCE_DATA_DIR"] = str(data)
    return env


def test_the_installer_names_the_database_database_path_sh_names(tmp_path: Path) -> None:
    tree, data = _tree(tmp_path / "opt"), tmp_path / "srv" / "balance"
    script = (
        "set -euo pipefail\nSUDO=''\n" + _block("env_value() {", "}") + _block("app_database() {", "}")
        + f'app_database "{tree}"\n'
    )
    installer = subprocess.run(["bash", "-c", script], env=_env(data), capture_output=True, text=True, timeout=30)
    resolver = subprocess.run(["bash", str(tree / "scripts" / "database_path.sh")], env=_env(data),
                              capture_output=True, text=True, timeout=30)

    assert installer.returncode == 0 and resolver.returncode == 0, installer.stderr + resolver.stderr
    assert installer.stdout.strip() == str(data / "balance.db")
    assert installer.stdout.strip() == resolver.stdout.strip()


def test_the_clean_up_finds_the_attachments_in_the_data_dir_and_removes_the_old_tree(tmp_path: Path) -> None:
    tree, data = _tree(tmp_path / "opt"), tmp_path / "srv" / "balance"
    (data / "attachments").mkdir(parents=True)
    (tree / "backend" / "storage" / "attachments").mkdir(parents=True)
    _database(data / "balance.db", rows=0)
    script = (
        "set -Eeuo pipefail\n" + f'REPO_ROOT="{tree}"\n' + 'DB_PATH="$(bash "$REPO_ROOT/scripts/database_path.sh")"\n'
        + _function("env_value") + _function("used_file_inodes") + _function("shared_inodes")
        + _function("mounts_below")
        + _function("cleanup_legacy_write_targets")
        + "cleanup_legacy_write_targets\n"
    )
    done = subprocess.run(["bash", "-c", script], cwd=tree, env=_env(data), capture_output=True, text=True, timeout=60)

    assert done.returncode == 0, done.stderr
    assert "nothing has moved" not in done.stdout, done.stdout
    assert not (tree / "backend" / "storage").exists(), done.stdout
