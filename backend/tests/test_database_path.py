"""#1930 — `scripts/database_path.sh` finds the database the way install.sh's `app_database` does.

The update's copy and the restore after a failed one reach the database through this helper, and
the installer's copy and its `detect_update` through `app_database`. Each case writes a
backend/.env, runs the helper in a tree of its own, and runs the installer's own reading of
DATABASE_URL — `app_database`, cut out of install.sh — over the same file: the two must name the
same path. Beyond the installer's reading the
helper also takes DATABASE_URL and BALANCE_DATA_DIR from the environment, as the app's settings do.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_install_remote_url import _block

REPO_ROOT = Path(__file__).resolve().parents[2]
HELPER = REPO_ROOT / "scripts" / "database_path.sh"


def _tree(tmp_path: Path, env_file: str | None) -> Path:
    tree = tmp_path / "opt-balance"
    (tree / "backend").mkdir(parents=True)
    (tree / "scripts").mkdir()
    shutil.copy(HELPER, tree / "scripts" / "database_path.sh")
    if env_file is not None:
        (tree / "backend" / ".env").write_text(env_file, encoding="utf-8")
    return tree


def _clean_env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "BALANCE_DATA_DIR")}
    return {**env, **extra}


def _helper(tree: Path, **extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(tree / "scripts" / "database_path.sh")],
        env=_clean_env(**extra), capture_output=True, text=True, timeout=30,
    )


def _env_value() -> str:
    """install.sh's reader of an env file, which `app_database` calls (#2221); nothing before it."""
    text = (REPO_ROOT / "install.sh").read_text(encoding="utf-8")
    return _block("env_value() {", "}") if "\nenv_value() {\n" in text else ""


def _installer(tree: Path) -> str:
    """The database the installer copies first and `detect_update` looks for, over the same tree."""
    script = 'set -euo pipefail\nSUDO=""\n' + _env_value() + _block("app_database() {", "}") + f'app_database "{tree}"\n'
    return subprocess.run(["bash", "-c", script], env=_clean_env(), capture_output=True, text=True, check=True).stdout.strip()


@pytest.mark.parametrize(
    ("env_file", "expected"),
    [
        (None, "{backend}/data/balance.db"),
        ("SECRET_KEY=x\n", "{backend}/data/balance.db"),
        ("DATABASE_URL=sqlite+aiosqlite:///./data/other.db\n", "{backend}/./data/other.db"),
        ("DATABASE_URL=sqlite+aiosqlite:////srv/ledger/balance.db\n", "/srv/ledger/balance.db"),
        ('DATABASE_URL="sqlite+aiosqlite:////srv/quoted.db"  # moved in May\n', "/srv/quoted.db"),
        ("DATABASE_URL=sqlite:////srv/first.db\nDATABASE_URL=sqlite:////srv/last.db\n", "/srv/last.db"),
        ("DATABASE_URL=sqlite+aiosqlite:////srv/x.db?mode=rwc\n", "/srv/x.db"),
    ],
    ids=["no-env", "no-line", "relative", "absolute", "quoted-commented", "last-line", "query"],
)
def test_the_helper_names_the_database_the_installer_reads(tmp_path: Path, env_file: str | None, expected: str) -> None:
    tree = _tree(tmp_path, env_file)

    proc = _helper(tree)

    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == expected.format(backend=tree / "backend")
    assert proc.stdout.strip() == _installer(tree)


def test_a_database_that_is_not_sqlite_has_no_path(tmp_path: Path) -> None:
    tree = _tree(tmp_path, "DATABASE_URL=postgresql+asyncpg://balance@db/balance\n")

    proc = _helper(tree)

    assert proc.returncode == 1
    assert proc.stdout == ""
    assert _installer(tree) == ""


def test_the_environment_goes_before_the_file_as_in_the_app(tmp_path: Path) -> None:
    tree = _tree(tmp_path, "DATABASE_URL=sqlite:////srv/in-the-file.db\n")

    assert _helper(tree, DATABASE_URL="sqlite+aiosqlite:////srv/in-the-env.db").stdout.strip() == "/srv/in-the-env.db"


def test_a_data_directory_elsewhere_holds_the_default_database(tmp_path: Path) -> None:
    tree = _tree(tmp_path, None)

    assert _helper(tree, BALANCE_DATA_DIR="/srv/data").stdout.strip() == "/srv/data/balance.db"
