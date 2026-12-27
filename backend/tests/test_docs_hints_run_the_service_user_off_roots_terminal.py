"""Every command the docs and the refusals give root to type as the service user starts behind `setsid -w` (#2736).

Since #2733 the installer's and the updater's own `runuser -u` start the service user's command in
a session of its own, with no controlling terminal. The commands the documentation, the scripts'
refusals, the release notes and the backend scripts' usage lines give the operator to type (`sudo runuser -u balance
-- …`) put that user's command on root's terminal all the same, where sudo has no `use_pty`. They
now read `sudo setsid -w runuser -u balance -- …`, and the preflight's backend sync, a root run of
the developer's path, starts its `runuser -u` the same way.

The scan reads every line that names `runuser -u <user> --`, comments, code blocks and quoted
strings included, and wants `setsid -w` earlier in the same command. docs/decisions.md is a record
of what was decided then and keeps its wording.

`sudo -u <user> …` does the same where sudo has no `use_pty` (#2738): the user's command shares
root's terminal. Those hints (restores, the 2FA reset, a key rotation, an edit of `.env`, the
legacy rollback) now read `sudo setsid -w runuser -u <user> -- …` too, and a second scan holds every
hint file to no `sudo -u`. One line keeps it: the preflight's sync names `sudo -u` only where
`runuser` or `setsid` is missing, so the form above could not run there.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SYNC = REPO_ROOT / "scripts" / "lib" / "sync_backend_env.sh"


def _hint_files() -> list[Path]:
    files = [REPO_ROOT / "README.md", REPO_ROOT / "install.sh", REPO_ROOT / "scripts" / "apply_update.sh", SYNC]
    files += sorted((REPO_ROOT / "docs" / "self-hosting").glob("*.md"))
    files += sorted((REPO_ROOT / "docs" / "rules").glob("*.md"))
    files += [REPO_ROOT / "docs" / "scripts.md", REPO_ROOT / ".github" / "workflows" / "release.yml"]
    files += sorted((REPO_ROOT / "backend" / "scripts").glob("*.py"))
    return files


def _without_setsid(path: Path) -> list[str]:
    missing = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        for match in re.finditer(r"\brunuser -u \S+ --", line):
            # `setsid -w` earlier in the same command: no pipe, list or `&&` between them.
            before = re.split(r"\|\||&&|[|;&]", line[: match.start()])[-1]
            if not re.search(r"\bsetsid -w\b", before):
                missing.append(f"{path.relative_to(REPO_ROOT)}:{number}: {line.strip()}")
    return missing


def test_every_hint_to_run_a_command_as_the_service_user_starts_it_behind_setsid() -> None:
    files = _hint_files()
    named = [path for path in files if re.search(r"\brunuser -u \S+ --", path.read_text(encoding="utf-8"))]
    # The scan reads what it should: the updater's own page, the refusals and the usage lines.
    assert {"updating.md", "install.sh", "apply_update.sh", "README.md", "sync_backend_env.sh"} <= {
        path.name for path in named
    }, named
    missing = [line for path in files for line in _without_setsid(path)]
    assert missing == [], "\n".join(missing)


def test_the_supported_update_command_is_the_one_the_refusal_names() -> None:
    command = "sudo setsid -w runuser -u balance -- bash /opt/balance/scripts/apply_update.sh"
    updating = (REPO_ROOT / "docs" / "self-hosting" / "updating.md").read_text(encoding="utf-8")
    assert f"```bash\n{command}\n```" in updating
    assert 'AS_THE_BUTTON="sudo setsid -w runuser -u $SERVICE_USER -- bash ' in (
        REPO_ROOT / "scripts" / "apply_update.sh"
    ).read_text(encoding="utf-8")


#: The one `sudo -u` a hint may name: shown only where runuser or setsid is missing (#2738).
SUDO_U_WITHOUT_RUNUSER = 'echo "            Sync it as that user: sudo -u $owner ${SYNC[*]}   (in $PWD)"'


def test_no_hint_runs_the_service_user_through_a_bare_sudo_u() -> None:
    found = [
        f"{path.relative_to(REPO_ROOT)}:{number}: {line.strip()}"
        for path in _hint_files()
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if re.search(r"\bsudo -u \S", line) and not (path == SYNC and line.strip() == SUDO_U_WITHOUT_RUNUSER)
    ]
    assert found == [], "\n".join(found)
    # The exception is where it is said to be, behind the missing tools it is shown for.
    sync = SYNC.read_text(encoding="utf-8")
    assert "if ! command -v runuser >/dev/null 2>&1 || ! command -v setsid >/dev/null 2>&1; then\n" in sync
    assert sync.index("command -v setsid") < sync.index(SUDO_U_WITHOUT_RUNUSER) < sync.index("exit 0\nfi\necho")


def test_the_restore_and_reset_hints_run_as_the_service_user_off_roots_terminal() -> None:
    """The hints #2738 rewrote, each as root types it."""
    expected = {
        "docs/self-hosting/locked-out.md": "sudo setsid -w runuser -u balance -- .venv/bin/python -m scripts.reset_2fa\n",
        "docs/self-hosting/backup-and-recovery.md": (
            "( cd /opt/balance/backend && sudo setsid -w runuser -u balance -- .venv/bin/python -m scripts.backup_copy decrypt"
        ),
        "docs/self-hosting/troubleshooting.md": "cd /opt/balance/backend && sudo setsid -w runuser -u balance -- .venv/bin/alembic current",
        "docs/ARCHITECTURE.md": "sudo setsid -w runuser -u balance -- .venv/bin/python -m scripts.rotate_secret",
        "backend/scripts/restore_with_recovery_key.py": (
            "sudo setsid -w runuser -u balance -- .venv/bin/python -m scripts.restore_with_recovery_key <copy>"
        ),
    }
    for name, hint in expected.items():
        assert hint in (REPO_ROOT / name).read_text(encoding="utf-8"), name
