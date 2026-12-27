"""#1366, #1756 — the installer puts uv on the version CI pins, from an archive it checks first.

`install.sh` piped Astral's unversioned installer into sh when uv was missing and kept any uv it
found, so a self-hoster ran a uv no workflow had tested (#1366). It then piped the installer of the
pinned version into sh, which still ran whatever that URL served on the day (#1756): now it
downloads the release archive of that version and unpacks it only when its sha256 is the one
pinned for the machine. These tests run the REAL uv block of install.sh, extracted by its own
fences, with a `curl` stub that writes down the URL it was asked for and hands over an archive the
test built, and a `uname` stub that names the machine. The pinned hashes are swapped for the test
archive's, since no real archive is downloaded. That the version is the one the workflows pin is
`scripts/check_workflow_hardening.py`'s to hold.
"""

from __future__ import annotations

import hashlib
import io
import re
import shutil
import subprocess
import tarfile
from pathlib import Path

from tests.test_install_remote_url import INSTALL_SH, _block

BASH = shutil.which("bash") or "/bin/bash"

# GitHub, reduced to what the block relies on: the archive the test built, at the path `-o` names.
CURL = r"""
url="${!#}"
printf '%s\n' "$url" >> "$CURL_LOG"
while [ $# -gt 0 ]; do
  if [ "$1" = "-o" ]; then out="$2"; shift; fi
  shift
done
cp "$STUB_ARCHIVE" "$out"
"""

TRIPLES = {"x86_64": "x86_64-unknown-linux-gnu", "aarch64": "aarch64-unknown-linux-gnu"}


def _pinned() -> str:
    found = re.search(r"^UV_VERSION=(\S+)$", INSTALL_SH.read_text(encoding="utf-8"), re.M)
    assert found, "install.sh states no uv version"
    return found.group(1)


def _archive_url(machine: str = "x86_64") -> str:
    triple = TRIPLES[machine]
    return f"https://github.com/astral-sh/uv/releases/download/{_pinned()}/uv-{triple}.tar.gz"


def _uv(directory: Path, version: str) -> None:
    """A uv in `directory` that answers `--version` the way the real one does."""
    directory.mkdir(parents=True, exist_ok=True)
    uv = directory / "uv"
    uv.write_text(f'#!{BASH}\necho "uv {version} (0123abc 2026-09-01)"\n', encoding="utf-8")
    uv.chmod(0o755)


def _archive(path: Path, triple: str, version: str) -> str:
    """Astral's release archive in miniature: `uv-<triple>/uv` and `uvx`. Returns its sha256."""
    with tarfile.open(path, "w:gz") as tar:
        for name in ("uv", "uvx"):
            body = f'#!{BASH}\necho "{name} {version} (0123abc 2026-09-01)"\n'.encode()
            info = tarfile.TarInfo(f"uv-{triple}/{name}")
            info.size = len(body)
            info.mode = 0o755
            tar.addfile(info, io.BytesIO(body))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _run(
    tmp_path: Path,
    path: list[Path],
    *,
    machine: str = "x86_64",
    archive_version: str | None = None,
    pin_the_archive: bool = True,
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Run install.sh's uv block with `path` and the stubs as the caller's PATH; returns it and the URLs curl got."""
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for tool in ("awk", "sh", "chmod", "cp", "mkdir", "mktemp", "rm", "install", "tar", "gzip", "sha256sum"):
        found = shutil.which(tool)
        assert found, f"{tool} is not installed"
        (stubs / tool).symlink_to(found)
    curl = stubs / "curl"
    curl.write_text(f"#!{BASH}{CURL}", encoding="utf-8")
    curl.chmod(0o755)
    uname = stubs / "uname"
    uname.write_text(f"#!{BASH}\necho {machine}\n", encoding="utf-8")
    uname.chmod(0o755)
    home = tmp_path / "home"
    (home / ".local" / "bin").mkdir(parents=True, exist_ok=True)
    log = tmp_path / "curl.log"
    log.write_text("", encoding="utf-8")
    archive = tmp_path / "uv.tar.gz"
    sha = _archive(archive, TRIPLES.get(machine, "unknown"), archive_version or _pinned())
    # The block widens the PATH with `$HOME/.local/bin`, a tmp directory here, and with root's by
    # name, which the harness points at a tmp directory too: a suite run as root on a box whose root
    # keeps a uv or a curl there would otherwise read the host's instead of the stubs. So the PATH
    # holds the test's directories and the stubs, and no curl reaches the network.
    uv_block = _block("UV_VERSION=", "fi") + _block('ensure_cmd uv "Install uv', "fi")
    # The pin of the machine the test names is the test archive's hash, or the hash of nothing when
    # the test wants the archive refused. The other architecture keeps the real pin.
    key = {"x86_64": "UV_SHA256_X86_64", "aarch64": "UV_SHA256_AARCH64"}.get(machine)
    if key:
        pin = sha if pin_the_archive else hashlib.sha256(b"").hexdigest()
        uv_block = re.sub(rf"^{key}=\S+$", f"{key}={pin}", uv_block, flags=re.M)
    # From a file, not `bash -c`: the host net in conftest.py reads a `-c` script word by word and
    # would take a URL segment for one of this repo's deploy scripts.
    harness = tmp_path / "uv-block.sh"
    harness.write_text(
        "set -euo pipefail\n"
        + _block("log_step() {", "}")
        + _block("ensure_cmd() {", "}")
        + uv_block.replace("/root/.local/bin", str(tmp_path / "root" / ".local" / "bin")),
        encoding="utf-8",
    )
    full_env = {
        "PATH": ":".join(str(p) for p in [*path, stubs]),
        "HOME": str(home),
        "CURL_LOG": str(log),
        "STUB_ARCHIVE": str(archive),
        "TMPDIR": str(tmp_path),
    }
    proc = subprocess.run([BASH, str(harness)], cwd=tmp_path, env=full_env, capture_output=True, text=True)
    return proc, log.read_text(encoding="utf-8").splitlines()


def test_a_missing_uv_is_installed_at_the_version_ci_pins(tmp_path: Path) -> None:
    proc, urls = _run(tmp_path, [])

    assert proc.returncode == 0, proc.stderr
    assert urls == [_archive_url()], "Astral's release archive of that version, not its latest"
    installed = tmp_path / "home" / ".local" / "bin"
    assert (installed / "uv").is_file() and (installed / "uvx").is_file()


def test_a_uv_on_another_version_is_replaced_by_the_pinned_one(tmp_path: Path) -> None:
    # The services' copy in /usr/local/bin, left by an install before #1366.
    _uv(tmp_path / "usr-local-bin", "0.9.0")

    proc, urls = _run(tmp_path, [tmp_path / "usr-local-bin"])

    assert proc.returncode == 0, proc.stderr
    assert urls == [_archive_url()]


def test_the_uv_read_is_the_one_the_services_get(tmp_path: Path) -> None:
    # sudo leaves ~/.local/bin off the caller's PATH. A check there passes the pinned copy in
    # /usr/local/bin, while the other uv in ~/.local/bin, first once the PATH widens, is the one
    # the install runs and copies over it.
    _uv(tmp_path / "usr-local-bin", _pinned())
    _uv(tmp_path / "home" / ".local" / "bin", "0.9.0")

    proc, urls = _run(tmp_path, [tmp_path / "usr-local-bin"])

    assert proc.returncode == 0, proc.stderr
    assert urls == [_archive_url()]


def test_the_pinned_uv_is_left_alone(tmp_path: Path) -> None:
    _uv(tmp_path / "home" / ".local" / "bin", _pinned())

    proc, urls = _run(tmp_path, [tmp_path / "home" / ".local" / "bin"])

    assert proc.returncode == 0, proc.stderr
    assert urls == [], "nothing downloaded"


def test_an_arm_box_gets_the_arm_archive_against_the_arm_pin(tmp_path: Path) -> None:
    # Only the aarch64 pin is the test archive's hash here: an install that read the x86_64 line
    # would refuse it.
    proc, urls = _run(tmp_path, [], machine="aarch64")

    assert proc.returncode == 0, proc.stderr
    assert urls == [_archive_url("aarch64")]


def test_an_archive_without_the_pinned_hash_is_refused(tmp_path: Path) -> None:
    # #1756: what the URL serves is checked before anything of it is unpacked, let alone run.
    proc, urls = _run(tmp_path, [], pin_the_archive=False)

    assert urls == [_archive_url()]
    assert proc.returncode == 1
    assert f"The uv {_pinned()} archive does not have the sha256 install.sh pins" in proc.stderr
    assert not (tmp_path / "home" / ".local" / "bin" / "uv").exists(), "nothing unpacked"


def test_a_machine_without_a_pin_stops_before_any_download(tmp_path: Path) -> None:
    proc, urls = _run(tmp_path, [], machine="armv7l")

    assert proc.returncode == 1
    assert urls == []
    assert "pins uv for x86_64 and aarch64 only" in proc.stderr


def test_an_archive_holding_another_uv_stops(tmp_path: Path) -> None:
    # The re-check after the install: a hash pinned to an archive of another version is caught by
    # the version the unpacked uv answers with.
    _uv(tmp_path / "home" / ".local" / "bin", "0.9.0")

    proc, urls = _run(tmp_path, [tmp_path / "home" / ".local" / "bin"], archive_version="0.9.1")

    assert len(urls) == 1
    assert proc.returncode == 1
    assert f"uv {_pinned()} is required" in proc.stderr


def test_the_service_users_sync_gets_the_same_bound() -> None:
    # uv 0.13 downloads Python 3.15 when no installed interpreter fits (Ubuntu 22.04 ships 3.10), and
    # cffi, numpy and scipy have no wheels for it. Step 4 runs `uv sync` as the service user through
    # sudo, which drops the caller's environment: the bound rides in the env list by name. Its floor
    # is the backend's own. test_install_runs_no_python_as_root shows every uv call of step 4 gets it.
    text = INSTALL_SH.read_text(encoding="utf-8")
    env_list = _block("BACKEND_AS=(setsid -w runuser -u balance", '  [[ -z "$SUDO" ]] || BACKEND_AS=("$SUDO" "${BACKEND_AS[@]}")')
    assert 'UV_PYTHON="$UV_PYTHON"' in env_list
    pyproject = (Path(__file__).resolve().parents[1] / "pyproject.toml").read_text(encoding="utf-8")
    floor = re.search(r'^requires-python = ">=([\d.]+)"$', pyproject, re.M)
    assert floor and f"export UV_PYTHON='>={floor.group(1)},<3.15'" in text.splitlines()
