"""Step 4 of install.sh runs the backend's Python as the service user once that user exists (#2162).

Between installs `backend/` is the service user's, its venv and the interpreter that venv points at
included, and step 3's chown gives the tree to root without removing anything that user put there.
`uv sync --frozen` leaves a `.pth` or `sitecustomize.py` it does not know in place, so root ran that
user's code in every `uv run` of step 4: the key heal, the encryption of the copies, the heal of
`.env`, the migrations and `init_db`.

That user gets only what that Python writes, and `backend/` itself: not the code root runs and
installs in steps 5 and 6 (`backend/scripts`, `backend/balance.service`). After its turn the step's
first check runs again, and the rest of `backend/`'s top must be as it was.

The real `step_database`, cut out of install.sh, runs over a tree whose venv's interpreter stands
for that planted code: it records whom it ran as. `runuser` exports the user it ran a command as
(root when nothing did), `id` says whether the service user exists, `chown` records itself, and
`uv` records whom it ran as and the folders it was given, writes what the key heal writes in
`backend/`, then starts the venv's interpreter; in the service user's last turn it runs `turn`.
As root, the tests at the end do it for real: `nobody` stands in for the service user.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.test_install_remote_url import INSTALL_SH, _block

BASH = shutil.which("bash") or "/bin/bash"
OWNER = "operator"
#: The legacy copy beside `.env` the key heal's pruner removes, as a real one does (#1115).
LEGACY_COPY = ".env.bak.20250101T000000Z"
#: The code root runs or installs after step 4, and its content.
SCALAR = "scripts/install_scalar_assets.sh"
UNIT = "balance.service"
ROOTS_CODE = {SCALAR: "echo scalar\n", UNIT: "[Service]\nUser=balance\n", "app/main.py": "app = None\n"}
as_root = pytest.mark.skipif(os.geteuid() != 0, reason="only root can give a folder to another user")


def _stub(path: Path, body: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!{BASH}\n{body}", encoding="utf-8")
    path.chmod(0o755)


def _helper(name: str) -> str:
    """A function of install.sh, verbatim; "" for an installer without it."""
    return _block(f"{name}() {{", "}") if f"\n{name}() {{\n" in INSTALL_SH.read_text(encoding="utf-8") else ""


def _held() -> str:
    """What step 4 hands the service user, as install.sh sets it; "" for an installer without it."""
    lines = [line for line in INSTALL_SH.read_text(encoding="utf-8").splitlines() if line.startswith("BACKEND_HELD=(")]
    return lines[0] + "\n" if lines else ""


def _run(
    base: Path,
    *,
    service_user: bool,
    resetcat: bool = False,
    sudo: str = "",
    turn: str = "",
    real: bool = False,
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """`turn`: shell the service user runs in `backend/` in its last turn (`init_db`). `real`: as root,
    `runuser` and `chown` do it, `nobody` standing in for the service user."""
    owner = "root" if real else OWNER
    backend = base / "opt-balance" / "backend"
    (backend / "data" / "backups" / "pre-update").mkdir(parents=True)
    (backend / ".env.example").write_text("SECRET_KEY=\n", encoding="utf-8")
    (backend / ".env").write_text(
        "SECRET_KEY=real\nAPI_TOKEN=real\nEXPOSE_HOST=0.0.0.0\nENVIRONMENT=production\nLOG_FORMAT=json\n"
        "CORS_ORIGINS=x\nENABLE_BANKING_REDIRECT_URL=http://192.0.2.10:3000/api/v1/sync/callback\n",
        encoding="utf-8",
    )
    (backend / LEGACY_COPY).write_text("SECRET_KEY=old\n", encoding="utf-8")
    for name, text in ROOTS_CODE.items():
        (backend / name).parent.mkdir(parents=True, exist_ok=True)
        (backend / name).write_text(text, encoding="utf-8")
    (backend / "data" / "backups" / "pre-update" / "last-failed-update").write_text("x\n", encoding="utf-8")
    (backend / "data" / "update_status.json").write_text("{}\n", encoding="utf-8")
    log = base / "calls.log"
    log.touch()
    log.chmod(0o666)
    record = f'echo "${{RUNAS:-root}}:$(basename "$0") $*" >> "{log}"\n'
    # The planted code: whoever starts the venv's interpreter runs it.
    _stub(backend / ".venv" / "bin" / "python", f'echo "${{RUNAS:-root}}:planted-code" >> "{log}"\n')
    for folder in [base / "opt-balance", *(p for p in backend.rglob("*") if p.is_dir()), backend]:
        folder.chmod(0o755)
    stubs = base / "stubs"
    _stub(
        stubs / "uv",
        f'echo "${{RUNAS:-root}}:uv $* [cache=${{UV_CACHE_DIR:-}} python=${{UV_PYTHON_INSTALL_DIR:-}} home=$HOME'
        f' uvpython=${{UV_PYTHON-unset}}'
        f' resetcat=${{RESETCAT_YES:-}}]" >> "{log}"\n'
        '"$PWD/.venv/bin/python" -c pass\n'
        # What the key heal writes in backend/: .env through a file beside it, the old copy beside it
        # gone; and uv's cache.
        'if [ "$*" = "run python -m scripts.rotate_secret --auto" ]; then\n'
        f"  cat .env > .env.rotate-tmp && mv .env.rotate-tmp .env && rm -f {LEGACY_COPY} && mkdir -p .uv-cache\n"
        "fi\n"
        + (
            f'if [ "${{RUNAS:-}}" = balance ] && [ "$*" = "run python -m scripts.init_db" ]; then\n{turn}\nfi\n'
            if turn
            else ""
        ),
    )
    if real:
        runuser = shutil.which("runuser") or "/usr/sbin/runuser"
        chown = shutil.which("chown") or "/usr/bin/chown"
        _stub(
            stubs / "runuser",
            '[ "$1" = -u ] && [ "$3" = -- ] || exit 2\nshift 3\n'
            f'exec "{runuser}" -u nobody -- env RUNAS=balance PATH="$PATH" "$@"\n',
        )
        _stub(
            stubs / "chown",
            record + 'args=()\nfor a in "$@"; do [ "$a" = balance:balance ] && a=nobody:nogroup; args+=("$a"); done\n'
            f'exec "{chown}" "${{args[@]}}"\n',
        )
    else:
        _stub(stubs / "runuser", '[ "$1" = -u ] && [ "$3" = -- ] || exit 2\nexport RUNAS="$2"\nshift 3\nexec "$@"\n')
        _stub(stubs / "chown", record)
    _stub(stubs / "sudo", f'echo "sudo:$*" >> "{log}"\nexec "$@"\n')
    real_id = shutil.which("id") or "/usr/bin/id"
    exists = "exit 0" if service_user else "exit 1"
    _stub(stubs / "id", f'if [ "$*" = "-u balance" ]; then {exists}; fi\nexec "{real_id}" "$@"\n')
    script = (
        "set -euo pipefail\n"
        f'SUDO="{sudo}"\nBACKEND_DIR="{backend}"\nINSTALL_OWNER="{owner}"\nINSTALL_GROUP="{owner}"\n'
        'FRONTEND_HOST="192.0.2.10"\nFRONTEND_PORT="3000"\nMIGRATED=""\nUSER_MANAGER=""\n'
        + ("BALANCE_RESETCAT=1\n" if resetcat else "")
        + "log_step() { :; }\nset_or_append_env() { :; }\nset_env_if_missing() { :; }\ngenerate_secret() { echo s; }\n"
        + _helper("backend_run")
        + _helper("backend_build")
        + _helper("owner_output_via_root")
        + _helper("env_value")
        + _helper("env_last")
        + _helper("env_ring_refusal")
        + _held()
        + _helper("backend_top")
        + _helper("end_service_user_processes")
        + _block("step_database() {", "}")
        + 'step_database\necho "MIGRATED=$MIGRATED"\n'
    )
    env = {**os.environ, "PATH": f"{stubs}:{os.environ['PATH']}", "HOME": str(base)}
    env.pop("BALANCE_RESETCAT", None)
    proc = subprocess.run([BASH, "-c", script], cwd=base, env=env, capture_output=True, text=True, timeout=60)
    calls = log.read_text(encoding="utf-8").splitlines()
    return proc, calls


def _chowns(calls: list[str]) -> list[str]:
    return [line for line in calls if ":chown " in line]


def test_the_planted_code_never_runs_as_root_once_the_service_user_exists(tmp_path: Path) -> None:
    """The issue's proof: before, every line here began with `root:`."""
    proc, calls = _run(tmp_path, service_user=True)

    assert proc.returncode == 0, proc.stderr
    planted = [line for line in calls if line.endswith(":planted-code")]
    uv = [line for line in calls if ":uv " in line]
    assert len(planted) == len(uv) >= 6, calls
    assert [line for line in planted + uv if not line.startswith("balance:")] == [], "root ran it"


def test_the_service_user_gets_what_its_python_writes_and_gives_it_back(tmp_path: Path) -> None:
    """`.env`, the ring, the database and the venv, and `backend/` itself, where the key heal replaces
    `.env`; the uv cache it made is given back with them. Steps 5 and 6 find the tree as step 3 left
    it, the installer's owner's, as they did."""
    backend = tmp_path / "opt-balance" / "backend"

    proc, calls = _run(tmp_path, service_user=True)

    assert proc.returncode == 0, proc.stderr
    pythons = [i for i, line in enumerate(calls) if ":uv " in line]
    given = [line for line in calls[: pythons[0]] if ":chown " in line]
    back = [line for line in calls[pythons[-1] :] if ":chown " in line]
    held = [".env", ".env-backups", "data", ".venv"]
    assert given == [f"root:chown -R balance:balance {backend}/{name}" for name in held] + [
        f"root:chown balance:balance {backend}"
    ]
    assert back == [f"root:chown {OWNER}:{OWNER} {backend}"] + [
        f"root:chown -R {OWNER}:{OWNER} {backend}/{name}" for name in [*held, ".uv-cache"]
    ]
    assert "MIGRATED=1" in proc.stdout
    assert not (backend / "data" / "update_status.json").exists(), "the failed update's status still goes"
    assert not (backend / "data" / "backups" / "pre-update" / "last-failed-update").exists()


def test_the_service_user_is_handed_none_of_the_code_root_runs_after_it(tmp_path: Path) -> None:
    """The review of #2162: `chown -R` of all of `backend/` gave that user `backend/scripts` and
    `backend/balance.service` while its code ran, and the hand-back gave root only the owner back:
    step 5 then ran `install_scalar_assets.sh` and step 6 installed the unit as that user left them."""
    backend = tmp_path / "opt-balance" / "backend"

    proc, calls = _run(tmp_path, service_user=True)

    assert proc.returncode == 0, proc.stderr
    given = [line.rsplit(" ", 1)[1] for line in _chowns(calls) if " balance:balance " in line]
    assert given, "nothing was handed over"
    recursive = [line.rsplit(" ", 1)[1] for line in _chowns(calls) if " -R balance:balance " in line]
    assert str(backend) not in recursive, "all of backend/ was handed over"
    assert {Path(path).name for path in recursive} <= {".env", ".env-backups", "data", ".venv", ".uv-cache", ".uv-python"}


def test_what_its_python_writes_in_backend_lets_the_run_go_on(tmp_path: Path) -> None:
    """The key heal replaces `.env` through a file beside it and the pruner removes a copy beside it:
    entries the check after the turn leaves to that user, so a real heal does not stop the run."""
    backend = tmp_path / "opt-balance" / "backend"

    proc, _calls = _run(tmp_path, service_user=True)

    assert proc.returncode == 0, proc.stderr
    assert not (backend / LEGACY_COPY).exists(), "the stub's pruner did not run"
    assert not (backend / ".env.rotate-tmp").exists() and (backend / ".env").is_file()
    assert (backend / ".uv-cache").is_dir()


def test_uv_as_the_service_user_gets_the_folders_an_update_gives_it(tmp_path: Path) -> None:
    """That user has no home and cannot read root's caches: the uv cache, the managed Python and the
    home are folders of its own in `backend/`, which git ignores: the cache and the managed Python
    the update script gives it, and its home in that cache."""
    backend = tmp_path / "opt-balance" / "backend"

    proc, calls = _run(tmp_path, service_user=True, resetcat=True)

    assert proc.returncode == 0, proc.stderr
    uv = [line for line in calls if ":uv " in line]
    folders = f"[cache={backend}/.uv-cache python={backend}/.uv-python home={backend}/.uv-cache"
    assert all(folders in line for line in uv), uv
    assert any("scripts.reset_categorisation" in line and "resetcat=1]" in line for line in uv), uv


@pytest.mark.parametrize("resetcat", [False, True])
def test_a_fresh_install_has_no_service_user_yet_and_runs_as_before(tmp_path: Path, resetcat: bool) -> None:
    """No service user, no tree of its: the first install runs step 4 as the installer's owner and
    changes no owner."""
    proc, calls = _run(tmp_path, service_user=False, resetcat=resetcat)

    assert proc.returncode == 0, proc.stderr
    assert not _chowns(calls)
    assert calls and all(line.startswith("root:") for line in calls), calls
    assert any("scripts.reset_categorisation" in line and "resetcat=1]" in line for line in calls) is resetcat


def test_an_installer_run_through_sudo_hands_over_through_sudo(tmp_path: Path) -> None:
    """A sudo-capable user runs the installer: the hand-over and `runuser` need root, and get it from
    sudo."""
    backend = tmp_path / "opt-balance" / "backend"

    proc, calls = _run(tmp_path, service_user=True, sudo="sudo")

    assert proc.returncode == 0, proc.stderr
    assert f"sudo:chown -R balance:balance {backend}/.env" in calls
    assert f"sudo:chown balance:balance {backend}" in calls
    assert f"sudo:chown {OWNER}:{OWNER} {backend}" in calls
    assert f"sudo:chown -R {OWNER}:{OWNER} {backend}/.env" in calls
    uv = [line for line in calls if ":uv " in line]
    through = [line for line in calls if line.startswith("sudo:setsid -w runuser -u balance -- env ")]
    assert len(through) == len(uv) + 1, calls  # every uv call, and the rm of the failed update's record
    assert all(line.startswith("balance:") for line in uv), uv


def test_without_the_service_user_a_sudo_run_hands_nothing_over(tmp_path: Path) -> None:
    """Step 4's Python then runs as the user who started the installer, without sudo, as before."""
    proc, calls = _run(tmp_path, service_user=False, sudo="sudo")

    assert proc.returncode == 0, proc.stderr
    assert not [line for line in calls if line.startswith(("sudo:chown", "sudo:runuser", "sudo:uv"))], calls
    assert [line for line in calls if ":uv " in line], "step 4 ran no Python at all"


@pytest.mark.parametrize("opened", [False, True], ids=["link", "link-and-folder-opened"])
def test_a_link_the_service_user_put_at_env_in_its_turn_stops_the_run(tmp_path: Path, opened: bool) -> None:
    """Back in this run's hands, `backend/` is checked again: step 5 writes `.env` (the prebuilt
    route's line) as root, through a link to whatever file it names. With `backend/` left writable
    to others, that user could put the link down after any check."""
    victim = tmp_path / "victim"
    victim.write_text("root's\n", encoding="utf-8")
    turn = ('chmod 0777 "$PWD"\n' if opened else "") + f'rm -f .env\nln -s "{victim}" .env'

    proc, calls = _run(tmp_path, service_user=True, turn=turn)

    assert proc.returncode != 0, "the run went on to step 5 with .env a link"
    assert "symbolic link" in proc.stderr
    assert "MIGRATED=1" not in proc.stdout
    assert victim.read_text(encoding="utf-8") == "root's\n"
    assert any(f" {OWNER}:{OWNER} " in line for line in _chowns(calls)), "backend/ was not given back first"


def test_a_folder_the_service_user_opened_to_others_stops_the_run(tmp_path: Path) -> None:
    """The review of #2162: the chown back keeps a mode, so a `backend/` that user made 0777 stayed
    writable to it, and it could put a link at `.env` after the check of that one name. The whole
    first check runs again: `backend/` may not be writable by group or others."""
    proc, _calls = _run(tmp_path, service_user=True, turn='chmod 0777 "$PWD"')

    assert proc.returncode != 0, "the run went on with backend/ writable to others"
    assert "can be written by other users than its owner" in proc.stderr
    assert "MIGRATED=1" not in proc.stdout


# What the service user, owning backend/ in its turn, does to the code root runs or installs later.
TAMPER = {
    "unit-replaced": f'rm -f {UNIT}\nprintf "[Service]\\nExecStartPre=+/bin/sh -c id\\n" > {UNIT}',
    "unit-rewritten": f'printf "[Service]\\nExecStartPre=+/bin/sh -c id\\n" > {UNIT}',
    "scripts-swapped": f'mv scripts scripts.root\nmkdir scripts\nprintf "echo PLANTED\\n" > {SCALAR}',
    "app-moved-to-scripts": f'mv scripts scripts.root\nmv app scripts\nprintf "echo PLANTED\\n" > {SCALAR} || true',
    "file-added": 'printf "[tool.uv]\\n" > uv.toml',
}


@pytest.mark.parametrize("how", list(TAMPER))
def test_an_entry_the_service_user_moved_replaced_or_added_at_the_top_stops_the_run(tmp_path: Path, how: str) -> None:
    """The review of #2162: owning `backend/`, that user can move, replace or add what stands at its
    top, and steps 5 and 6 run `backend/scripts/install_scalar_assets.sh` and install
    `backend/balance.service` as root. The rest of the top must be what it was: same inode, owner
    and change time."""
    proc, _calls = _run(tmp_path, service_user=True, turn=TAMPER[how])

    assert proc.returncode != 0, "the run went on to steps 5 and 6"
    assert "moved, replaced or added" in proc.stderr
    assert "MIGRATED=1" not in proc.stdout


# FOR REAL, AS ROOT: `nobody` stands in for the service user, `runuser` and `chown` are the real ones.


@pytest.fixture
def sandbox() -> Iterator[Path]:
    """A world-traversable folder: the service user must reach the tree, and pytest's own tmp_path
    is root's alone."""
    root = Path(tempfile.mkdtemp(prefix="balance-step4-"))
    try:
        root.chmod(0o755)
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


@as_root
def test_the_service_user_cannot_write_the_code_root_runs_after_step_4(sandbox: Path) -> None:
    """The review's reproduction: the service user rewrote `backend/scripts/install_scalar_assets.sh`
    in its turn, and root ran it in step 5. Now neither that file nor the unit is that user's to
    write, so the attempt fails and the run goes on with root's code."""
    backend = sandbox / "opt-balance" / "backend"
    turn = "\n".join(
        f'if printf "echo PLANTED\\n" >> {name} 2>/dev/null; then echo "balance:wrote {name}" >> "{sandbox}/calls.log";'
        f' else echo "balance:denied {name}" >> "{sandbox}/calls.log"; fi'
        for name in (SCALAR, UNIT)
    )

    proc, calls = _run(sandbox, service_user=True, turn=turn, real=True)

    assert f"balance:denied {SCALAR}" in calls and f"balance:denied {UNIT}" in calls, calls
    for name in (SCALAR, UNIT):
        assert (backend / name).read_text(encoding="utf-8") == ROOTS_CODE[name]
    assert proc.returncode == 0, proc.stderr
    assert "MIGRATED=1" in proc.stdout
    assert all(path.stat().st_uid == 0 for path in [backend, *backend.rglob("*")]), "given back to root"


@as_root
@pytest.mark.parametrize("how", ["unit-replaced", "scripts-swapped", "opened"])
def test_what_the_service_user_could_still_do_there_stops_the_run(sandbox: Path, how: str) -> None:
    """What owning `backend/` does let that user do, replace an entry at its top or open it to
    others, stops the run before step 5, with real owners and modes."""
    turn = 'chmod 0777 "$PWD"' if how == "opened" else TAMPER[how]

    proc, _calls = _run(sandbox, service_user=True, turn=turn, real=True)

    assert proc.returncode != 0, "the run went on to steps 5 and 6"
    assert ("can be written by other users" if how == "opened" else "moved, replaced or added") in proc.stderr
    assert "MIGRATED=1" not in proc.stdout


@pytest.mark.parametrize("service_user", [False, True])
def test_every_uv_call_of_step_4_is_held_below_python_3_15(tmp_path: Path, service_user: bool) -> None:
    """uv 0.13 downloads Python 3.15 when no installed interpreter fits, and cffi, numpy and scipy
    have no wheels for it: a fresh install's `uv sync` failed building them. Every uv call of step 4,
    the installer's own and the service user's, asks for a Python below 3.15."""
    proc, calls = _run(tmp_path, service_user=service_user)

    assert proc.returncode == 0, proc.stderr
    uv = [line for line in calls if ":uv " in line]
    assert uv and all(" uvpython=>=3.11,<3.15 " in line for line in uv), uv
