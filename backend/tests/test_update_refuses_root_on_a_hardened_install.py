"""#1523 — apply_update.sh refuses to run as root on a hardened install, before its first step.

Run as root there, every step (the pull, `uv sync`, `npm ci`, both builds) left root-owned files in
the service user's tree, and the next update, which the in-app button runs as `balance`, stopped on
them. These tests run the REAL refusal block of apply_update.sh, extracted by its own fences,
against a sandbox tree and unit file, with a user of this machine standing in for `balance`. Only
`id -u` is stubbed, because bash keeps `$EUID` read-only; the user, the unit's `User=` and the
tree's owner are checked for real. They read the exit code, the message and whether the line after
the block was reached.

Run as `balance`, the update also pulls as `balance`, so a private repository needs a read-only
deploy key that user can read (the owner's decision of 25 September 2026). The refusal and a
failed pull both name the section of updating.md that sets one up; the last tests run on_error's
real block and hold that section to what it has to say.
"""

from __future__ import annotations

import os
import pwd
import re
import subprocess
from pathlib import Path

import pytest

from tests.test_update_stops_on_a_branch import APPLY_UPDATE, _block

REPO_ROOT = Path(__file__).resolve().parents[2]
UPDATING_MD = REPO_ROOT / "docs" / "self-hosting" / "updating.md"
REFUSAL = "# Root on a hardened install is refused here, before the first step (#1523)."
BUTTON_COMMAND = "sudo setsid -w runuser -u balance -- bash /opt/balance/scripts/apply_update.sh"
SECTION = "Read access for the service user"
ME = pwd.getpwuid(os.getuid()).pw_name


def _tree(tmp_path: Path) -> Path:
    tree = tmp_path / "install"
    (tree / "backend").mkdir(parents=True)
    (tree / "scripts").mkdir()
    return tree


def _unit(tmp_path: Path, user: str | None) -> Path:
    """A unit file shaped like balance.service: `User=<user>`, or none for a legacy root unit."""
    unit = tmp_path / "balance.service"
    body = "[Service]\n" + (f"User={user}\n" if user else "") + "ExecStart=/bin/true\n"
    unit.write_text(body, encoding="utf-8")
    return unit


def _run(tree: Path, unit: Path, *, user: str, uid: int) -> subprocess.CompletedProcess[str]:
    """The refusal block, with `id -u` answering `uid` and every other use of `id` the real one."""
    script = (
        "set -euo pipefail\n"
        + f'id() {{ if [ "$#" -eq 1 ] && [ "$1" = "-u" ]; then echo {uid}; else command id "$@"; fi; }}\n'
        + f'SERVICE_USER="{user}"\n'
        + f'SERVICE_UNIT="{unit}"\n'
        + f'SCRIPT_TREE="{tree}"\n'
        + _block(REFUSAL, "fi")
        + 'echo "REACHED-THE-FIRST-STEP"\n'
    )
    return subprocess.run(["bash", "-c", script], cwd=tree, capture_output=True, text=True)


def _script_line(name: str) -> str:
    """The line of apply_update.sh that assigns `name`."""
    return next(line for line in APPLY_UPDATE.read_text(encoding="utf-8").splitlines() if line.startswith(f"{name}="))


def _section(heading: str) -> str:
    """updating.md from the heading `heading` to the next heading of its level or above."""
    lines = UPDATING_MD.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if re.fullmatch(r"#+ " + re.escape(heading), line))
    level = len(lines[start]) - len(lines[start].lstrip("#"))
    end = next((i for i in range(start + 1, len(lines)) if re.match(rf"#{{1,{level}}} ", lines[i])), len(lines))
    return "\n".join(lines[start:end])


def test_root_on_a_hardened_install_stops_before_the_first_step_and_names_the_button_command(tmp_path: Path) -> None:
    tree = _tree(tmp_path)
    proc = _run(tree, _unit(tmp_path, ME), user=ME, uid=0)
    assert proc.returncode == 1, proc.stderr
    assert "REACHED-THE-FIRST-STEP" not in proc.stdout
    assert f"sudo setsid -w runuser -u {ME} -- bash {tree}/scripts/apply_update.sh" in proc.stderr
    assert f'"{SECTION}" in {tree}/docs/self-hosting/updating.md' in proc.stderr, "where the service user gets read access"
    # New unit files: the installer, through the one-liner, never the tree's copy, which is the
    # service user's file (#2220); with the prebuilt route's value on that command line.
    assert "wget -qO- https://meetbalance.app/install.sh | bash\n" in proc.stderr, proc.stderr
    assert "wget -qO- https://meetbalance.app/install.sh | BALANCE_PREBUILT_FRONTEND=<value> bash" in proc.stderr
    assert f"bash {tree}/install.sh" not in proc.stderr
    assert "Nothing was changed" in proc.stderr


def test_the_service_user_itself_goes_on(tmp_path: Path) -> None:
    proc = _run(_tree(tmp_path), _unit(tmp_path, ME), user=ME, uid=4242)
    assert proc.returncode == 0, proc.stderr
    assert "REACHED-THE-FIRST-STEP" in proc.stdout


@pytest.mark.parametrize(
    ("user", "unit_user"),
    [("no-such-user-1523", "no-such-user-1523"), (ME, None)],
    ids=["no-service-user-yet", "unit-without-a-user"],
)
def test_root_on_an_install_that_is_not_hardened_yet_goes_on(tmp_path: Path, user: str, unit_user: str | None) -> None:
    """The first hardening needs root, so a legacy install still updates, and hardens, as root."""
    proc = _run(_tree(tmp_path), _unit(tmp_path, unit_user), user=user, uid=0)
    assert proc.returncode == 0, proc.stderr
    assert "REACHED-THE-FIRST-STEP" in proc.stdout


def test_root_on_a_tree_the_service_user_does_not_own_goes_on(tmp_path: Path) -> None:
    """A tree an earlier root run left root-owned: the hardening step has to chown it again, as root."""
    try:
        other = pwd.getpwnam("nobody").pw_name
    except KeyError:
        pytest.skip("no 'nobody' account on this machine")
    if other == ME:
        pytest.skip("the suite runs as 'nobody'")
    proc = _run(_tree(tmp_path), _unit(tmp_path, other), user=other, uid=0)
    assert proc.returncode == 0, proc.stderr
    assert "REACHED-THE-FIRST-STEP" in proc.stdout


def test_the_refusal_reads_the_real_user_unit_and_tree_before_anything_else_runs() -> None:
    lines = APPLY_UPDATE.read_text(encoding="utf-8").splitlines()
    fence = next(i for i, line in enumerate(lines) if REFUSAL in line)
    assert 'SERVICE_USER="balance"' in lines[:fence]
    assert 'SERVICE_UNIT="/etc/systemd/system/balance.service"' in lines[:fence]
    assert 'SCRIPT_TREE="$(cd "$(dirname "$0")/.." && pwd)"' in lines[:fence]
    code = [i for i, line in enumerate(lines) if line.strip() and not line.lstrip().startswith("#")]
    first_step = next(i for i in code if any(word in lines[i] for word in ("git ", "mktemp", "write_status")))
    assert fence < first_step, "the refusal comes before git, a temp file or a status write"


def test_the_docs_name_the_command_the_refusal_names() -> None:
    script = 'SERVICE_USER="balance"\nSCRIPT_TREE="/opt/balance"\n' + _script_line("AS_THE_BUTTON") + '\nprintf "%s" "$AS_THE_BUTTON"\n'
    rendered = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True).stdout
    assert rendered == BUTTON_COMMAND
    for doc in ("docs/self-hosting/updating.md", "docs/self-hosting/install.md", "README.md", ".github/workflows/release.yml"):
        text = (REPO_ROOT / doc).read_text(encoding="utf-8")
        assert BUTTON_COMMAND in text, doc
        assert "sudo bash /opt/balance/scripts/apply_update.sh" not in text, doc


def test_the_section_the_refusal_names_sets_up_a_read_only_deploy_key_for_the_service_user() -> None:
    """The owner's decision of 25 September 2026, in the steps the operator has to take."""
    script = 'SCRIPT_TREE="/opt/balance"\n' + _script_line("READ_ACCESS") + '\nprintf "%s" "$READ_ACCESS"\n'
    rendered = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=True).stdout
    assert rendered == f'"{SECTION}" in /opt/balance/docs/self-hosting/updating.md'
    section = _section(SECTION)
    assert "sudo setsid -w runuser -u balance -- ssh-keygen" in section, "the key is made as balance"
    assert "Allow write access" in section, "and added as a deploy key without write access"
    assert "core.sshCommand" in section and ".insteadOf" in section, "the install's pulls go over SSH with it"
    assert "sudo setsid -w runuser -u balance -- git -C /opt/balance ls-remote origin" in section, "with a check the operator can run"


@pytest.mark.parametrize(("stage", "named"), [("pull", True), ("migrate", False)], ids=["pull", "migrate"])
def test_a_failed_pull_points_at_the_same_section_and_no_other_failure_does(stage: str, named: bool) -> None:
    """The button's run is the one that meets a private repository, so its rollback says where to go:
    in the status detail, which is what the in-app card shows, and in the note for the journal."""
    script = (
        "set -uo pipefail\n"
        + 'SCRIPT_TREE="/opt/balance"\n'
        + _script_line("READ_ACCESS")
        + "\n"
        + f'CURRENT_STAGE="{stage}"\n'
        + 'recover_to_previous() { echo "DETAIL: $1"; echo "NOTE: $2"; }\n'
        + _block("step_done() {", "}")
        + _block("on_error() {", "}")
        + "on_error 301 128\n"
    )
    proc = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
    assert proc.returncode == 128, proc.stderr
    lines = proc.stdout.splitlines()
    pointer = f'"{SECTION}" in /opt/balance/docs/self-hosting/updating.md'
    detail = next(line for line in lines if line.startswith("DETAIL:"))
    note = next(line for line in lines if line.startswith("NOTE:"))
    assert detail.startswith(f"DETAIL: failed during {stage} (line 301, exit 128)"), detail
    assert (pointer in detail) is named, detail
    assert (pointer in note) is named, note
