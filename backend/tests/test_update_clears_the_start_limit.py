"""#1649 — the update's restart clears the start limit first, and a refused clear does not stop it.

`balance.service` allows five starts in sixty seconds and restarts itself after a failure. A new
version that refused to start spent that allowance while the recovery put the old code back, and
the recovery's own restart then came back "start request repeated too quickly": the previous
version stayed down on the restored code (CI, 26 September 2026). These tests run the REAL
`restart_services` of apply_update.sh, extracted by its fences as in
test_update_recovers_inside_a_function.py, under the script's own `set` line and an ERR trap. Its
two commands are renamed to shell functions that write down what they were asked and what they
refused, and its privilege test to a fixed uid, so both branches run whoever runs the suite and
nothing reaches systemd. The last test holds the sudoers rule the installer writes to every
`sudo -n systemctl` call the update makes: sudo matches a rule's arguments exactly.
"""

from __future__ import annotations

import re
import subprocess

import pytest

from tests.test_update_recovers_inside_a_function import _line
from tests.test_update_stops_on_a_branch import APPLY_UPDATE, REPO_ROOT, _block

MIGRATE = REPO_ROOT / "scripts" / "migrate_to_hardened_service.sh"
BOTH = "balance.service balance-frontend.service"
# Stand-ins for the two commands; each writes down what it was asked. A refused clear fails the way
# sudo refuses a command its rule does not grant (and, as root, the way systemctl refuses a unit it
# does not know).
STAND_INS = (
    "fake_systemctl() {\n"
    '  if [ -n "$REFUSE_RESET" ] && [ "$1" = reset-failed ]; then echo "REFUSED $*"; return 1; fi\n'
    '  echo "CALL $*"\n'
    "}\n"
    "fake_sudo() {\n"
    '  [ "$1" = -n ] || return 2\n'
    "  shift\n"
    '  if [ -n "$REFUSE_RESET" ] && [ "$2" = reset-failed ]; then\n'
    '    shift; echo "REFUSED $*"; echo "a password is required" >&2; return 1\n'
    "  fi\n"
    '  "$@"\n'
    "}\n"
)
AS_ROOT_AND_AS_BALANCE = pytest.mark.parametrize("uid", [0, 999], ids=["as-root", "as-balance"])


def _restart_services(uid: int) -> str:
    """The real restart_services, its privilege test fixed to `uid` and its two commands stood in for."""
    real = _block("restart_services() {", "}")
    assert "${EUID:-$(id -u)}" in real and "sudo -n systemctl" in real, real
    stood_in = (
        real.replace("${EUID:-$(id -u)}", str(uid))
        .replace("systemctl ", "fake_systemctl ")
        .replace("sudo -n ", "fake_sudo -n ")
    )
    # A real command left in it would run on this host, so none may be.
    assert not re.search(r"\b(?:sudo|systemctl)\b", stood_in), stood_in
    return stood_in


def _run(uid: int, *, refuse_reset: bool) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """restart_services under apply_update.sh's own `set` line and an ERR trap; returns the run and
    every request the stand-ins saw, in order: `CALL <verb> <units>` or `REFUSED <verb> <units>`."""
    script = (
        _line("set -")
        + "trap 'echo TRAPPED' ERR\n"
        + ("REFUSE_RESET=1\n" if refuse_reset else "REFUSE_RESET=\n")
        + STAND_INS
        + _restart_services(uid)
        + "restart_services\n"
        + 'echo "REACHED-THE-END"\n'
    )
    proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
    asked = [line for line in proc.stdout.splitlines() if line.startswith(("CALL ", "REFUSED "))]
    return proc, asked


@AS_ROOT_AND_AS_BALANCE
def test_the_restart_clears_the_start_limit_of_both_units_before_it_restarts_them(uid: int) -> None:
    proc, asked = _run(uid, refuse_reset=False)

    assert proc.returncode == 0, proc.stderr
    assert asked == [f"CALL reset-failed {BOTH}", f"CALL restart {BOTH}"], asked
    assert "TRAPPED" not in proc.stdout


@AS_ROOT_AND_AS_BALANCE
def test_a_refused_clear_does_not_stop_the_restart_or_start_a_recovery(uid: int) -> None:
    """A sudoers rule written before the grant refuses the clear. The clear is still asked for, the
    restart runs anyway, and under the script's ERR trap the refusal does not reach the recovery."""
    proc, asked = _run(uid, refuse_reset=True)

    assert proc.returncode == 0, proc.stderr
    assert asked == [f"REFUSED reset-failed {BOTH}", f"CALL restart {BOTH}"], asked
    assert "TRAPPED" not in proc.stdout
    assert "REACHED-THE-END" in proc.stdout
    if uid:
        assert "re-run the installer as root" in proc.stderr, "the update says how to get the grant"


def test_the_sudoers_rule_grants_every_systemctl_call_of_the_update_word_for_word() -> None:
    """sudo matches a rule's arguments exactly: a call the rule does not name as spelled is refused."""
    update = APPLY_UPDATE.read_text(encoding="utf-8")
    rule = MIGRATE.read_text(encoding="utf-8")
    calls = set(re.findall(r"sudo -n systemctl ([a-z-]+(?: [\w@.-]+\.service)*)", update))
    granted = set(re.findall(r"^\$SERVICE_USER ALL=\(root\) NOPASSWD: \$sc (.+)$", rule, re.M))

    assert f"reset-failed {BOTH}" in calls, calls
    assert calls <= granted, sorted(calls - granted)
