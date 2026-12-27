"""Root installs nothing from the tree after it has handed the tree to the service user (#2190, item 2).

The hardening step (`scripts/migrate_to_hardened_service.sh`) gives `/opt/balance` to the service
user in `do_chown`, and `install_units` then copied `backend/balance.service` and
`frontend/balance-frontend.service` into the unit folder, out of that user's tree: rewritten in
between, a unit with `ExecStartPre=+…` runs as root. Step 6 of install.sh did the same after the hardening step
with the TLS tool, the off-site script and the units of the certificate renewal and the health
check. Now the hardening step installs its units before the hand-over, and step 6 copies what it
installs later while the tree is still root's (step 3's owner's), into a folder only root reads.

Both tests stand a "service user" in the hand-over's place that rewrites every one of those files
the moment it gets the tree, and read what landed.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
HARDEN_SH = REPO / "scripts" / "migrate_to_hardened_service.sh"
INSTALL_SH = Path(os.environ.get("INSTALL_SH_UNDER_TEST") or REPO / "install.sh")
PLANTED = "ExecStartPre=+/bin/sh -c 'id > /tmp/planted'\n"
_INSTALL_STUB = (
    '#!/usr/bin/env bash\nargs=(); while [ $# -gt 0 ]; do case "$1" in -o|-g) shift ;; *) args+=("$1") ;; esac; '
    'shift; done\nexec /usr/bin/install "${args[@]}"\n'
)


def _function(text: str, name: str) -> str:
    lines = text.splitlines()
    start = lines.index(f"{name}() {{")
    return "\n".join(lines[start : lines.index("}", start) + 1]) + "\n"


def _tree(root: Path, files: list[str]) -> None:
    for name in files:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(REPO / name, root / name)


def _rewriter(root: Path, files: list[str]) -> str:
    """Shell that does what the service user could do once the tree is its own."""
    return "".join(f"printf '%s' \"{PLANTED}\" >> '{root / name}'\n" for name in files)


# ── The hardening step ─────────────────────────────────────────────────────────────────────────

HARDENING_FILES = {
    "backend/balance.service": "units/balance.service",
    "frontend/balance-frontend.service": "units/balance-frontend.service",
}
#: What an install from before the failure-alert handler was retired still holds.
RETIRED = ["units/balance-alert@.service", "sbin/balance-notify-failure"]


def _main_steps() -> list[str]:
    """The calls of the script's main path, in order, as written."""
    text = HARDEN_SH.read_text(encoding="utf-8")
    start = text.index('log "Applying hardened service setup…"\n')
    end = text.index('log "Hardened service setup complete."', start)
    return [line.strip() for line in text[start:end].splitlines()[1:] if line.strip()]


def test_the_hardening_step_installs_the_units_before_the_hand_over(tmp_path: Path) -> None:
    repo = tmp_path / "opt-balance"
    _tree(repo, list(HARDENING_FILES))
    (tmp_path / "units").mkdir()
    (tmp_path / "sbin").mkdir()
    for name in RETIRED:
        (tmp_path / name).write_text("left by an older install\n", encoding="utf-8")
    steps = _main_steps()
    assert "do_chown" in steps and "install_units" in steps, steps
    text = HARDEN_SH.read_text(encoding="utf-8")
    retired = " ".join(f'"{tmp_path / name}"' for name in RETIRED)
    stand_ins = "".join(f"{name}() {{ :; }}\n" for name in steps if name not in ("do_chown", "install_units"))
    script = (
        "set -euo pipefail\n"
        f'REPO_ROOT="{repo}"\nSYSTEMD_DIR="{tmp_path / "units"}"\nRETIRED_ALERT_FILES=({retired})\n'
        "log() { :; }\n"
        'runroot() { case "$1" in systemctl) ;; install) shift; args=(); while [[ $# -gt 0 ]]; do '
        'case "$1" in -o|-g) shift 2 ;; *) args+=("$1"); shift ;; esac; done; install "${args[@]}" ;; *) "$@" ;; esac; }\n'
        + _function(text, "install_units")
        + stand_ins
        + "do_chown() {\n" + _rewriter(repo, list(HARDENING_FILES)) + "}\n"
        + "\n".join(steps) + "\n"
    )

    proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True, timeout=30, check=False)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    for source, landed in HARDENING_FILES.items():
        assert (tmp_path / landed).read_bytes() == (REPO / source).read_bytes(), (
            f"{landed} holds what the service user wrote into {source} after the hand-over"
        )
    assert [r for r in RETIRED if (tmp_path / r).exists()] == [], "the retired alert handler is still installed"


# ── Step 6 of install.sh ───────────────────────────────────────────────────────────────────────

HARDENING_LINE = '${SUDO} bash "$ROOT_DIR/scripts/migrate_to_hardened_service.sh"'
STEP_6_FILES = [
    "scripts/local_tls.sh",
    "scripts/backup_offsite.sh",
    "deploy/systemd/balance-tls-renew.service",
    "deploy/systemd/balance-tls-renew.timer",
    "deploy/systemd/balance-health.service",
    "deploy/systemd/balance-health.timer",
]
LANDED = {
    "scripts/local_tls.sh": "sbin/balance-local-tls",
    "scripts/backup_offsite.sh": "sbin/balance-backup-offsite",
    "deploy/systemd/balance-tls-renew.service": "units/balance-tls-renew.service",
    "deploy/systemd/balance-tls-renew.timer": "units/balance-tls-renew.timer",
    "deploy/systemd/balance-health.service": "units/balance-health.service",
    "deploy/systemd/balance-health.timer": "units/balance-health.timer",
}


def _step_6() -> tuple[list[str], list[str]]:
    """Step 6 up to and including the hardening line, and the copies it makes after that line: each
    `${SUDO} install` or `${SUDO} cp` of a file by path, with its continuation lines."""
    lines = INSTALL_SH.read_text(encoding="utf-8").splitlines()
    start = lines.index("step_start() {")
    hardening = lines.index(HARDENING_LINE, start)
    end = lines.index("}", hardening)
    copies: list[str] = []
    i = hardening + 1
    while i < end:
        if re.match(r"\s*\$\{SUDO\} (install|cp) .*\"\$[A-Z_]+/", lines[i]):
            j = i
            while lines[j].endswith("\\"):
                j += 1
            copies.append("\n".join(lines[i : j + 1]))
            i = j
        i += 1
    return lines[start + 1 : hardening + 1], copies


def test_step_6_installs_what_the_tree_held_before_the_hand_over(tmp_path: Path) -> None:
    """The issue's proof for the installer's own copies: the service user rewrites every file the
    moment the hardening step hands it the tree; what lands is what the tree held before."""
    root_dir = tmp_path / "opt-balance"
    _tree(root_dir, STEP_6_FILES)
    for folder in ("sbin", "units", "stubs"):
        (tmp_path / folder).mkdir()
    (tmp_path / "stubs" / "install").write_text(_INSTALL_STUB, encoding="utf-8")
    (tmp_path / "stubs" / "install").chmod(0o755)
    (root_dir / "scripts" / "hardening-step.sh").write_text(_rewriter(root_dir, STEP_6_FILES), encoding="utf-8")
    before, copies = _step_6()
    assert copies, "step 6 copies nothing after the hardening step"
    body = "\n".join(line for line in before if not line.startswith("log_step ")) + "\n" + "\n".join(copies) + "\n"
    body = body.replace("migrate_to_hardened_service.sh", "hardening-step.sh")
    body = body.replace("/usr/local/sbin/", f"{tmp_path / 'sbin'}/").replace("/etc/systemd/system/", f"{tmp_path / 'units'}/")
    script = (
        f'set -euo pipefail\nSUDO=""\nROOT_DIR="{root_dir}"\n'
        f'TLS_TOOL="{tmp_path / "sbin"}/balance-local-tls"\nOFFSITE_TOOL="{tmp_path / "sbin"}/balance-backup-offsite"\n'
        + body
    )

    proc = subprocess.run(["bash", "-c", script], env={**os.environ, "PATH": f"{tmp_path / 'stubs'}:/usr/bin:/bin"},
                          capture_output=True, text=True, timeout=30, check=False)

    assert proc.returncode == 0, proc.stderr
    for source, landed in LANDED.items():
        assert (tmp_path / landed).exists(), f"{source} was never installed: {copies}"
        assert (tmp_path / landed).read_bytes() == (REPO / source).read_bytes(), (
            f"{landed} holds what the service user wrote into {source} after the hand-over"
        )


def test_no_line_of_step_6_installs_a_file_of_the_tree_after_the_hand_over() -> None:
    _before, copies = _step_6()
    assert [line for line in copies if '"$ROOT_DIR/' in line] == []
