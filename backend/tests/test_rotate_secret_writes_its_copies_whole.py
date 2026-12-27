"""#2170 item 10 — the rotation writes its copy of `.env` whole or not at all, and 0600 from the start.

`rotate_secret._write_0600` wrote the backup of `.env` (SECRET_KEY and every other secret) and the
stash of the new key with `write_text`, then `chmod 0600`. A write that failed half-way (a full
disk) left a cut-off `.env.bak.<stamp>` in the ring, where it reads as the newest copy; and until
the chmod the file holding the key existed with the umask's mode, 0644 under the usual 022. The
same function now writes `.env` itself at the end of a rotation.
"""

from __future__ import annotations

import os
import stat
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from scripts import rotate_secret

BACKEND = Path(__file__).resolve().parents[1]
SECRET_TEXT = "SECRET_KEY=" + "k" * 64 + "\n" + "OTHER=value\n" * 200


def _watch(folder: Path, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str, int]]:
    """Before each chmod, fsync, replace and rename the writer makes: (call, file, mode) for every file
    in `folder`."""
    seen: list[tuple[str, str, int]] = []

    def watching(name: str, real: Callable[..., object]) -> Callable[..., object]:
        def call(*args: object, **kwargs: object) -> object:
            seen.extend((name, p.name, stat.S_IMODE(p.stat().st_mode)) for p in folder.iterdir())
            return real(*args, **kwargs)
        return call

    for name in ("chmod", "fsync", "replace", "rename"):
        monkeypatch.setattr(os, name, watching(name, getattr(os, name)))
    return seen


def test_a_write_that_fails_half_way_leaves_no_copy(tmp_path: Path) -> None:
    """A real short write: the process may write 16 bytes per file (RLIMIT_FSIZE), so the kernel
    refuses the rest with EFBIG, as a full disk refuses it with ENOSPC."""
    ring = tmp_path / ".env-backups"
    ring.mkdir()
    target = ring / ".env.bak.20261009T000000Z"
    code = (
        "import resource, signal, sys\n"
        "from pathlib import Path\n"
        "from scripts.rotate_secret import _write_0600\n"
        "signal.signal(signal.SIGXFSZ, signal.SIG_IGN)\n"
        "resource.setrlimit(resource.RLIMIT_FSIZE, (16, 16))\n"
        "try:\n"
        "    _write_0600(Path(sys.argv[1]), sys.argv[2])\n"
        "except OSError as exc:\n"
        "    print('refused', exc.errno)\n"
        "    raise SystemExit(3)\n"
    )
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    proc = subprocess.run([sys.executable, "-c", code, str(target), SECRET_TEXT], cwd=BACKEND, env=env,
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 3, proc.stdout + proc.stderr
    assert sorted(p.name for p in ring.iterdir()) == [], "a cut-off copy stayed in the ring"


def test_the_copy_is_never_seen_with_a_mode_other_than_0600(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Under the usual umask 022: at every file-system call the writer makes after creating the file,
    every file in the folder is already 0600."""
    ring = tmp_path / ".env-backups"
    ring.mkdir()
    seen = _watch(ring, monkeypatch)
    previous = os.umask(0o022)
    try:
        rotate_secret._write_0600(ring / ".env.bak.20261009T000000Z", SECRET_TEXT)
    finally:
        os.umask(previous)

    assert seen, "the writer made no call this test can watch"
    assert all(mode == 0o600 for _, _, mode in seen), seen
    assert [p.name for p in ring.iterdir()] == [".env.bak.20261009T000000Z"]
    assert stat.S_IMODE((ring / ".env.bak.20261009T000000Z").stat().st_mode) == 0o600
    assert (ring / ".env.bak.20261009T000000Z").read_text(encoding="utf-8") == SECRET_TEXT


def test_the_rotated_env_file_is_written_the_same_way(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The last step of a rotation rewrites `.env` through the same writer: no `.env.rotate-tmp`
    with the umask's mode beside it on the way."""
    env_file = tmp_path / ".env"
    env_file.write_text("SECRET_KEY=old\nOTHER=kept\n", encoding="utf-8")
    env_file.chmod(0o600)
    seen = _watch(tmp_path, monkeypatch)
    previous = os.umask(0o022)
    try:
        rotate_secret._write_env_secret_key(env_file, "n" * 64)
    finally:
        os.umask(previous)

    assert seen and all(mode == 0o600 for _, _, mode in seen), seen
    assert env_file.read_text(encoding="utf-8") == f"SECRET_KEY={'n' * 64}\nOTHER=kept\n"
    assert [p.name for p in tmp_path.iterdir()] == [".env"]
