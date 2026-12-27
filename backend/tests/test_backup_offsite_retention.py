"""The off-site copies are kept for a set number of days, and the newest one always stays (#1908).

Every night `scripts/backup_offsite.sh` adds a copy at the destination, and before #1908 nothing
removed one: something deleted in Balance lived on in every older copy for as long as the
destination kept them. The owner's decision of 2 October 2026: thirty days by default, pruned by
the script itself after each new copy, from the same crypt remote.

Measured on the script's own decision, as `test_backup_offsite_set.py` does: a stub `rclone` on
`PATH` lists the test's destination folder for `lsf`, removes a file for `deletefile`, and records
every target it was asked to delete. Which copies go is decided in the script, so that is what the
test reads. A copy's age is the date in its name (`balance_YYYYMMDD.db`), counted from the day the
system's own `date` says it is, which is the clock the script reads too.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pytest

from app.services import backup_cipher

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "backup_offsite.sh"
_, _RECOVERY_PUBLIC = backup_cipher.new_recovery_key()

STUB = (
    "#!/usr/bin/env bash\n"
    'if [ "$1" = listremotes ]; then printf \'%b\\n\' "$RCLONE_REMOTES"; exit 0; fi\n'
    'if [ "$1" = copy ]; then [ -z "${RCLONE_FAIL_COPY:-}" ] || exit 5; cp "$2" "$DEST_DIR/"; exit 0; fi\n'
    'if [ "$1" = lsf ]; then\n'
    '  printf \'lsf %s\\n\' "$*" >> "$RCLONE_LOG"\n'
    '  [ -z "${RCLONE_FAIL_LSF:-}" ] || exit 3\n'
    '  for f in "$DEST_DIR"/*; do [ -f "$f" ] && basename "$f"; done\n'
    "  exit 0\n"
    "fi\n"
    'if [ "$1" = deletefile ]; then\n'
    '  printf \'%s\\n\' "$2" >> "$RCLONE_DELETED"\n'
    '  [ -z "${RCLONE_FAIL_DELETE:-}" ] || exit 4\n'
    '  [ "${2##*/}" != "${RCLONE_FAIL_DELETE_OF:-}" ] || exit 4\n'
    '  rm "$DEST_DIR/${2##*/}"; exit 0\n'
    "fi\n"
    "exit 2\n"
)


def _env(tree: Path, **extra: str) -> dict[str, str]:
    env = {
        **os.environ,
        "PATH": f"{tree / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}",
        "DEST_DIR": str(tree / "dest"),
        "RCLONE_LOG": str(tree / "rclone.log"),
        "RCLONE_DELETED": str(tree / "rclone.deleted"),
        "RCLONE_REMOTES": "vault:      crypt",
        "BALANCE_BACKUP_RCLONE": "vault:balance",
    }
    env.pop("BALANCE_BACKUP_RSYNC", None)
    env.pop("BALANCE_BACKUP_OFFSITE_RETAIN_DAYS", None)
    env.update(extra)
    return env


def _today(env: dict[str, str]) -> date:
    """Today as the script will see it: the same `date`, the same environment."""
    out = subprocess.run(["date", "+%Y-%m-%d"], env=env, capture_output=True, text=True, check=True)
    return date.fromisoformat(out.stdout.strip())


def _name(today: date, age: int) -> str:
    return f"balance_{today - timedelta(days=age):%Y%m%d}.db"


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """A repo-shaped tree with the script in place, an empty local snapshot folder, the stub and
    an empty destination. Each test puts in the snapshots and the remote copies it needs."""
    (tmp_path / "scripts").mkdir()
    shutil.copy(SCRIPT, tmp_path / "scripts" / "backup_offsite.sh")
    (tmp_path / "backend" / "data" / "backups" / "auto").mkdir(parents=True)
    # What leaves is made by the backend's own script (#2081), through the venv.
    (tmp_path / "backend" / ".venv").symlink_to(REPO / "backend" / ".venv")
    (tmp_path / "bin").mkdir()
    stub = tmp_path / "bin" / "rclone"
    stub.write_text(STUB)
    stub.chmod(0o755)
    (tmp_path / "dest").mkdir()
    return tmp_path


def _snapshot(tree: Path, name: str) -> None:
    """A daily copy as the backend writes one since #2081: encrypted, with a recovery slot."""
    plain = tree / "snapshot.plain"
    plain.write_bytes(b"snapshot")
    target = tree / "backend" / "data" / "backups" / "auto" / name
    backup_cipher.encrypt_file(plain, target, secret_key=os.environ["SECRET_KEY"], recovery_public=_RECOVERY_PUBLIC)


def _remote(tree: Path, *names: str) -> None:
    for name in names:
        (tree / "dest" / name).write_bytes(b"ciphertext")


def _run(tree: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(tree / "scripts" / "backup_offsite.sh")], env=env, capture_output=True, text=True
    )


def _left(tree: Path) -> set[str]:
    return {p.name for p in (tree / "dest").iterdir() if p.is_file()}


def _deleted(tree: Path) -> list[str]:
    log = tree / "rclone.deleted"
    return log.read_text().splitlines() if log.exists() else []


def _stamp(tree: Path) -> dict[str, str]:
    return json.loads((tree / "backend" / "data" / "backups" / ".offsite_last_run.json").read_text())


def test_by_default_a_copy_thirty_days_old_goes_and_the_twenty_nine_after_it_stay(tree: Path) -> None:
    """Unset, the retention is thirty days: the copy dated thirty or more days before today goes,
    so thirty nightly copies stay and something deleted on a day is gone from the destination thirty
    days later. What is not a Balance copy is not Balance's to delete: another database's snapshot,
    a name without a full date, a file of the operator's own and a subfolder stay."""
    env = _env(tree)
    today = _today(env)
    _snapshot(tree, _name(today, 0))
    _remote(tree, *(_name(today, age) for age in (45, 31, 30, 29, 3)))
    _remote(tree, "balance_demo_20200101.db", "balance_2020.db", "notes.txt")
    (tree / "dest" / "older").mkdir()
    (tree / "dest" / "older" / "balance_20200101.db").write_bytes(b"ciphertext")

    proc = _run(tree, env)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _left(tree) == {
        _name(today, 29), _name(today, 3), _name(today, 0),
        "balance_demo_20200101.db", "balance_2020.db", "notes.txt",
    }
    assert (tree / "dest" / "older" / "balance_20200101.db").exists()
    assert sorted(_deleted(tree)) == sorted(f"vault:balance/{_name(today, age)}" for age in (45, 31, 30))
    stamp = _stamp(tree)
    assert stamp["status"] == "ok"
    assert stamp["detail"] == _name(today, 0)


def test_the_retention_is_the_setting_when_one_is_set(tree: Path) -> None:
    env = _env(tree, BALANCE_BACKUP_OFFSITE_RETAIN_DAYS="7")
    today = _today(env)
    _snapshot(tree, _name(today, 0))
    _remote(tree, *(_name(today, age) for age in (10, 7, 6)))

    proc = _run(tree, env)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _left(tree) == {_name(today, 6), _name(today, 0)}


def test_the_newest_copy_stays_even_when_every_copy_is_older_than_the_retention(tree: Path) -> None:
    """The daily snapshot stopped six weeks ago, so the copy sent tonight is itself past the
    retention. Pruning by age alone would leave the destination empty; the newest copy stays."""
    env = _env(tree)
    today = _today(env)
    _snapshot(tree, _name(today, 45))
    _remote(tree, _name(today, 60), _name(today, 50))

    proc = _run(tree, env)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _left(tree) == {_name(today, 45)}
    assert sorted(_deleted(tree)) == sorted(f"vault:balance/{_name(today, age)}" for age in (60, 50))


def test_zero_keeps_every_copy(tree: Path) -> None:
    env = _env(tree, BALANCE_BACKUP_OFFSITE_RETAIN_DAYS="0")
    today = _today(env)
    _snapshot(tree, _name(today, 0))
    _remote(tree, _name(today, 400), _name(today, 31))

    proc = _run(tree, env)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _left(tree) == {_name(today, 400), _name(today, 31), _name(today, 0)}
    assert _deleted(tree) == []


@pytest.mark.parametrize("value", ["30d", "-5", "thirty", "1.5", "18446744073709551615"])
def test_a_retention_that_is_not_a_number_of_days_prunes_nothing_and_fails(tree: Path, value: str) -> None:
    """A typo must not be read as some other number of days. The copy still goes, because a
    backup matters more than a prune, and the run exits 1 so the unit's failure alert fires. The
    twenty digits wrap to -1 in shell arithmetic: "-1 days ago" is tomorrow, and every copy but
    the newest is dated before it."""
    env = _env(tree, BALANCE_BACKUP_OFFSITE_RETAIN_DAYS=value)
    today = _today(env)
    _snapshot(tree, _name(today, 0))
    _remote(tree, _name(today, 90))

    proc = _run(tree, env)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "BALANCE_BACKUP_OFFSITE_RETAIN_DAYS" in proc.stdout
    assert _left(tree) == {_name(today, 90), _name(today, 0)}
    assert _deleted(tree) == []
    assert _stamp(tree)["status"] == "ok"


@pytest.mark.parametrize("failure", ["RCLONE_FAIL_LSF", "RCLONE_FAIL_DELETE"], ids=["listing", "deleting"])
def test_a_failed_prune_keeps_the_new_copy_and_is_reported(tree: Path, failure: str) -> None:
    """The copy landed, so the stamp says `ok` (the dashboard and the integrations list count it),
    and its detail says the prune failed. The run exits 1, so the unit fails and
    `systemctl --failed` shows it."""
    env = _env(tree, **{failure: "1"})
    today = _today(env)
    _snapshot(tree, _name(today, 0))
    _remote(tree, _name(today, 90), _name(today, 2))

    proc = _run(tree, env)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "pruning the off-host copies failed" in proc.stdout
    assert _name(today, 0) in _left(tree)
    assert f"vault:balance/{_name(today, 0)}" not in _deleted(tree)
    stamp = _stamp(tree)
    assert stamp["status"] == "ok"
    assert stamp["detail"].startswith(_name(today, 0))
    assert "pruning failed" in stamp["detail"]


def test_a_copy_that_cannot_be_deleted_stays_and_the_others_past_the_retention_still_go(tree: Path) -> None:
    """One delete that fails does not keep the rest: each copy past the retention that can go,
    goes, because every one left holds what was meant to be gone by now. The one that failed stays,
    the run exits 1 and says how many, and the next run tries it again."""
    env = _env(tree)
    today = _today(env)
    _snapshot(tree, _name(today, 0))
    _remote(tree, _name(today, 90), _name(today, 60), _name(today, 2))
    env["RCLONE_FAIL_DELETE_OF"] = _name(today, 90)

    proc = _run(tree, env)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "1 copies past the retention could not be deleted" in proc.stdout
    assert _left(tree) == {_name(today, 90), _name(today, 2), _name(today, 0)}
    assert sorted(_deleted(tree)) == sorted(f"vault:balance/{_name(today, age)}" for age in (90, 60))
    stamp = _stamp(tree)
    assert stamp["status"] == "ok"
    assert stamp["detail"] == f"{_name(today, 0)}; pruning failed"


def test_a_failed_copy_prunes_nothing(tree: Path) -> None:
    """Pruning follows a copy that landed. Without one, the old copies are all there is."""
    env = _env(tree, RCLONE_FAIL_COPY="1")
    today = _today(env)
    _snapshot(tree, _name(today, 0))
    _remote(tree, _name(today, 90), _name(today, 60))

    proc = _run(tree, env)

    assert proc.returncode != 0, proc.stdout + proc.stderr
    assert _left(tree) == {_name(today, 90), _name(today, 60)}
    assert not (tree / "rclone.log").exists(), "the destination was listed after a failed copy"
    assert _deleted(tree) == []


@pytest.mark.parametrize(
    ("destination", "target"),
    [("vault:balance/", "vault:balance/"), ("vault:", "vault:")],
    ids=["a-trailing-slash", "the-remote-root"],
)
def test_the_delete_names_the_copy_where_it_was_sent(tree: Path, destination: str, target: str) -> None:
    """`deletefile` takes one file's path, so the destination and the name are joined without a
    doubled slash and without a slash after a bare remote."""
    env = _env(tree, BALANCE_BACKUP_RCLONE=destination)
    today = _today(env)
    _snapshot(tree, _name(today, 0))
    _remote(tree, _name(today, 40))

    proc = _run(tree, env)

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _deleted(tree) == [f"{target}{_name(today, 40)}"]
