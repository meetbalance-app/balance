"""The shipped systemd units must stay hardened (non-root + sandboxed + loopback backend).

This runs the repo's `scripts/check_systemd_hardening.py` guard so the assertion is enforced by
the existing CI pytest job — it can never silently regress. See
docs/rules/security.md.
"""

from __future__ import annotations

import importlib.util
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
CHECK_SCRIPT = REPO_ROOT / "scripts" / "check_systemd_hardening.py"


def test_systemd_units_are_hardened() -> None:
    assert CHECK_SCRIPT.exists(), f"missing {CHECK_SCRIPT}"
    result = subprocess.run(
        [sys.executable, str(CHECK_SCRIPT)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr


#: The two paths every install has before the unit first starts: `install.sh` writes `.env`
#: unconditionally and the data directory is made on the first migration.
PATHS_EVERY_INSTALL_HAS = {"/opt/balance/backend/data", "/opt/balance/backend/.env"}


def test_a_mandatory_readwrite_path_is_one_every_install_has() -> None:
    """systemd refuses to start a unit over a `ReadWritePaths` entry that does not exist.

    Measured on 20 September 2026 (PR #1243, the fresh-install container job): the unit listed
    `backend/.env-backups`, the installer created it only when backing up an existing `.env`, and
    every fresh install failed at first start. An entry is therefore either one of the two paths
    every install has by construction, or prefixed `-` (ignore when absent) so the service starts
    and the code behind it falls back — never a third mandatory path on the strength of a
    `mkdir` somebody remembers to add.
    """
    unit = REPO_ROOT / "backend" / "balance.service"
    tokens = [
        token
        for line in unit.read_text(encoding="utf-8").splitlines()
        if line.startswith("ReadWritePaths=")
        for token in line.split("=", 1)[1].split()
    ]
    assert tokens, "the unit lists no ReadWritePaths"
    mandatory = {token for token in tokens if not token.startswith("-")}
    assert mandatory <= PATHS_EVERY_INSTALL_HAS, (
        f"mandatory ReadWritePaths the installer is not known to create: "
        f"{sorted(mandatory - PATHS_EVERY_INSTALL_HAS)} — prefix them `-` or prove the install makes them"
    )


# ── A root job runs no file the service user can rewrite (#1930) ─────────────────────────────────
#: The off-site unit as it shipped before #1930: root, and the script in the tree.
ROOT_UNIT_RUNNING_THE_TREE = """[Unit]
Description=Balance — copy the latest auto-backup off-host

[Service]
Type=oneshot
WorkingDirectory=/opt/balance
ExecStart=/usr/bin/env bash /opt/balance/scripts/backup_offsite.sh
"""


def _checker() -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_systemd_hardening", CHECK_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_a_root_unit_that_runs_a_file_the_service_user_owns_is_refused(tmp_path: Path) -> None:
    """The checker run on a tree whose off-site unit is the one that shipped before #1930."""
    for part in ("scripts/check_systemd_hardening.py", "backend/balance.service",
                 "frontend/balance-frontend.service", "backend/app/core/frontend_env.py"):
        (tmp_path / part).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO_ROOT / part if part != "scripts/check_systemd_hardening.py" else CHECK_SCRIPT, tmp_path / part)
    units = tmp_path / "deploy" / "systemd"
    shutil.copytree(REPO_ROOT / "deploy" / "systemd", units)
    (units / "balance-backup-offsite.service").write_text(ROOT_UNIT_RUNNING_THE_TREE, encoding="utf-8")

    result = subprocess.run(
        [sys.executable, str(tmp_path / "scripts" / "check_systemd_hardening.py")],
        capture_output=True, text=True, check=False,
    )

    assert result.returncode == 1, result.stdout
    assert (
        "balance-backup-offsite.service: runs as root and its ExecStart runs "
        "`/opt/balance/scripts/backup_offsite.sh`, a file the service user can rewrite"
    ) in result.stdout


@pytest.mark.parametrize(
    ("service", "refused"),
    [
        ("ExecStart=/opt/balance/scripts/x.sh", True),
        ("User=root\nExecStart=/opt/balance/scripts/x.sh", True),
        ("ExecStartPre=-/usr/bin/env bash /opt/balance/scripts/x.sh\nExecStart=/usr/bin/true", True),
        ("WorkingDirectory=/opt/balance\nExecStart=/usr/bin/env bash scripts/x.sh", True),
        ("ExecStart=/opt/balance/backend/.venv/bin/python -m scripts.x", True),
        # Past an option's argument or a wrapper the parse does not know (#1930, the review): any word
        # under the tree is refused.
        ("ExecStart=/usr/bin/nice -n 10 /opt/balance/scripts/x.sh", True),
        ("ExecStart=/usr/bin/env -u FOO bash /opt/balance/scripts/x.sh", True),
        ("ExecStart=/usr/bin/flock /tmp/l /opt/balance/scripts/x.sh", True),
        ("ExecStart=/usr/local/bin/tool --script=/opt/balance/scripts/x.sh", True),
        ("ExecStart=/bin/sh -c 'exec /opt/balance/scripts/x.sh'", True),
        # A path spelled another way, and a relative word from a working directory in the tree behind a
        # wrapper the parse does not know (#1930, the second review); the default directory is /.
        ("ExecStart=/opt//balance/scripts/x.sh", True),
        ("ExecStart=/opt/x/../balance/scripts/x.sh", True),
        ("WorkingDirectory=/opt/balance\nExecStart=/usr/bin/nice -n 10 scripts/x.sh", True),
        ("WorkingDirectory=/opt/balance\nExecStart=/usr/bin/flock /tmp/l scripts/x.sh", True),
        ("WorkingDirectory=/opt/balance\nExecStart=/usr/bin/env -u FOO bash scripts/x.sh", True),
        ("WorkingDirectory=/opt/balance\nExecStart=/usr/bin/timeout 60 scripts/x.sh", True),
        ("ExecStart=/usr/bin/flock /tmp/l opt/balance/scripts/x.sh", True),
        ("User=balance\nExecStart=/usr/bin/env bash /opt/balance/scripts/x.sh", False),
        ("ExecStart=/usr/local/sbin/balance-backup-offsite /opt/balance", False),
        ("WorkingDirectory=/opt/balance\nExecStart=/usr/local/sbin/balance-backup-offsite /opt/balance", False),
        ("ExecStart=/usr/local/sbin/balance-local-tls renew --dir /etc/balance/tls --restart x.service", False),
    ],
    ids=["file", "user-root", "env-bash-pre", "relative", "venv", "nice-n", "env-u", "flock", "option-value",
         "sh-c", "double-slash", "dot-dot", "nice-rel", "flock-rel", "env-u-rel", "timeout-rel", "rel-from-root",
         "as-balance", "root-copy", "root-copy-in-tree", "relative-outside-tree"],
)
def test_what_a_root_unit_may_run(tmp_path: Path, service: str, refused: bool) -> None:
    unit = tmp_path / "balance-example.service"
    unit.write_text(f"[Unit]\nDescription=x\n\n[Service]\nType=oneshot\n{service}\n", encoding="utf-8")

    assert bool(_checker().check_root_runs(unit)) is refused


def test_a_relative_file_is_named_from_the_working_directory_and_a_number_is_no_file(tmp_path: Path) -> None:
    unit = tmp_path / "balance-example.service"
    unit.write_text(
        "[Unit]\nDescription=x\n\n[Service]\nWorkingDirectory=/opt/balance\nExecStart=/usr/bin/nice -n 10 scripts/x.sh\n",
        encoding="utf-8",
    )

    [problem] = _checker().check_root_runs(unit)

    assert "runs `/opt/balance/scripts/x.sh`" in problem, problem


def test_the_shipped_off_site_unit_runs_as_root_from_root_s_own_copy() -> None:
    """Root, for root's rclone.conf; the program is the copy install.sh puts in /usr/local/sbin."""
    unit = REPO_ROOT / "deploy" / "systemd" / "balance-backup-offsite.service"
    lines = [line.strip() for line in unit.read_text(encoding="utf-8").splitlines()]
    assert not any(line.startswith("User=") for line in lines)
    assert "ExecStart=/usr/local/sbin/balance-backup-offsite /opt/balance" in lines
    assert _checker().check_root_runs(unit) == []
