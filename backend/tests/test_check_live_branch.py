"""#1362 — the live service does not start from a development branch, uncommitted changes on
main, a detached HEAD, or a main holding commits origin/main does not.

`scripts.check_live_branch` runs before `init_db` in `balance.service` and refuses each of those;
everything it cannot read (no `.git`, no `origin` remote, an index format it does not parse, …)
starts as before — a brake that cannot see the tree must not take the app down.
"""
from __future__ import annotations

import hashlib
import os
import struct
import subprocess
from pathlib import Path

import pytest

from scripts import check_live_branch


def _repo(tmp_path: Path, head: str) -> Path:
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "HEAD").write_text(head + "\n", encoding="utf-8")
    return tmp_path


def _blob_id(path: Path) -> bytes:
    """The blob id git would record for `path` now, or zeros when it is not on disk."""
    if not path.is_symlink() and not path.exists():
        return b"\x00" * 20
    data = os.readlink(path).encode() if path.is_symlink() else path.read_bytes()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).digest()


def _write_index(git_dir: Path, entries: list[tuple[str, int, int]]) -> None:
    """A minimal, valid v2 git index: `entries` is (repo-relative path, size, mtime seconds). The
    blob id is the file's CURRENT content, as `git add` would have written it."""
    body = b""
    for name, size, mtime_s in entries:
        name_bytes = name.encode("utf-8")
        fixed = struct.pack(
            ">10I20sH",
            0, 0,  # ctime s/ns
            mtime_s, 0,  # mtime s/ns
            0, 0, 0o100644, 0, 0,  # dev, ino, mode, uid, gid
            size,
            _blob_id(git_dir.parent / name),
            min(len(name_bytes), 0x0FFF),  # flags: name length only, no stage/extended bits
        )
        raw_len = len(fixed) + len(name_bytes)
        padded_len = ((raw_len // 8) + 1) * 8
        entry = fixed + name_bytes + b"\x00" * (padded_len - raw_len)
        body += entry
    header = struct.pack(">4sII", b"DIRC", 2, len(entries))
    (git_dir / "index").write_bytes(header + body)


def test_main_starts(tmp_path: Path) -> None:
    assert check_live_branch.main(_repo(tmp_path, "ref: refs/heads/main")) == 0


def test_a_feature_branch_does_not_start_and_says_which(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert check_live_branch.main(_repo(tmp_path, "ref: refs/heads/nacht/1354-niet-onthouden")) == 1
    err = capsys.readouterr().err
    assert "'nacht/1354-niet-onthouden'" in err
    assert "switch main" in err


def test_an_unreadable_head_starts(tmp_path: Path) -> None:
    """An empty HEAD file is neither a branch ref nor a 40-hex sha — nothing this script can name."""
    assert check_live_branch.main(_repo(tmp_path, "")) == 0


def test_a_detached_head_does_not_start(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The owner's decision on #1362, 27 September 2026: a checked-out tag or bare commit refuses,
    same as a named feature branch — nothing here can tell the operator "switch back to WHAT"."""
    sha = "3f1c2d9e8b7a6f5e4d3c2b1a0f9e8d7c6b5a4f3e"
    assert check_live_branch.main(_repo(tmp_path, sha)) == 1
    err = capsys.readouterr().err
    assert "detached HEAD" in err


def test_no_git_directory_starts(tmp_path: Path) -> None:
    assert check_live_branch.main(tmp_path) == 0


def test_a_worktree_reads_its_own_head(tmp_path: Path) -> None:
    gitdir = tmp_path / "real-git"
    gitdir.mkdir()
    (gitdir / "HEAD").write_text("ref: refs/heads/feature\n", encoding="utf-8")
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / ".git").write_text(f"gitdir: {gitdir}\n", encoding="utf-8")
    assert check_live_branch.head_branch(tree) == "feature"
    assert check_live_branch.main(tree) == 1


class TestDetached:
    def test_a_branch_ref_is_not_detached(self, tmp_path: Path) -> None:
        assert check_live_branch.head_is_detached(_repo(tmp_path, "ref: refs/heads/main")) is False

    def test_a_raw_sha_is_detached(self, tmp_path: Path) -> None:
        sha = "3f1c2d9e8b7a6f5e4d3c2b1a0f9e8d7c6b5a4f3e"
        assert check_live_branch.head_is_detached(_repo(tmp_path, sha)) is True

    def test_something_shorter_than_a_sha_is_not_detached(self, tmp_path: Path) -> None:
        assert check_live_branch.head_is_detached(_repo(tmp_path, "not-a-sha")) is False

    def test_no_git_directory_is_not_detached(self, tmp_path: Path) -> None:
        assert check_live_branch.head_is_detached(tmp_path) is False


class TestDiverges:
    def _repo_with_refs(self, tmp_path: Path, *, local: str | None, remote: str | None) -> Path:
        repo = _repo(tmp_path, "ref: refs/heads/main")
        git_dir = repo / ".git"
        (git_dir / "refs" / "heads").mkdir(parents=True)
        (git_dir / "refs" / "remotes" / "origin").mkdir(parents=True)
        if local is not None:
            (git_dir / "refs" / "heads" / "main").write_text(local + "\n", encoding="utf-8")
        if remote is not None:
            (git_dir / "refs" / "remotes" / "origin" / "main").write_text(remote + "\n", encoding="utf-8")
        return repo

    def test_matching_shas_do_not_diverge(self, tmp_path: Path) -> None:
        sha = "a" * 40
        repo = self._repo_with_refs(tmp_path, local=sha, remote=sha)
        assert check_live_branch.main_diverges_from_origin(repo) is False

    def test_shas_git_cannot_resolve_cannot_judge(self, tmp_path: Path) -> None:
        """Not a real repository: the ancestry question fails, and a failure is not a refusal."""
        repo = self._repo_with_refs(tmp_path, local="a" * 40, remote="b" * 40)
        assert check_live_branch.main_diverges_from_origin(repo) is None
        assert check_live_branch.main(repo) == 0

    def test_no_origin_remote_cannot_judge(self, tmp_path: Path) -> None:
        repo = self._repo_with_refs(tmp_path, local="a" * 40, remote=None)
        assert check_live_branch.main_diverges_from_origin(repo) is None

    def test_packed_refs_are_read_too(self, tmp_path: Path) -> None:
        repo = self._repo_with_refs(tmp_path, local=None, remote=None)
        (repo / ".git" / "packed-refs").write_text(
            "# pack-refs with: peeled fully-peeled sorted\n"
            f"{'a' * 40} refs/heads/main\n"
            f"{'a' * 40} refs/remotes/origin/main\n",
            encoding="utf-8",
        )
        assert check_live_branch.main_diverges_from_origin(repo) is False


class TestAncestry:
    """A real repository: `main` behind `origin/main` starts, `main` with its own commit does not."""

    @staticmethod
    def _git(repo: Path, *args: str) -> str:
        env = {
            **os.environ, "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_SYSTEM": "/dev/null",
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
            "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
        }
        return subprocess.run(
            ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=env,
        ).stdout.strip()

    def _commit(self, repo: Path, name: str) -> str:
        (repo / name).write_text(name, encoding="utf-8")
        self._git(repo, "add", name)
        self._git(repo, "commit", "-q", "-m", name)
        return self._git(repo, "rev-parse", "HEAD")

    def _repo(self, tmp_path: Path) -> Path:
        repo = tmp_path / "live"
        repo.mkdir()
        self._git(repo, "init", "-q", "-b", "main")
        return repo

    def test_main_behind_origin_starts(self, tmp_path: Path) -> None:
        """A fetch in the live tree moves origin/main ahead; the older main is still reviewed."""
        repo = self._repo(tmp_path)
        old = self._commit(repo, "a")
        new = self._commit(repo, "b")
        self._git(repo, "update-ref", "refs/remotes/origin/main", new)
        self._git(repo, "reset", "-q", "--hard", old)
        assert check_live_branch.main_diverges_from_origin(repo) is False
        assert check_live_branch.main(repo) == 0

    def test_main_with_its_own_commit_does_not_start(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        repo = self._repo(tmp_path)
        self._git(repo, "update-ref", "refs/remotes/origin/main", self._commit(repo, "a"))
        self._commit(repo, "local-only")
        assert check_live_branch.main_diverges_from_origin(repo) is True
        assert check_live_branch.main(repo) == 1
        assert "holds commits origin/main does not" in capsys.readouterr().err


class TestDirty:
    def test_a_clean_tree_starts(self, tmp_path: Path) -> None:
        repo = _repo(tmp_path, "ref: refs/heads/main")
        tracked = repo / "app.py"
        tracked.write_text("print('hi')\n", encoding="utf-8")
        st = tracked.stat()
        _write_index(repo / ".git", [("app.py", st.st_size, int(st.st_mtime))])
        assert check_live_branch.is_dirty(repo) is False
        assert check_live_branch.main(repo) == 0

    def test_a_changed_size_is_dirty(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        repo = _repo(tmp_path, "ref: refs/heads/main")
        tracked = repo / "app.py"
        tracked.write_text("print('hi')\n", encoding="utf-8")
        _write_index(repo / ".git", [("app.py", 999999, 0)])
        assert check_live_branch.is_dirty(repo) is True
        assert check_live_branch.main(repo) == 1
        assert "uncommitted changes" in capsys.readouterr().err

    def test_a_touched_file_with_the_same_bytes_is_clean(self, tmp_path: Path) -> None:
        """A build that rewrites a tracked file with identical content moves its mtime only. Git
        re-hashes before calling that a change, and so must this, or every post-build restart
        would refuse."""
        repo = _repo(tmp_path, "ref: refs/heads/main")
        tracked = repo / "next-env.d.ts"
        tracked.write_text("/// <reference />\n", encoding="utf-8")
        st = tracked.stat()
        _write_index(repo / ".git", [("next-env.d.ts", st.st_size, int(st.st_mtime) - 100)])
        assert check_live_branch.is_dirty(repo) is False

    def test_same_size_other_bytes_is_dirty(self, tmp_path: Path) -> None:
        repo = _repo(tmp_path, "ref: refs/heads/main")
        tracked = repo / "app.py"
        tracked.write_text("A\n", encoding="utf-8")
        st = tracked.stat()
        _write_index(repo / ".git", [("app.py", st.st_size, int(st.st_mtime) - 100)])
        tracked.write_text("B\n", encoding="utf-8")
        assert check_live_branch.is_dirty(repo) is True

    def test_a_deleted_tracked_file_is_dirty(self, tmp_path: Path) -> None:
        repo = _repo(tmp_path, "ref: refs/heads/main")
        _write_index(repo / ".git", [("gone.py", 10, 0)])
        assert check_live_branch.is_dirty(repo) is True

    def test_multiple_entries_are_each_checked(self, tmp_path: Path) -> None:
        repo = _repo(tmp_path, "ref: refs/heads/main")
        first = repo / "a.py"
        first.write_text("a", encoding="utf-8")
        second = repo / "second_file_with_a_longer_name.py"
        second.write_text("bb", encoding="utf-8")
        st1, st2 = first.stat(), second.stat()
        _write_index(repo / ".git", [
            ("a.py", st1.st_size, int(st1.st_mtime)),
            ("second_file_with_a_longer_name.py", st2.st_size, int(st2.st_mtime)),
        ])
        assert check_live_branch.is_dirty(repo) is False

    def test_no_index_cannot_judge(self, tmp_path: Path) -> None:
        repo = _repo(tmp_path, "ref: refs/heads/main")
        assert check_live_branch.is_dirty(repo) is None
        assert check_live_branch.main(repo) == 0

    def test_an_unrecognised_index_version_cannot_judge(self, tmp_path: Path) -> None:
        repo = _repo(tmp_path, "ref: refs/heads/main")
        (repo / ".git" / "index").write_bytes(struct.pack(">4sII", b"DIRC", 4, 0))
        assert check_live_branch.is_dirty(repo) is None

    def test_a_truncated_index_cannot_judge(self, tmp_path: Path) -> None:
        repo = _repo(tmp_path, "ref: refs/heads/main")
        (repo / ".git" / "index").write_bytes(struct.pack(">4sII", b"DIRC", 2, 5) + b"\x00" * 4)
        assert check_live_branch.is_dirty(repo) is None

    def test_a_clean_symlink_starts(self, tmp_path: Path) -> None:
        """Regression: measured dirty on THIS repo's own checkout before the fix — a symlink's
        index entry records the LINK's own size (its target text's length), not the size of
        whatever it points at. `stat()` follows the link and compares against the wrong number;
        `landing/public/install.sh` (a 16-byte symlink to a 40 KB script) turned every clean
        checkout dirty and would have kept the live service from ever starting."""
        repo = _repo(tmp_path, "ref: refs/heads/main")
        target = repo / "install.sh"
        target.write_text("#!/bin/sh\necho hi\n", encoding="utf-8")
        link = repo / "landing_install.sh"
        link.symlink_to(target)
        lst = link.lstat()
        _write_index(repo / ".git", [("landing_install.sh", lst.st_size, int(lst.st_mtime))])
        assert check_live_branch.is_dirty(repo) is False

    def test_a_retargeted_symlink_is_dirty(self, tmp_path: Path) -> None:
        repo = _repo(tmp_path, "ref: refs/heads/main")
        target = repo / "install.sh"
        target.write_text("#!/bin/sh\necho hi\n", encoding="utf-8")
        link = repo / "landing_install.sh"
        link.symlink_to(target)
        _write_index(repo / ".git", [("landing_install.sh", 999, 0)])
        assert check_live_branch.is_dirty(repo) is True


class TestSaysWhatItCouldNotCheck:
    """#1984: a check that cannot run still starts the service, and now says so on stderr, which the
    unit's journal and the updater's log keep. It used to start in silence, so a brake with no git,
    no origin remote or an unreadable index looked exactly like a brake that had looked and passed."""

    def test_no_git_directory_says_the_branch_was_not_checked(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert check_live_branch.main(tmp_path) == 0
        err = capsys.readouterr().err
        assert "cannot read which branch" in err
        assert "Starting without the branch check" in err

    def test_an_unreadable_head_says_so(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert check_live_branch.main(_repo(tmp_path, "")) == 0
        assert "cannot read which branch" in capsys.readouterr().err

    def test_main_without_an_index_or_an_origin_names_both_checks(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert check_live_branch.main(_repo(tmp_path, "ref: refs/heads/main")) == 0
        err = capsys.readouterr().err
        assert "cannot read the index" in err
        assert "cannot tell whether main holds commits origin/main does not" in err

    def test_a_clean_main_at_origin_says_nothing(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """The control: every check ran and passed, and a start that is fine is silent."""
        repo = _repo(tmp_path, "ref: refs/heads/main")
        git_dir = repo / ".git"
        tracked = repo / "app.py"
        tracked.write_text("print('hi')\n", encoding="utf-8")
        st = tracked.stat()
        _write_index(git_dir, [("app.py", st.st_size, int(st.st_mtime))])
        for ref in ("refs/heads/main", "refs/remotes/origin/main"):
            (git_dir / ref).parent.mkdir(parents=True, exist_ok=True)
            (git_dir / ref).write_text("a" * 40 + "\n", encoding="utf-8")

        assert check_live_branch.main(repo) == 0
        assert capsys.readouterr().err == ""
