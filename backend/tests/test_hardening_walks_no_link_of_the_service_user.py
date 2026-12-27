"""The hardening step's folders and venv are made at their names, the venv by the service user (#2190, item 7).

`ensure_dirs` in `scripts/migrate_to_hardened_service.sh` ran root's `mkdir -p` over
`backend/data`, `frontend/.next/cache`, `frontend/.playwright-browsers` and `backend/.uv-python`,
through any link on the way: parts of the tree were the service user's (the installer's step 4 lends
it `backend/data` and the uv folders), so a link it left made root's folder where it pointed.
`ensure_readable_venv` ran root's `uv venv --clear` and `uv sync` against `backend/.uv-python`, a
folder that user may have filled with an interpreter of its own (uv runs the one it finds), and
`--clear` emptied whatever a link at `backend/.venv` named; it also `cp -a`d root's cached CPython
over a name that user may have put there.

These cut the functions out of the script and run them against a tree of the test's own, with
stand-ins: `sudo -n` runs what it is given, `runuser` marks what runs under it (RUNAS), `uv` writes
who ran it.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
HARDEN_SH = REPO / "scripts" / "migrate_to_hardened_service.sh"
BASH = shutil.which("bash") or "/bin/bash"


def _function(name: str) -> str:
    lines = HARDEN_SH.read_text(encoding="utf-8").splitlines()
    if f"{name}() {{" not in lines:
        return ""
    start = lines.index(f"{name}() {{")
    return "\n".join(lines[start : lines.index("}", start) + 1]) + "\n"


@pytest.fixture
def app() -> Iterator[Path]:
    root = Path(tempfile.mkdtemp(prefix="balance-harden-"))
    try:
        root.chmod(0o755)
        (root / "app" / "backend").mkdir(parents=True)
        (root / "app" / "frontend").mkdir()
        (root / "outside").mkdir()
        yield root
    finally:
        shutil.rmtree(root, ignore_errors=True)


def _run(app: Path, body: str, *, home: Path | None = None) -> subprocess.CompletedProcess[str]:
    stubs = app / "stubs"
    stubs.mkdir(exist_ok=True)
    log = app / "uv.log"
    bodies = {
        "sudo": '[ "$1" = -n ] && shift\nexec "$@"\n',
        "runuser": '[ "$1" = -u ] && [ "$3" = -- ] || exit 2\nexport RUNAS="$2"\nshift 3\nexec "$@"\n',
        # A uv that makes the venv a managed interpreter would leave: bin/python a link into /usr.
        "uv": (
            f'echo "${{RUNAS:-root}} $1" >> "{log}"\n'
            'if [ "$1" = venv ]; then d="${@: -1}"; mkdir -p "$d/.venv/bin"; ln -sfn /usr/bin/env "$d/.venv/bin/python"; fi\n'
        ),
    }
    for name, text in bodies.items():
        (stubs / name).write_text(f"#!{BASH}\n" + text, encoding="utf-8")
        (stubs / name).chmod(0o755)
    script = (
        "set -euo pipefail\n"
        f'APP_DIR="{app / "app"}"\nSERVICE_USER=balance\nUV_PYTHON_INSTALL_DIR="$APP_DIR/backend/.uv-python"\n'
        'log() { echo "[harden] $*"; }\n'
        + "".join(_function(name) for name in (
            "runroot", "as_service", "as_service_live", "venv_readable", "make_dir", "ensure_dirs", "ensure_readable_venv", "rebuild_venv"))
        + body
    )
    env = {"PATH": f"{stubs}:{os.environ['PATH']}", "HOME": str(home or app)}
    return subprocess.run([BASH, "-c", script], cwd=app, env=env, capture_output=True, text=True, timeout=60, check=False)


@pytest.mark.parametrize("link", ["backend", "frontend/.next"])
def test_a_link_on_the_way_makes_no_folder_where_it_points(app: Path, link: str) -> None:
    """The issue's proof: a link in the tree to a root folder; no folder is made there as root."""
    name = app / "app" / link
    if name.is_dir():
        name.rmdir()
    name.parent.mkdir(parents=True, exist_ok=True)
    name.symlink_to(app / "outside")

    proc = _run(app, "ensure_dirs\necho REACHED\n")

    assert list((app / "outside").iterdir()) == [], "root made a folder through the link"
    assert proc.returncode != 0 and "REACHED" not in proc.stdout, "the step went on past a link"
    assert "symbolic link" in proc.stderr, proc.stderr


def test_the_folders_are_made_where_no_link_is(app: Path) -> None:
    proc = _run(app, "ensure_dirs\n")

    assert proc.returncode == 0, proc.stderr
    for folder in ("backend/data", "frontend/.next/cache", "frontend/.playwright-browsers", "backend/.uv-python"):
        assert (app / "app" / folder).is_dir() and not (app / "app" / folder).is_symlink(), folder


def test_the_venv_is_built_by_the_service_user_never_by_root(app: Path) -> None:
    """Root's uv ran the interpreter it found in `.uv-python`; the service user's runs only its own."""
    proc = _run(app, 'VENV_UV=""\nensure_readable_venv\nrebuild_venv\n')

    ran = (app / "uv.log").read_text(encoding="utf-8").splitlines()
    assert ran == ["balance venv", "balance sync"], ran
    assert proc.returncode == 0, proc.stderr
    # The main flow is one function since #2220, its lines indented.
    main = [line.strip() for line in HARDEN_SH.read_text(encoding="utf-8").split("# ── Main", 1)[1].splitlines()]
    assert main.index("do_chown") < main.index("rebuild_venv"), "the service user builds it in a tree that is its own"


def test_a_venv_that_is_a_link_is_left_alone_and_stops_the_step(app: Path) -> None:
    victim = app / "outside" / "kept"
    victim.write_text("root's\n", encoding="utf-8")
    (app / "app" / "backend" / ".venv").symlink_to(app / "outside")

    proc = _run(app, 'VENV_UV=""\nensure_readable_venv\nrebuild_venv\necho REACHED\n')

    assert victim.read_text(encoding="utf-8") == "root's\n"
    assert not (app / "uv.log").exists(), "uv ran against the link"
    assert proc.returncode != 0 and "REACHED" not in proc.stdout
    assert "symbolic link" in proc.stderr, proc.stderr


def test_the_cached_interpreter_is_not_copied_over_what_the_service_user_put_there(app: Path) -> None:
    """Root's cached CPython goes in only where its name is free. Over a copy the service user left,
    `cp -a` writes each file through a link at its name: here one to a root file."""
    home = app / "home"
    cached = home / ".local" / "share" / "uv" / "python" / "cpython-3.11.9-linux"
    (cached / "bin").mkdir(parents=True)
    (cached / "bin" / "python3.11").write_text("root's build\n", encoding="utf-8")
    victim = app / "outside" / "shadow"
    victim.write_text("root's\n", encoding="utf-8")
    planted = app / "app" / "backend" / ".uv-python" / cached.name / "bin"
    planted.mkdir(parents=True)
    (planted / "python3.11").symlink_to(victim)

    proc = _run(app, 'VENV_UV=""\nensure_readable_venv\n', home=home)

    assert victim.read_text(encoding="utf-8") == "root's\n", "root copied its build through the link"
    assert proc.returncode == 0, proc.stderr
