"""The owner check reads `.git/` and the tracked files too, not only `backend/data/` (#1953).

`scripts/check_data_dir_owner.py` held every entry under `backend/data/` to the owner of
`backend/.env`, the service user. A root-owned entry elsewhere in the checkout (a reflog or a
directory under `.git/` after a git command run as root, a script a root session wrote) can stop an
update the service user runs, and nothing said so before it did. What git replaces by renaming over
it, and what is not git's, stops nothing, and a gate run as root writes both on every run: those
pass. Giving a file another owner takes root, so the cases that do so run only as root: the
development box's suite does, CI's runner does not.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import check_data_dir_owner as check  # noqa: E402 — the scripts directory is put on the path first

SERVICE = 65534  # `nobody`, standing in for the service user
needs_root = pytest.mark.skipif(os.geteuid() != 0, reason="gives files another owner; needs root")


def _install(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, git: bool = True) -> Path:
    """A checkout with an install in it: `.env`, a database under `data/`, one tracked script."""
    root = tmp_path / "balance"
    (root / "backend" / "data").mkdir(parents=True)
    (root / "scripts").mkdir()
    (root / "backend" / ".env").write_text("SECRET_KEY=test\n", encoding="utf-8")
    (root / "backend" / "data" / "balance.db").write_bytes(b"")
    (root / "scripts" / "notify.sh").write_text("#!/bin/sh\n", encoding="utf-8")
    if git:
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        subprocess.run(["git", "-C", str(root), "add", "scripts/notify.sh"], check=True)
        subprocess.run(
            ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid",
             "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", "commit", "-qm", "one"],
            check=True,
        )
    monkeypatch.setattr(check, "ROOT", root)
    monkeypatch.setattr(check, "ENV", root / "backend" / ".env")
    monkeypatch.setattr(check, "DATA", root / "backend" / "data")
    # An installed checkout is trusted for root's git system-wide (`safe.directory`); this stands
    # in for that setting, so root may list the tracked files of a tree the service user owns.
    monkeypatch.setenv("GIT_CONFIG_COUNT", "1")
    monkeypatch.setenv("GIT_CONFIG_KEY_0", "safe.directory")
    monkeypatch.setenv("GIT_CONFIG_VALUE_0", "*")
    return root


def _hand_to_the_service_user(root: Path) -> None:
    os.chown(root, SERVICE, SERVICE)
    for dirpath, dirnames, filenames in os.walk(root):
        for name in [*dirnames, *filenames]:
            os.lchown(Path(dirpath) / name, SERVICE, SERVICE)


@needs_root
def test_a_checkout_the_service_user_owns_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _install(tmp_path, monkeypatch)
    _hand_to_the_service_user(root)
    assert check.main() == 0
    out = capsys.readouterr().out
    assert "under backend/data, .git and the tracked files, all owned by nobody" in out, out


@needs_root
def test_a_root_owned_file_in_git_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _install(tmp_path, monkeypatch)
    _hand_to_the_service_user(root)
    os.chown(root / ".git" / "logs" / "HEAD", 0, 0)  # git appends to it in place: the update stops
    assert check.main() == 1
    out = capsys.readouterr().out
    assert "FAIL" in out and ".git/logs/HEAD  owner root" in out, out


@needs_root
def test_a_root_owned_directory_in_git_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _install(tmp_path, monkeypatch)
    _hand_to_the_service_user(root)
    os.chown(root / ".git" / "refs" / "heads", 0, 0)  # git cannot lock a branch it updates there
    assert check.main() == 1
    out = capsys.readouterr().out
    assert "FAIL" in out and ".git/refs/heads  owner root" in out, out


@needs_root
def test_what_a_gate_run_as_root_leaves_in_git_passes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Git replaces the index by renaming over it; the lock, the stamps and a harness's marker are
    not git's. None of them stops the update, and a gate run as root writes them on every run."""
    root = _install(tmp_path, monkeypatch)
    _hand_to_the_service_user(root)
    git = root / ".git"
    (git / "preflight.lock").write_text("pid=1\nmode=quick\n", encoding="utf-8")
    (git / "preflight-stamps").mkdir()
    (git / "preflight-stamps" / "backend").write_text("0" * 64, encoding="utf-8")
    (git / "sg-hook-once-x").write_bytes(b"")
    os.chown(git / "index", 0, 0)
    assert check.main() == 0
    out = capsys.readouterr().out
    assert "all owned by nobody" in out, out


@needs_root
def test_a_root_owned_tracked_file_is_named_and_an_untracked_one_is_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _install(tmp_path, monkeypatch)
    (root / "notes.txt").write_text("scratch\n", encoding="utf-8")
    _hand_to_the_service_user(root)
    os.chown(root / "scripts" / "notify.sh", 0, 0)
    os.chown(root / "notes.txt", 0, 0)
    assert check.main() == 1
    out = capsys.readouterr().out
    assert "scripts/notify.sh  owner root" in out, out
    assert "notes.txt" not in out, "an untracked file is no part of what an update replaces"


def test_a_checkout_git_cannot_list_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    # tmp_path is in no repository even where the temp directory sits inside one (#2661)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    _install(tmp_path, monkeypatch, git=False)
    assert check.main() == 0
    out = capsys.readouterr().out
    assert "under backend/data and .git, all owned by" in out, out
    assert "Nor the tracked files: git could not list them." in out, out


@needs_root
def test_a_data_dir_outside_the_checkout_names_its_file_instead_of_crashing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`BALANCE_DATA_DIR` may point outside the checkout; the report crashed on it (#2111, item 8)."""
    root = _install(tmp_path, monkeypatch)
    data = tmp_path / "srv" / "balance-data"
    data.mkdir(parents=True)
    (data / "balance.jsonl").write_text("{}\n", encoding="utf-8")
    monkeypatch.setattr(check, "DATA", data)
    _hand_to_the_service_user(root)
    _hand_to_the_service_user(data)
    os.chown(data / "balance.jsonl", 0, 0)
    assert check.main() == 1
    out = capsys.readouterr().out
    assert f"{data / 'balance.jsonl'}  owner root" in out, out
