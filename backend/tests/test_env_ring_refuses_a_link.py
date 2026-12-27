"""Root writes no copy of `.env` through a link the service user put down (#2093).

`install.sh` runs `rotate_secret --auto` and `heal_env_defaults --auto` as root, and copies and
prunes `.env` itself, in a tree whose `backend/` the service user may write. A link at
`backend/.env-backups` had root write a copy of every key into, and prune in, a folder that user
chose; a link inside the ring had root write through it. Each writer and the pruner now refuse
first. These tests plant the link, run the writer, and read the folder the link points at before
they read the refusal, so on the old code they fail on what root did there.
"""

from __future__ import annotations

import os
import subprocess
from collections.abc import Callable
from datetime import datetime, tzinfo
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import _env_sidecars, heal_env_defaults, rotate_secret
from tests.test_install_remote_url import INSTALL_SH, _block
from tests.test_rotate_secret_cli import PLACEHOLDER, _decrypts_to_plaintext, _make_db

DEAD_LINE = 'REPORT_ARCHIVE_DIR=BASE_DIR / "data" / "report_archives"\n'
#: The one stamp the frozen clocks below give, as the rotation and the installer spell it.
STAMP = "20261006T120000Z"
#: A user that owns nothing here; only root can hand a folder to it.
STRANGER = 65534
as_root = pytest.mark.skipif(os.geteuid() != 0, reason="only root can give a folder to another user")


@pytest.fixture
def box(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """`backend/` with a `.env` on the placeholder key and a dead line, a database on that key, and
    a scratch folder outside it, which is where a planted link points."""
    backend = tmp_path / "backend"
    backend.mkdir()
    (backend / ".gitignore").write_text("**/.env\n**/.env.*\n!**/.env*.example\n")
    subprocess.run(["git", "init", "-q"], cwd=backend, check=True)
    env = backend / ".env"
    db = backend / "balance.db"
    env.write_text(f"SECRET_KEY={PLACEHOLDER}\nDATABASE_URL=sqlite+aiosqlite:///{db}\n" + DEAD_LINE)
    _make_db(db, PLACEHOLDER)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(rotate_secret, "ENV_FILE", env)
    monkeypatch.setattr(rotate_secret, "REPO_ROOT", backend)
    monkeypatch.setattr(heal_env_defaults, "ENV_FILE", env)
    return SimpleNamespace(backend=backend, env=env, db=db, ring=backend / ".env-backups", scratch=scratch)


def _plant_ring_link(box: SimpleNamespace) -> None:
    box.ring.symlink_to(box.scratch, target_is_directory=True)


def _refusal(run: Callable[[], object]) -> str:
    """What `run` refused with, or "" when it ran through."""
    try:
        run()
    except SystemExit as exc:
        return str(exc)
    return ""


def _rotate() -> object:
    return rotate_secret.main(["--auto"])


def _heal(monkeypatch: pytest.MonkeyPatch) -> Callable[[], object]:
    monkeypatch.setattr(heal_env_defaults.sys, "argv", ["heal_env_defaults", "--auto"])
    return heal_env_defaults.main


def test_the_rotation_refuses_a_ring_that_is_a_link_and_writes_nothing_there(box) -> None:
    """The issue's acceptance, for the rotation: before, the copy of `.env` landed in the scratch folder."""
    _plant_ring_link(box)
    before = box.env.read_text()

    why = _refusal(_rotate)

    assert sorted(p.name for p in box.scratch.iterdir()) == [], "nothing written where the link points"
    assert "symbolic link" in why
    assert box.env.read_text() == before, ".env untouched"
    assert _decrypts_to_plaintext(box.db, PLACEHOLDER), "the database is still on the old key"


def test_the_heal_refuses_a_ring_that_is_a_link_and_writes_nothing_there(box, monkeypatch) -> None:
    """The issue's acceptance, for the heal: the copy it makes before it rewrites `.env`, and the
    app's old copies it moves from `data/env-backups/`, both went into the scratch folder."""
    legacy = box.backend / "data" / "env-backups"
    legacy.mkdir(parents=True)
    (legacy / ".env.20260901T101010123456").write_text("SECRET_KEY=old\n")
    _plant_ring_link(box)
    before = box.env.read_text()

    why = _refusal(_heal(monkeypatch))

    assert sorted(p.name for p in box.scratch.iterdir()) == [], "nothing written or moved where the link points"
    assert "symbolic link" in why
    assert box.env.read_text() == before, ".env is not rewritten without its copy"
    assert [p.name for p in legacy.iterdir()] == [".env.20260901T101010123456"], "the old copy stays put"


def test_the_legacy_move_alone_reports_the_refusal(box, monkeypatch, capsys) -> None:
    """With nothing to repair in `.env` the heal still moves the old copies; into a link it moves none."""
    box.env.write_text("SECRET_KEY=now\n")
    legacy = box.backend / "data" / "env-backups"
    legacy.mkdir(parents=True)
    (legacy / ".env.20260901T101010123456").write_text("SECRET_KEY=old\n")
    _plant_ring_link(box)

    assert _heal(monkeypatch)() == 0

    assert sorted(p.name for p in box.scratch.iterdir()) == []
    assert (legacy / ".env.20260901T101010123456").exists()
    assert "symbolic link" in capsys.readouterr().out


def test_the_legacy_folder_that_is_a_link_is_not_emptied(box, monkeypatch, capsys) -> None:
    """The other end of the same move: `data/env-backups` as a link had root carry every `.env.*` of
    the folder it points at into the ring."""
    box.env.write_text("SECRET_KEY=now\n")
    (box.backend / "data").mkdir()
    (box.scratch / ".env.production").write_text("SOMEONE_ELSES=key\n")
    (box.backend / "data" / "env-backups").symlink_to(box.scratch, target_is_directory=True)
    box.ring.mkdir()

    assert _heal(monkeypatch)() == 0

    assert [p.name for p in box.scratch.iterdir()] == [".env.production"]
    assert list(box.ring.iterdir()) == []
    assert "symbolic link" in capsys.readouterr().out


def test_the_pruner_refuses_a_ring_that_is_a_link_and_removes_nothing_there(box) -> None:
    names = [".env.bak-20260901120000", ".env.bak-20260902120000", ".env.bak-20260903120000"]
    for name in names:
        (box.scratch / name).write_text("not yours\n")
    _plant_ring_link(box)

    why = _refusal(lambda: _env_sidecars.prune_env_sidecars(box.env))

    assert sorted(p.name for p in box.scratch.iterdir()) == names
    assert "symbolic link" in why


def test_a_parent_of_env_that_is_a_link_is_refused(box) -> None:
    linked = box.scratch.parent / "linked-backend"
    linked.symlink_to(box.backend, target_is_directory=True)

    why = _refusal(lambda: _env_sidecars.ring_dir(linked / ".env"))

    assert not box.ring.exists(), "no ring made through the link"
    assert "symbolic link" in why


def test_a_link_inside_the_ring_is_not_written_through(box, monkeypatch) -> None:
    """A real ring holding a link at the name the rotation writes: before, root wrote `.env` into
    whatever the link named and made it 0600."""

    class _Frozen(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> _Frozen:
            return cls(2026, 10, 6, 12, 0, 0, tzinfo=tz)

    monkeypatch.setattr(rotate_secret, "datetime", _Frozen)
    victim = box.scratch / "victim"
    victim.write_text("untouched\n")
    victim.chmod(0o644)
    box.ring.mkdir()
    (box.ring / f".env.bak.{STAMP}").symlink_to(victim)

    why = _refusal(_rotate)

    assert victim.read_text() == "untouched\n", "root wrote through the link"
    assert victim.stat().st_mode & 0o777 == 0o644
    assert "symbolic link" in why


@as_root
def test_a_ring_that_belongs_to_another_user_is_refused(box) -> None:
    box.ring.mkdir()
    os.chown(box.ring, STRANGER, STRANGER)

    why = _refusal(_rotate)

    assert list(box.ring.iterdir()) == []
    assert "belongs to another user" in why


def _prune(box: SimpleNamespace) -> Callable[[], object]:
    return lambda: _env_sidecars.prune_env_sidecars(box.env)


@pytest.mark.parametrize("mode", [0o777, 0o770], ids=["others", "group"])
@pytest.mark.parametrize("writer", ["rotate", "heal", "prune"])
def test_a_ring_others_may_write_is_refused(box, monkeypatch, writer, mode) -> None:
    """A ring of the right user that others may write passed the tests above, and after them any
    of those others could put down the link root then wrote through: the service user opens its
    ring before step 3, and the chown keeps the mode. Refused like the link itself."""
    box.ring.mkdir()
    box.ring.chmod(mode)
    sidecars = [".env.bak-20260901120000", ".env.bak-20260902120000", ".env.bak-20260903120000"]
    for name in sidecars:
        (box.ring / name).write_text("old\n")
    before = box.env.read_text()
    run = {"rotate": _rotate, "heal": _heal(monkeypatch), "prune": _prune(box)}[writer]

    why = _refusal(run)

    assert sorted(p.name for p in box.ring.iterdir()) == sidecars, "nothing written, nothing pruned"
    assert box.env.read_text() == before, ".env untouched"
    assert "can be written by other users" in why


def test_a_folder_of_env_others_may_write_is_refused(box) -> None:
    """Whoever may write the folder of `.env` can swap the ring for a link after the check."""
    box.backend.chmod(0o777)
    before = box.env.read_text()

    why = _refusal(_rotate)

    assert not box.ring.exists(), "no ring made, no copy written"
    assert box.env.read_text() == before, ".env untouched"
    assert "can be written by other users" in why


def test_a_ring_made_here_passes_the_next_run_under_any_umask(box) -> None:
    """Made under the umask 002 of many desktop shells the ring would be 0775, and the next run
    would refuse the folder this one made: it is made 0700, as the hardening leaves it."""
    old = os.umask(0o002)
    try:
        ring = _env_sidecars.ring_dir(box.env)
    finally:
        os.umask(old)

    assert ring.stat().st_mode & 0o777 == 0o700
    assert _env_sidecars.ring_dir(box.env) == ring


def test_a_ring_of_this_process_or_of_the_tree_owner_is_used(box) -> None:
    """The refusal is not a refusal of every ring: the ordinary one, a real folder of the tree's
    owner, still gets the rotation's copy."""
    box.ring.mkdir()

    assert _rotate() == 0

    assert [p.name.startswith(".env.bak.") for p in box.ring.iterdir()] == [True]


# The installer's own copy and its pruning of that family, through the fences of #1115's test.

ENV_BLOCK = 'if [[ ! -f "$BACKEND_DIR/.env" ]]; then'
CHECK = "# NO COPY OF .env THROUGH A LINK (#2093)."
CHECK_FUNCTION = "env_ring_refusal() {"
STEP_START = "step_database() {\n"


def _installer(box: SimpleNamespace, **extra_env: str) -> subprocess.CompletedProcess[str]:
    """Step 4's check of the ring and its `.env` block, verbatim, with a `date` that always gives
    `STAMP`. On an installer without the check only the `.env` block runs. Since #2162 the check is
    a function step 4 calls at its start and again after the service user's turn."""
    shims = box.scratch.parent / "shims"
    shims.mkdir(exist_ok=True)
    (shims / "date").write_text(f"#!/bin/sh\necho {STAMP}\n")
    (shims / "date").chmod(0o755)
    text = INSTALL_SH.read_text(encoding="utf-8")
    if f"\n{CHECK_FUNCTION}\n" in text:
        start = text.index(STEP_START) + len(STEP_START)
        check = _block(CHECK_FUNCTION, "}") + text[start : text.index(ENV_BLOCK)]
    else:
        check = text[text.index(CHECK) : text.index(ENV_BLOCK)] if CHECK in text else ""
    script = "set -euo pipefail\n" f'BACKEND_DIR="{box.backend}"\n' + check + _block(ENV_BLOCK, "fi")
    env = {**os.environ, "PATH": f"{shims}:{os.environ['PATH']}", **extra_env}
    return subprocess.run(["bash", "-c", script], env=env, capture_output=True, text=True)


def test_the_installer_refuses_a_ring_that_is_a_link_and_writes_nothing_there(box) -> None:
    names = [f".env.bak.2026090{day}T000000Z" for day in (1, 2, 3)]
    for name in names:
        (box.scratch / name).write_text("not yours\n")
    _plant_ring_link(box)

    proc = _installer(box)

    assert sorted(p.name for p in box.scratch.iterdir()) == names, "nothing copied in, nothing pruned"
    assert proc.returncode != 0
    assert "symbolic link" in proc.stderr


def test_a_fresh_env_does_not_pass_a_ring_that_is_a_link(box) -> None:
    """Without `.env` the block writes no copy, but the steps after it use the ring: the rotation and
    the heal, and the hardening step, which chmods it, through a link as well."""
    box.env.unlink()
    (box.backend / ".env.example").write_text("SECRET_KEY=\n")
    _plant_ring_link(box)

    proc = _installer(box)

    assert proc.returncode != 0
    assert "symbolic link" in proc.stderr
    assert not box.env.exists(), "stopped before .env was made"


def test_the_installer_refuses_a_ring_that_holds_a_link(box) -> None:
    victim = box.scratch / "victim"
    victim.write_text("untouched\n")
    box.ring.mkdir()
    (box.ring / f".env.bak.{STAMP}").symlink_to(victim)

    proc = _installer(box)

    assert victim.read_text() == "untouched\n", "root wrote through the link"
    assert proc.returncode != 0
    assert "symbolic link" in proc.stderr
    assert [p.name for p in box.ring.iterdir()] == [f".env.bak.{STAMP}"], "no copy, no pruning"


@as_root
def test_the_installer_refuses_a_ring_that_belongs_to_another_user(box) -> None:
    box.ring.mkdir()
    os.chown(box.ring, STRANGER, STRANGER)

    proc = _installer(box)

    assert list(box.ring.iterdir()) == []
    assert proc.returncode != 0
    assert "belongs to another user" in proc.stderr


@pytest.mark.parametrize("folder", ["ring", "backend"])
def test_the_installer_refuses_a_folder_others_may_write(box, folder) -> None:
    box.ring.mkdir()
    getattr(box, folder).chmod(0o777)

    proc = _installer(box)

    assert list(box.ring.iterdir()) == [], "no copy written"
    assert proc.returncode != 0
    assert "can be written by other users" in proc.stderr


def test_the_installer_still_copies_into_its_own_ring(box) -> None:
    box.ring.mkdir()

    proc = _installer(box)

    assert proc.returncode == 0, proc.stderr
    assert [p.name for p in box.ring.iterdir()] == [f".env.bak.{STAMP}"]
    assert (box.ring / f".env.bak.{STAMP}").read_text() == box.env.read_text()


# `.env` ITSELF AS A LINK (#2162, item 2). The checks above covered `backend/` and the ring, not the
# file: a dangling link at `.env` had the installer's `cp` write the example wherever it pointed, and
# a link to a file had every writer copy that file into the ring, and the heal write through it.


def _link_env(box: SimpleNamespace, target: Path) -> None:
    box.env.unlink()
    box.env.symlink_to(target)


@pytest.mark.parametrize("posix", [False, True], ids=["cp-default", "POSIXLY_CORRECT"])
def test_the_installer_refuses_an_env_that_is_a_dangling_link(box, posix) -> None:
    """The issue's proof: `[[ ! -f .env ]]` holds for the dangling link. GNU cp refuses to write
    through one by itself, which ended the run with its own message; under POSIXLY_CORRECT it writes,
    and root's `cp` made the file the link named."""
    (box.backend / ".env.example").write_text("SECRET_KEY=\n")
    aimed = box.scratch / "made-by-root"
    _link_env(box, aimed)

    proc = _installer(box, **({"POSIXLY_CORRECT": "1"} if posix else {}))

    assert not aimed.exists(), "root wrote through the link"
    assert proc.returncode != 0
    assert "symbolic link" in proc.stderr
    assert not box.ring.exists(), "no ring made either"


def test_the_installer_copies_no_file_an_env_link_names_into_the_ring(box) -> None:
    other = box.scratch / "someone-elses.env"
    other.write_text("SOMEONE_ELSES=key\n")
    _link_env(box, other)
    box.ring.mkdir()

    proc = _installer(box)

    assert list(box.ring.iterdir()) == [], "the file the link names was copied into the ring"
    assert proc.returncode != 0
    assert "symbolic link" in proc.stderr
    assert other.read_text() == "SOMEONE_ELSES=key\n"


@pytest.mark.parametrize("writer", ["rotate", "heal", "prune"])
def test_a_writer_refuses_an_env_that_is_a_link(box, monkeypatch, writer) -> None:
    """`.env` links to a file of the same shape outside `backend/`: on the placeholder key, with a dead
    line. Before, the rotation and the heal copied that file into the ring, the heal wrote through the
    link, and the pruner pruned beside it."""
    other = box.scratch / "elsewhere.env"
    other.write_text(box.env.read_text())
    _link_env(box, other)
    box.ring.mkdir()
    sidecars = [".env.bak-20260901120000", ".env.bak-20260902120000", ".env.bak-20260903120000"]
    for name in sidecars:
        (box.ring / name).write_text("old\n")
    run = {"rotate": _rotate, "heal": _heal(monkeypatch), "prune": _prune(box)}[writer]

    why = _refusal(run)

    assert sorted(p.name for p in box.ring.iterdir()) == sidecars, "nothing copied in, nothing pruned"
    assert other.read_text() == f"SECRET_KEY={PLACEHOLDER}\nDATABASE_URL=sqlite+aiosqlite:///{box.db}\n" + DEAD_LINE
    assert box.env.is_symlink(), "the link is left for its owner to see"
    assert _decrypts_to_plaintext(box.db, PLACEHOLDER), "the database is still on the old key"
    assert "symbolic link" in why
