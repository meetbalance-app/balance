"""The updater brings uv to the version the installer pins (#1366), from an archive it checks first (#1756).

The installer puts the pinned uv in /usr/local/bin as root. The updater runs as the service user,
who cannot write there, so a uv on another version is replaced by the pinned one, from Astral's
release archive of exactly that version, into backend/.uv-bin, which the updater puts first on its
PATH. The archive is unpacked only when its sha256 is the one the installer pins for the machine;
until #1756 the updater piped Astral's installer script into sh instead.

Each test runs the REAL lines of the updater: its PATH line for the pinned uv, and the uv block of
its deps step, cut out from its comment to the `fi` that closes it, with `curl`, `uname` and the
system `uv` standing in as stubs. The pins are read from the tree's installer, so the tests pin a
version no real uv has, and the hash of an archive the test built. Without the change the block
fetches no archive and every test that expects one fails.
"""

from __future__ import annotations

import hashlib
import io
import subprocess
import tarfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
APPLY_UPDATE = REPO_ROOT / "scripts" / "apply_update.sh"
PIN = "9.9.9"
ARCHIVE_URL = f"https://github.com/astral-sh/uv/releases/download/{PIN}/uv-x86_64-unknown-linux-gnu.tar.gz"


def _block() -> str:
    """The updater's PATH line for the pinned uv, then its uv block from the comment to its `fi`."""
    lines = APPLY_UPDATE.read_text(encoding="utf-8").splitlines()
    path_line = next(line for line in lines if line.startswith('export PATH="$REPO_ROOT/backend/.uv-bin:'))
    start = next(i for i, line in enumerate(lines) if line.startswith("# UV AT THE VERSION CI PINS (#1366)"))
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == "fi")
    return path_line + "\n" + "\n".join(lines[start : end + 1]) + "\n"


def _stub(path: Path, body: str) -> None:
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(0o755)


def _archive(path: Path, version: str) -> str:
    """Astral's x86_64 release archive in miniature: `uv` and `uvx`. Returns its sha256."""
    with tarfile.open(path, "w:gz") as tar:
        for name in ("uv", "uvx"):
            body = f'#!/bin/sh\necho "{name} {version} (x86_64-unknown-linux-gnu)"\n'.encode()
            info = tarfile.TarInfo(f"uv-x86_64-unknown-linux-gnu/{name}")
            info.size = len(body)
            info.mode = 0o755
            tar.addfile(info, io.BytesIO(body))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run(
    tmp_path: Path, *, system_uv: str, archive_version: str = PIN, pinned_hash: str | None = None
) -> tuple[subprocess.CompletedProcess[str], Path, Path]:
    archive = tmp_path / "uv.tar.gz"
    sha = _archive(archive, archive_version)
    tree = tmp_path / "install"
    (tree / "backend").mkdir(parents=True)
    # The installer's pins as it states them; the aarch64 line is there so a read of the wrong one shows.
    (tree / "install.sh").write_text(
        f"#!/usr/bin/env bash\nUV_VERSION={PIN}\nUV_SHA256_X86_64={sha if pinned_hash is None else pinned_hash}\n"
        f"UV_SHA256_AARCH64={'0' * 64}\n",
        encoding="utf-8",
    )
    system = tmp_path / "usr-local-bin"
    system.mkdir()
    _stub(system / "uv", f'echo "uv {system_uv} (x86_64-unknown-linux-gnu)"\n')
    _stub(system / "uname", "echo x86_64\n")
    log = tmp_path / "curl.log"
    # curl notes what it was asked for and writes the test's archive where `-o` says.
    _stub(
        system / "curl",
        f'echo "$@" >> "{log}"\n'
        'while [ $# -gt 0 ]; do if [ "$1" = "-o" ]; then out="$2"; shift; fi; shift; done\n'
        f'cp "{archive}" "$out"\n',
    )
    # From a file, as test_install_pins_uv.py runs the installer's block: the host net in conftest.py
    # reads a `bash -c` script word by word and refuses one that names a deploy script, and the
    # block names the installer (the pins it reads).
    harness = tmp_path / "harness.sh"
    harness.write_text(f'set -Eeuo pipefail\nREPO_ROOT="{tree}"\n' + _block(), encoding="utf-8")
    proc = subprocess.run(
        ["bash", str(harness)],
        cwd=tree,
        env={"PATH": f"{system}:/usr/bin:/bin", "HOME": str(tmp_path), "TMPDIR": str(tmp_path)},
        capture_output=True,
        text=True,
        timeout=60,
    )
    return proc, log, tree / "backend" / ".uv-bin" / "uv"


def test_a_uv_on_the_pin_is_kept(tmp_path: Path) -> None:
    proc, log, pinned = _run(tmp_path, system_uv=PIN)

    assert proc.returncode == 0, proc.stderr
    assert not log.exists(), "nothing is fetched when the uv found is on the pin"
    assert not pinned.exists()


def test_a_uv_on_another_version_is_replaced_by_the_pin(tmp_path: Path) -> None:
    proc, log, pinned = _run(tmp_path, system_uv="0.1.0")

    # A zero exit means the block's own re-check found the pinned uv first on the PATH.
    assert proc.returncode == 0, proc.stderr
    assert ARCHIVE_URL in log.read_text(encoding="utf-8")
    assert pinned.is_file()
    assert (pinned.parent / "uvx").is_file()


def test_an_archive_without_the_pinned_hash_stops_the_update(tmp_path: Path) -> None:
    # #1756: what the URL serves is checked before anything of it is unpacked, let alone run.
    proc, log, pinned = _run(tmp_path, system_uv="0.1.0", pinned_hash=hashlib.sha256(b"").hexdigest())

    assert proc.returncode != 0
    assert ARCHIVE_URL in log.read_text(encoding="utf-8")
    assert not pinned.exists(), "nothing unpacked"
    assert "does not have the sha256 install.sh pins (UV_SHA256_X86_64)" in proc.stderr


def test_an_installer_without_a_pin_for_the_machine_stops_the_update(tmp_path: Path) -> None:
    proc, _log, pinned = _run(tmp_path, system_uv="0.1.0", pinned_hash="")

    assert proc.returncode != 0
    assert not pinned.exists()
    assert "does not have the sha256 install.sh pins" in proc.stderr


def test_an_archive_holding_another_uv_stops_the_update(tmp_path: Path) -> None:
    proc, log, _pinned = _run(tmp_path, system_uv="0.1.0", archive_version="0.1.1")

    assert proc.returncode != 0
    assert log.exists()
    assert f"uv {PIN} is required" in proc.stderr


def test_the_updater_holds_uv_below_python_3_15() -> None:
    # uv 0.13 downloads Python 3.15 when no installed interpreter fits, and cffi, numpy and scipy have
    # no wheels for it. The updater states the installer's bound, before its first `uv sync`.
    lines = APPLY_UPDATE.read_text(encoding="utf-8").splitlines()
    bound = "export UV_PYTHON='>=3.11,<3.15'"
    installer = (REPO_ROOT / "install.sh").read_text(encoding="utf-8").splitlines()
    assert bound in installer, "the installer and the updater state one bound"
    assert lines.count(bound) == 1
    first_sync = next(i for i, line in enumerate(lines) if "uv sync" in line and not line.lstrip().startswith("#"))
    assert lines.index(bound) < first_sync
