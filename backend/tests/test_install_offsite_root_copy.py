"""#1930 — the installer gives the off-site backup a root-owned copy of its script, and moves a unit onto it.

`balance-backup-offsite.service` runs as root (root's rclone.conf holds the crypt password) and ran
`/opt/balance/scripts/backup_offsite.sh`, a file the service user owns and can rewrite. install.sh
now puts a root-owned copy in /usr/local/sbin on every run, as it does the TLS tool, and a unit an
operator set up by hand before is pointed at that copy with its destination lines left as they were.

These run the REAL block of install.sh, cut out from its first line to the `fi` that closes it,
with /usr/local/sbin and /etc/systemd/system moved under the test's directory, `install` stripped
of the owner it cannot give outside root, and `systemctl` recording its calls.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from tests.test_install_remote_url import _block

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "backup_offsite.sh"

#: The unit as an operator installed it before #1930, with the destination they wrote in.
SET_UP_BY_HAND = """[Service]
Type=oneshot
WorkingDirectory=/opt/balance
Environment=BALANCE_BACKUP_RCLONE=vault:bucket/balance
ExecStart=/usr/bin/env bash /opt/balance/scripts/backup_offsite.sh
Nice=10
"""


def _run(tmp_path: Path, unit: str | None) -> tuple[subprocess.CompletedProcess[str], Path, Path, list[str]]:
    """Run the block; returns it, the unit's path, the copy's path and the systemctl calls."""
    sbin, units, root_dir = tmp_path / "sbin", tmp_path / "units", tmp_path / "opt-balance"
    for folder in (sbin, units, root_dir / "scripts"):
        folder.mkdir(parents=True)
    shutil.copy(SCRIPT, root_dir / "scripts" / "backup_offsite.sh")
    unit_file = units / "balance-backup-offsite.service"
    if unit is not None:
        unit_file.write_text(unit, encoding="utf-8")
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    calls = tmp_path / "systemctl.log"
    for name, body in (
        ("install", 'args=(); while [ $# -gt 0 ]; do case "$1" in -o|-g) shift ;; *) args+=("$1") ;; esac; shift; done\n'
                    'exec /usr/bin/install "${args[@]}"\n'),
        ("systemctl", f'echo "$*" >> "{calls}"\n'),
    ):
        (stubs / name).write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
        (stubs / name).chmod(0o755)
    block = _block('OFFSITE_TOOL="/usr/local/sbin/balance-backup-offsite"', "fi")
    block = block.replace("/usr/local/sbin/", f"{sbin}/").replace("/etc/systemd/system/", f"{units}/")
    # Root's copy of the tree's files, taken before the hardening step (#2190), is the tree itself here.
    script = f'set -euo pipefail\nSUDO=""\nROOT_DIR="{root_dir}"\nFROM_TREE="{root_dir}"\n' + block
    proc = subprocess.run(
        ["bash", "-c", script], env={**os.environ, "PATH": f"{stubs}:/usr/bin:/bin"},
        capture_output=True, text=True, timeout=30,
    )
    return proc, unit_file, sbin / "balance-backup-offsite", calls.read_text().splitlines() if calls.exists() else []


def test_a_unit_set_up_by_hand_runs_root_s_copy_and_keeps_its_destination(tmp_path: Path) -> None:
    proc, unit, copy, calls = _run(tmp_path, SET_UP_BY_HAND)

    assert proc.returncode == 0, proc.stderr
    assert copy.read_bytes() == SCRIPT.read_bytes()
    assert oct(copy.stat().st_mode & 0o777) == "0o755"
    lines = unit.read_text(encoding="utf-8").splitlines()
    assert f"ExecStart={copy} {tmp_path / 'opt-balance'}" in lines
    assert "Environment=BALANCE_BACKUP_RCLONE=vault:bucket/balance" in lines, "the operator's destination stays"
    assert not any("scripts/backup_offsite.sh" in line for line in lines)
    assert calls == ["daemon-reload"]


def test_without_an_off_site_unit_only_the_copy_is_put_in_place(tmp_path: Path) -> None:
    proc, unit, copy, calls = _run(tmp_path, None)

    assert proc.returncode == 0, proc.stderr
    assert copy.read_bytes() == SCRIPT.read_bytes()
    assert not unit.exists(), "off-site backup is never switched on for the operator"
    assert calls == []


def test_a_unit_that_runs_the_copy_already_is_left_alone(tmp_path: Path) -> None:
    moved = SET_UP_BY_HAND.replace(
        "ExecStart=/usr/bin/env bash /opt/balance/scripts/backup_offsite.sh",
        "ExecStart=/usr/local/sbin/balance-backup-offsite /opt/balance",
    )

    proc, unit, _copy, calls = _run(tmp_path, moved)

    assert proc.returncode == 0, proc.stderr
    assert unit.read_text(encoding="utf-8") == moved
    assert calls == []
