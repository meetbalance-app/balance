"""What `scripts/backup_offsite.sh` hands to the transfer, and where it refuses to hand anything.

ONE FILE, NEVER `env-backups/` (#1115). `backend/data/env-backups/` holds full copies of `.env`:
`SECRET_KEY`, `API_TOKEN`, the VAPID private key and the Enable Banking app-id in clear text. The
script's claim is that the off-host set is the newest `backups/auto/balance_<stamp>.db` and nothing
beside it. That claim is measured on the script's own decision: a stub `rclone` on `PATH` records
what it was asked to copy, so the test needs neither rclone nor a remote — and it is the argument
list, not the transfer, that says whether the key folder ever leaves the host through this script.

ENCRYPTED OR NOT AT ALL (#1124, owner 20 September 2026). The snapshot is the database as it sits on
disk. The script sends it only to an rclone remote of type `crypt`; a plain remote, a path, and
`BALANCE_BACKUP_RSYNC` are refused with exit 1 and a `refused` stamp, and nothing is copied.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest

from app.services import backup_cipher

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "backup_offsite.sh"
SENTINEL = "SECRET_KEY=would-be-a-leak-if-it-left-the-host"


RECOVERY_KEY, RECOVERY_PUBLIC = backup_cipher.new_recovery_key()


def _copy(path: Path, body: bytes, *, recovery: bool = True) -> None:
    """A daily copy as the backend writes one since #2081: these bytes, encrypted, with the server's
    slot and, once a recovery key exists, the recovery key's."""
    plain = path.with_name(f".{path.name}.plain")
    plain.write_bytes(body)
    backup_cipher.encrypt_file(
        plain, path, secret_key=os.environ["SECRET_KEY"], recovery_public=RECOVERY_PUBLIC if recovery else None
    )
    plain.unlink()


@pytest.fixture
def fake_tree(tmp_path: Path) -> Path:
    """A repo-shaped tree with the script in place (it finds `backend/data` from its own path),
    two daily snapshots, an `env-backups/` copy and `.env` — the three things beside the newest
    snapshot that must not travel. The backend's own script makes what leaves (#2081), so the
    tree's backend runs through the venv."""
    (tmp_path / "scripts").mkdir()
    shutil.copy(SCRIPT, tmp_path / "scripts" / "backup_offsite.sh")
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / ".venv").symlink_to(REPO / "backend" / ".venv")
    auto = tmp_path / "backend" / "data" / "backups" / "auto"
    auto.mkdir(parents=True)
    _copy(auto / "balance_20260901.db", b"older")
    newest = auto / "balance_20260915.db"
    _copy(newest, b"newest")
    os.utime(auto / "balance_20260901.db", (1, 1))
    env_backups = tmp_path / "backend" / "data" / "env-backups"
    env_backups.mkdir()
    (env_backups / ".env.20260914T101010").write_text(SENTINEL + "\n")
    (tmp_path / "backend" / ".env").write_text(SENTINEL + "\n")
    stub_bin = tmp_path / "bin"
    stub_bin.mkdir()
    # `listremotes --long` answers from $RCLONE_REMOTES; `copy SRC DEST/` records its arguments and
    # copies SRC into the test's own destination folder as rclone does: a file as itself, a folder
    # with every file in it; `lsf` lists that folder for the prune that follows a copy (#1908),
    # which finds only the copy just sent there and keeps it.
    stub = stub_bin / "rclone"
    stub.write_text(
        "#!/usr/bin/env bash\n"
        'if [ "$1" = listremotes ]; then printf \'%b\\n\' "$RCLONE_REMOTES"; exit 0; fi\n'
        'if [ "$1" = copy ]; then printf \'%s\\n\' "$@" > "$RCLONE_ARGS"\n'
        '  if [ -d "$2" ]; then cp -a "$2"/. "$DEST_DIR/"; else cp "$2" "$DEST_DIR/"; fi; exit 0; fi\n'
        'if [ "$1" = lsf ]; then ls -1 "$DEST_DIR"; exit 0; fi\n'
        "exit 2\n"
    )
    stub.chmod(0o755)
    (tmp_path / "dest").mkdir()
    return tmp_path


def _run(fake_tree: Path, *args: str, script: Path | None = None, **extra: str) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "PATH": f"{fake_tree / 'bin'}{os.pathsep}{os.environ.get('PATH', '')}",
        "RCLONE_ARGS": str(fake_tree / "rclone.args"),
        "DEST_DIR": str(fake_tree / "dest"),
        "RCLONE_REMOTES": "vault:      crypt\\nplain:      s3",
    }
    env.pop("BALANCE_BACKUP_RCLONE", None)
    env.pop("BALANCE_BACKUP_RSYNC", None)
    env.update(extra)
    return subprocess.run(
        ["bash", str(script or fake_tree / "scripts" / "backup_offsite.sh"), *args],
        env=env, capture_output=True, text=True,
    )


def _stamp(fake_tree: Path) -> dict[str, str]:
    return json.loads((fake_tree / "backend" / "data" / "backups" / ".offsite_last_run.json").read_text())


def test_the_set_is_one_database_file_and_nothing_from_env_backups(fake_tree: Path) -> None:
    proc = _run(fake_tree, BALANCE_BACKUP_RCLONE="vault:balance")

    assert proc.returncode == 0, proc.stdout + proc.stderr
    args = (fake_tree / "rclone.args").read_text().splitlines()
    sources = [a for a in args if not a.startswith("-") and a not in ("copy", "vault:balance/")]
    assert sources == [str(fake_tree / "backend" / "data" / "backups" / "offsite" / "balance_20260915.db")]
    assert not any("env-backups" in a or a.endswith(".env") for a in args)
    shipped = sorted(p.name for p in (fake_tree / "dest").iterdir())
    assert shipped == ["balance_20260915.db"]
    assert SENTINEL.encode() not in (fake_tree / "dest" / "balance_20260915.db").read_bytes()
    assert not (fake_tree / "backend" / "data" / "backups" / "offsite" / "balance_20260915.db").exists()
    stamp = _stamp(fake_tree)
    assert stamp["status"] == "ok"
    assert stamp["detail"] == "balance_20260915.db"


@pytest.mark.parametrize(
    ("setting", "why"),
    [
        ({"BALANCE_BACKUP_RCLONE": "plain:balance"}, "not an rclone crypt remote"),
        ({"BALANCE_BACKUP_RCLONE": "/mnt/usb/balance"}, "not an rclone crypt remote"),
        ({"BALANCE_BACKUP_RSYNC": "user@host:/srv/balance/"}, "unencrypted"),
    ],
    ids=["a-plain-remote", "a-local-path", "rsync"],
)
def test_a_destination_that_does_not_encrypt_is_refused_and_nothing_leaves(
    fake_tree: Path, setting: dict[str, str], why: str
) -> None:
    proc = _run(fake_tree, **setting)

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "REFUSED" in proc.stdout
    assert not (fake_tree / "rclone.args").exists(), "a copy was attempted after the refusal"
    assert list((fake_tree / "dest").iterdir()) == []
    stamp = _stamp(fake_tree)
    assert stamp["status"] == "refused"
    assert why in stamp["detail"]


def test_the_unit_and_the_installer_offer_only_the_destination_the_script_accepts() -> None:
    """The unit's own comment still said "Pick ONE" between an rclone remote and
    `BALANCE_BACKUP_RSYNC`, and the installer's hint asked for an "rclone remote or rsync target",
    after the script had begun refusing everything but a crypt remote (#1124, #1375). An operator
    who followed the only instructions on the box got a unit that fails by design."""
    unit_path = REPO / "deploy" / "systemd" / "balance-backup-offsite.service"
    unit = unit_path.read_text(encoding="utf-8")
    assert "Environment=BALANCE_BACKUP_RSYNC" not in unit
    assert "crypt" in unit
    installer = (REPO / "install.sh").read_text(encoding="utf-8")
    offer = [line for line in installer.splitlines() if "off-site copy needs" in line]
    assert offer, "the installer's off-site hint moved — find it again"
    assert all("rsync" not in line and "crypt" in line for line in offer)


# ── Root's own copy (#1930) ───────────────────────────────────────────────────────────────────
# The unit runs as root, for root's rclone.conf, so it runs a root-owned copy of this script outside
# the tree, which the service user cannot rewrite, and hands it the install directory.


def test_root_s_own_copy_reads_the_install_directory_it_is_given(fake_tree: Path, tmp_path: Path) -> None:
    sbin = tmp_path / "usr-local-sbin"
    sbin.mkdir()
    copy = sbin / "balance-backup-offsite"
    shutil.copy(SCRIPT, copy)

    proc = _run(fake_tree, str(fake_tree), script=copy, BALANCE_BACKUP_RCLONE="vault:balance")

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert sorted(p.name for p in (fake_tree / "dest").iterdir()) == ["balance_20260915.db"]
    assert _stamp(fake_tree)["status"] == "ok"


# What runs as the owner starts with an empty environment (#2081, the review).
AS_THE_OWNER = "-u balance -- env -i PATH=/usr/bin:/bin LANG=C.UTF-8 "


def test_as_root_the_stamp_is_written_as_the_owner_of_the_data(fake_tree: Path) -> None:
    """The stamp lands in the service user's tree: written as root, a link they put there would
    aim root's write anywhere. `id` answers 0 and `stat` names the owner; `runuser` records itself
    and runs what it was given."""
    stubs = fake_tree / "bin"
    for name, body in (
        ("id", "echo 0\n"),
        ("stat", "echo balance\n"),
        ("runuser", f'echo "$*" >> "{fake_tree / "runuser.log"}"\nwhile [ "$1" != -- ]; do shift; done\nshift\nexec "$@"\n'),
    ):
        (stubs / name).write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
        (stubs / name).chmod(0o755)

    proc = _run(fake_tree, BALANCE_BACKUP_RCLONE="vault:balance")

    assert proc.returncode == 0, proc.stdout + proc.stderr
    calls = (fake_tree / "runuser.log").read_text().splitlines()
    assert all(call.startswith(AS_THE_OWNER) for call in calls)
    assert any(call.startswith(f"{AS_THE_OWNER}sh -c ") for call in calls), "the stamp"
    assert any("-m scripts.backup_copy offsite" in call for call in calls), "what leaves (#2081)"
    assert _stamp(fake_tree)["status"] == "ok"


def test_nothing_of_root_s_environment_reaches_what_runs_as_the_owner(fake_tree: Path) -> None:
    """Root runs this for root's rclone credentials, which the unit's environment may carry
    (`Environment=`, an `EnvironmentFile`); the service user can rewrite the backend's script and
    its venv, and read the environment of its own processes. A stand-in for the venv's python
    records what reached it."""
    stubs = fake_tree / "bin"
    for name, body in (
        ("id", "echo 0\n"),
        ("stat", "echo balance\n"),
        ("runuser", 'while [ "$1" != -- ]; do shift; done\nshift\nexec "$@"\n'),
    ):
        (stubs / name).write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
        (stubs / name).chmod(0o755)
    venv = fake_tree / "backend" / ".venv"
    venv.unlink()
    (venv / "bin").mkdir(parents=True)
    seen = fake_tree / "python.env"
    real = REPO / "backend" / ".venv" / "bin" / "python"
    (venv / "bin" / "python").write_text(f'#!{shutil.which("bash")}\nenv > "{seen}"\nexec "{real}" "$@"\n')
    (venv / "bin" / "python").chmod(0o755)

    proc = _run(fake_tree, BALANCE_BACKUP_RCLONE="vault:balance", RCLONE_CONFIG_PASS="probe-value")

    assert proc.returncode == 0, proc.stdout + proc.stderr
    names = {line.split("=", 1)[0] for line in seen.read_text().splitlines() if "=" in line}
    assert names <= {"PATH", "LANG", "PWD", "SHLVL", "_"}, sorted(names)
    assert "probe-value" not in seen.read_text()
    assert sorted(p.name for p in (fake_tree / "dest").iterdir()) == ["balance_20260915.db"]


def _as_root_with_a_stamp_root_owns(fake_tree: Path, runuser: str) -> Path:
    """`id` answers 0; `stat` says the data is balance's and the stamp root's, as one the old root
    script wrote after the installer's last chown leaves it; `runuser` is `runuser`'s stand-in."""
    stamp = fake_tree / "backend" / "data" / "backups" / ".offsite_last_run.json"
    stamp.write_text('{"at": "2026-09-01T00:00:00+00:00", "status": "ok", "detail": "stale"}\n', encoding="utf-8")
    stubs = fake_tree / "bin"
    for name, body in (
        ("id", "echo 0\n"),
        ("stat", 'case "$*" in *.offsite_last_run.json) echo root ;; *) echo balance ;; esac\n'),
        ("runuser", runuser),
    ):
        (stubs / name).write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
        (stubs / name).chmod(0o755)
    return stamp


def test_as_root_a_stamp_the_owner_cannot_write_is_replaced(fake_tree: Path) -> None:
    # #1930, the review: between an in-app update and the next installer run the old unit runs this
    # script from the tree as root, and a stamp it wrote is root's, so the owner's write failed in
    # silence and the dashboard kept showing the old outcome. The stand-in, like `balance`, cannot
    # write over a file that is there.
    _as_root_with_a_stamp_root_owns(
        fake_tree,
        'while [ "$1" != -- ]; do shift; done\nshift\n'
        'case " $* " in *" sh -c "*) [ ! -e "${@: -1}" ] || exit 1 ;; esac\nexec "$@"\n',
    )

    proc = _run(fake_tree, BALANCE_BACKUP_RCLONE="vault:balance")

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert _stamp(fake_tree)["detail"] == "balance_20260915.db"


def test_as_root_a_stamp_that_cannot_be_written_says_so(fake_tree: Path) -> None:
    # Only the stamp's write fails; what leaves is made as the owner all the same.
    _as_root_with_a_stamp_root_owns(
        fake_tree, 'while [ "$1" != -- ]; do shift; done\nshift\ncase " $* " in *" sh -c "*) exit 1 ;; esac\nexec "$@"\n'
    )

    proc = _run(fake_tree, BALANCE_BACKUP_RCLONE="vault:balance")

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "could not write the off-site status" in proc.stdout + proc.stderr


# ── What leaves opens only with the recovery key (#2081, acceptance 5 and 12) ─────────────────
# The daily copy carries two slots, the server's (whose key is in .env) and the recovery key's.
# What leaves is that copy with the recovery slot only: whoever holds it and .env opens nothing.


def test_what_leaves_is_no_sqlite_and_opens_with_the_recovery_key_only(fake_tree: Path, tmp_path: Path) -> None:
    database = tmp_path / "ledger.db"
    with sqlite3.connect(database) as con:
        con.execute("CREATE TABLE ledger (state TEXT)")
        con.execute("INSERT INTO ledger VALUES ('the newest day')")
    _copy(fake_tree / "backend" / "data" / "backups" / "auto" / "balance_20260915.db", database.read_bytes())

    proc = _run(fake_tree, BALANCE_BACKUP_RCLONE="vault:balance")

    assert proc.returncode == 0, proc.stdout + proc.stderr
    sent = fake_tree / "dest" / "balance_20260915.db"
    assert not sent.read_bytes().startswith(b"SQLite format 3")
    with pytest.raises(backup_cipher.CopyRefused):
        backup_cipher.decrypt_file(sent, tmp_path / "with-env.db", secret_key=os.environ["SECRET_KEY"])
    made_under = backup_cipher.decrypt_file(sent, tmp_path / "recovered.db", recovery_key=RECOVERY_KEY)
    assert (tmp_path / "recovered.db").read_bytes() == database.read_bytes()
    assert made_under == os.environ["SECRET_KEY"]


def test_a_copy_without_a_recovery_slot_does_not_leave(fake_tree: Path) -> None:
    """No recovery key yet: the copy has the server's slot only, which .env opens, so it stays."""
    _copy(fake_tree / "backend" / "data" / "backups" / "auto" / "balance_20260915.db", b"newest", recovery=False)

    proc = _run(fake_tree, BALANCE_BACKUP_RCLONE="vault:balance")

    assert proc.returncode == 1, proc.stdout + proc.stderr
    assert "no recovery slot" in proc.stdout
    assert list((fake_tree / "dest").iterdir()) == []
    assert not (fake_tree / "rclone.args").exists(), "nothing was handed to the transfer"
    assert list((fake_tree / "backend" / "data" / "backups" / "offsite").iterdir()) == []
    assert _stamp(fake_tree)["status"] == "no_recovery_key"


def test_only_the_one_file_leaves_and_a_env_beside_it_stays(fake_tree: Path) -> None:
    """A .env in the folder the copy is sent from, and in the folder of the daily copies, stays on
    the host: what is handed to the transfer is the one file, never its folder."""
    backups = fake_tree / "backend" / "data" / "backups"
    (backups / "offsite").mkdir()
    for folder in (backups / "offsite", backups / "auto"):
        (folder / ".env").write_text(SENTINEL + "\n")

    proc = _run(fake_tree, BALANCE_BACKUP_RCLONE="vault:balance")

    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert sorted(p.name for p in (fake_tree / "dest").iterdir()) == ["balance_20260915.db"]
    args = (fake_tree / "rclone.args").read_text().splitlines()
    [source] = [a for a in args if not a.startswith("-") and a not in ("copy", "vault:balance/")]
    assert Path(source).is_file() is False and Path(source).name == "balance_20260915.db", "sent, then removed"
    assert (backups / "offsite" / ".env").read_text() == SENTINEL + "\n"
