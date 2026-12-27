"""The `.env` copies the app kept under `data/env-backups/` before #1115 move into the ring (#2046).

Since #1115 the app keeps its copies in `backend/.env-backups/`, outside `data/`, so a copy of the
data is not a copy of the keys. The copies it made before that stayed where they were, each holding
SECRET_KEY and API_TOKEN in clear text, and every plain copy of `data/` still carried them. The heal
that `install.sh` and `apply_update.sh` run with `--auto` now moves them, but only into a ring that
already exists: the installer makes it beside the unit that may write it, and a ring made here on a
box whose unit predates #1115 would take away the app's fallback copy on every save.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import _env_sidecars, heal_env_defaults

REPO = Path(__file__).resolve().parents[2]
DEAD_LINE = 'REPORT_ARCHIVE_DIR=BASE_DIR / "data" / "report_archives"\n'


@pytest.fixture
def box(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    env = tmp_path / ".env"
    env.write_text("SECRET_KEY=now\n", encoding="utf-8")
    legacy = tmp_path / "data" / "env-backups"
    legacy.mkdir(parents=True)
    monkeypatch.setattr(heal_env_defaults, "ENV_FILE", env)
    return SimpleNamespace(env=env, legacy=legacy, ring=tmp_path / ".env-backups")


def _run(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], *, auto: bool) -> str:
    argv = ["heal_env_defaults", "--auto"] if auto else ["heal_env_defaults"]
    monkeypatch.setattr(heal_env_defaults.sys, "argv", argv)
    assert heal_env_defaults.main() == 0
    return capsys.readouterr().out


def _copy(folder: Path, day: int, content: str | None = None) -> str:
    """One copy as the app names it, `.env.<%Y%m%dT%H%M%S%f>`, readable by others as before #1115."""
    name = f".env.202609{day:02d}T101010123456"
    path = folder / name
    path.write_text(content if content is not None else f"SECRET_KEY=old-{day}\n", encoding="utf-8")
    path.chmod(0o644)
    return name


def _names(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.iterdir())


def test_an_install_moves_the_copies_into_the_ring_and_removes_the_folder(box, monkeypatch, capsys) -> None:
    """#2046's acceptance: a filled `data/env-backups/` is gone after the step, its copies in the ring."""
    box.ring.mkdir()
    names = [_copy(box.legacy, day) for day in (1, 2, 3)]
    contents = {name: (box.legacy / name).read_text(encoding="utf-8") for name in names}

    out = _run(monkeypatch, capsys, auto=True)

    assert not box.legacy.exists(), "the emptied folder is removed"
    assert box.legacy.parent.is_dir(), "data/ itself stays"
    assert _names(box.ring) == names
    for name in names:
        moved = box.ring / name
        assert moved.read_text(encoding="utf-8") == contents[name]
        assert stat.S_IMODE(moved.stat().st_mode) == 0o600
        assert name in out
    for content in contents.values():
        assert content.strip() not in out, "names only, never contents"


def test_the_ring_keeps_the_newest_ten_and_never_touches_a_sidecar(box, monkeypatch, capsys) -> None:
    box.ring.mkdir()
    legacy = [_copy(box.legacy, day) for day in range(1, 13)]
    in_ring = [_copy(box.ring, day) for day in (20, 21, 22)]
    (box.ring / ".env.bak.20260915T000000Z").write_text("rotation\n", encoding="utf-8")
    (box.ring / ".env.newkey.20260915T000000Z").write_text("stash\n", encoding="utf-8")

    _run(monkeypatch, capsys, auto=True)

    app_family = sorted(p.name for p in box.ring.glob(".env.[0-9]*"))
    assert app_family == sorted(legacy + in_ring)[-10:]
    assert (box.ring / ".env.bak.20260915T000000Z").read_text(encoding="utf-8") == "rotation\n"
    assert (box.ring / ".env.newkey.20260915T000000Z").read_text(encoding="utf-8") == "stash\n"
    assert not box.legacy.exists()


def test_a_dry_run_moves_nothing_and_names_what_would_move(box, monkeypatch, capsys) -> None:
    box.ring.mkdir()
    names = [_copy(box.legacy, day) for day in (1, 2)]

    out = _run(monkeypatch, capsys, auto=False)

    assert _names(box.legacy) == names
    assert _names(box.ring) == []
    for name in names:
        assert f"would move {name}" in out


def test_a_name_already_in_the_ring_is_never_overwritten(box, monkeypatch, capsys) -> None:
    box.ring.mkdir()
    name = _copy(box.legacy, 5, "SECRET_KEY=legacy\n")
    _copy(box.ring, 5, "SECRET_KEY=ring\n")

    out = _run(monkeypatch, capsys, auto=True)

    assert (box.ring / name).read_text(encoding="utf-8") == "SECRET_KEY=ring\n"
    assert (box.legacy / name).read_text(encoding="utf-8") == "SECRET_KEY=legacy\n"
    assert box.legacy.is_dir()
    assert name in out


def test_a_foreign_file_stays_and_so_does_its_folder(box, monkeypatch, capsys) -> None:
    box.ring.mkdir()
    names = [_copy(box.legacy, day) for day in (1, 2)]
    (box.legacy / "notes.txt").write_text("mine\n", encoding="utf-8")

    _run(monkeypatch, capsys, auto=True)

    assert _names(box.ring) == names
    assert _names(box.legacy) == ["notes.txt"]


def test_a_copy_that_cannot_move_stops_neither_the_others_nor_the_heal(box, monkeypatch, capsys) -> None:
    box.ring.mkdir()
    box.env.write_text("SECRET_KEY=now\n" + DEAD_LINE, encoding="utf-8")
    stuck, *others = [_copy(box.legacy, day) for day in (1, 2, 3)]
    real_move = _env_sidecars._move_copy

    def _move(src, dst):
        if Path(src).name == stuck:
            raise PermissionError(13, "Permission denied")
        return real_move(src, dst)

    monkeypatch.setattr(_env_sidecars, "_move_copy", _move)

    out = _run(monkeypatch, capsys, auto=True)

    assert sorted(p.name for p in box.ring.glob(".env.[0-9]*")) == others
    assert _names(box.legacy) == [stuck], "the stuck copy stays, and so does its folder"
    assert stuck in out
    assert "REPORT_ARCHIVE_DIR" not in box.env.read_text(encoding="utf-8"), "the heal still ran"


def test_no_legacy_folder_makes_no_ring_and_says_nothing(tmp_path, monkeypatch, capsys) -> None:
    env = tmp_path / ".env"
    env.write_text("SECRET_KEY=now\n", encoding="utf-8")
    monkeypatch.setattr(heal_env_defaults, "ENV_FILE", env)

    out = _run(monkeypatch, capsys, auto=True)

    assert not (tmp_path / ".env-backups").exists()
    assert "env-backups" not in out


def test_a_second_run_does_nothing(box, monkeypatch, capsys) -> None:
    box.ring.mkdir()
    names = [_copy(box.legacy, day) for day in (1, 2, 3)]
    _run(monkeypatch, capsys, auto=True)
    assert _names(box.ring) == names, "the first run moved them"

    out = _run(monkeypatch, capsys, auto=True)

    assert _names(box.ring) == names
    assert not box.legacy.exists()
    assert "env-backups" not in out


def test_the_copies_move_when_there_is_no_env_file(box, monkeypatch, capsys) -> None:
    box.ring.mkdir()
    box.env.unlink()
    names = [_copy(box.legacy, day) for day in (1, 2)]

    _run(monkeypatch, capsys, auto=True)

    assert _names(box.ring) == names
    assert not box.legacy.exists()


def test_without_a_ring_the_copies_stay_and_no_ring_is_made(box, monkeypatch, capsys) -> None:
    """A ring made here, on a box whose unit predates #1115, turns the app's fallback off: its
    mkdir then succeeds on the existing directory and the open fails read-only, so every save
    would go without a safety copy. Only `install.sh`, which installs that unit, makes the ring."""
    names = [_copy(box.legacy, day) for day in (1, 2)]

    out = _run(monkeypatch, capsys, auto=True)

    assert not box.ring.exists()
    assert _names(box.legacy) == names
    assert "left in place" in out
    assert "re-run install.sh as root" in out


def test_the_ring_and_the_old_folder_are_the_app_s() -> None:
    """The keep and the old place mirror `system.py`; the mover is stdlib-only, so it cannot import them."""
    from app.api.v1.endpoints import system

    assert _env_sidecars.APP_RING_KEEP == system.ENV_BACKUP_KEEP
    assert system._ENV_BACKUP_FALLBACK_DIR.relative_to(system.ENV_FILE.parent) == _env_sidecars.LEGACY_RING_DIR


@pytest.mark.parametrize("script", ["install.sh", "scripts/apply_update.sh"])
def test_every_install_and_update_runs_the_move(script: str) -> None:
    assert "scripts.heal_env_defaults --auto" in (REPO / script).read_text(encoding="utf-8")


# ── The way to the old copies, and each copy on it, is checked (#2162, item 4) ───────────────────
# `data/` is the service's own folder (its unit may write it), so a link at `data/` and a copy that
# became a link after the listing are both that user's to put down. Before, only `env-backups/`
# itself was checked, and a moved link was made 0600 through.

STRANGER = 65534
as_root = pytest.mark.skipif(os.geteuid() != 0, reason="only root can give a folder to another user")


def test_a_data_folder_that_is_a_link_is_refused_and_nothing_moves(tmp_path) -> None:
    """The issue's proof: `backend/data` a link to a folder holding `env-backups/.env.<stamp>`. Before,
    root carried that copy out of the folder the link named and into the ring."""
    backend = tmp_path / "backend"
    backend.mkdir()
    env = backend / ".env"
    env.write_text("SECRET_KEY=now\n", encoding="utf-8")
    (backend / ".env-backups").mkdir(mode=0o700)
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "env-backups").mkdir(parents=True)
    name = _copy(elsewhere / "env-backups", 1, "SOMEONE_ELSES=key\n")
    (backend / "data").symlink_to(elsewhere, target_is_directory=True)

    report = _env_sidecars.move_legacy_ring(env, apply=True)

    assert (elsewhere / "env-backups" / name).is_file(), "root carried the copy out of the folder the link names"
    assert _names(backend / ".env-backups") == []
    assert report.moved == []
    assert any("data/ is a symbolic link" in line for line in report.failed), report.failed


@as_root
@pytest.mark.parametrize("folder", ["data", "data/env-backups"])
def test_a_folder_of_another_user_on_the_way_is_refused(box, folder) -> None:
    box.ring.mkdir()
    name = _copy(box.legacy, 1)
    os.chown(box.env.parent / folder, STRANGER, STRANGER)

    report = _env_sidecars.move_legacy_ring(box.env, apply=True)

    assert (box.legacy / name).is_file(), "root moved the copy out of another user's folder"
    assert _names(box.ring) == []
    assert any(f"{folder}/ belongs to another user" in line for line in report.failed), report.failed


def test_a_copy_that_became_a_link_after_the_listing_moves_nothing_through_it(box, tmp_path, monkeypatch) -> None:
    """The issue's other proof: a listed copy swapped for a link before it moves. Before, the rename
    carried the link into the ring and the chmod after it set the file the link named to 0600."""
    box.ring.mkdir()
    name = _copy(box.legacy, 1)
    victim = tmp_path / "victim"
    victim.write_text("root's\n", encoding="utf-8")
    victim.chmod(0o644)
    swapped: list[str] = []
    listed = _env_sidecars._is_regular

    def _listed_then_swapped(path: Path) -> bool:
        regular = listed(path)
        if path == box.legacy / name and not swapped:
            path.unlink()
            path.symlink_to(victim)
            swapped.append(path.name)
        return regular

    monkeypatch.setattr(_env_sidecars, "_is_regular", _listed_then_swapped)

    report = _env_sidecars.move_legacy_ring(box.env, apply=True)

    assert swapped == [name], "the copy was never swapped: this test measured nothing"
    assert stat.S_IMODE(victim.stat().st_mode) == 0o644, "the chmod went through the link"
    assert victim.read_text(encoding="utf-8") == "root's\n"
    assert [p.name for p in box.ring.iterdir() if p.is_symlink()] == [], "a link was carried into the ring"
    assert report.moved == []
    assert any(name in line and "symbolic link" in line for line in report.failed), report.failed
