"""#1756, #1930 — the installer configures NodeSource's apt source itself and trusts only the pinned key.

`install.sh` piped NodeSource's setup script into bash, which ran whatever that URL served on the
day. It now writes the apt source, keyring and `nodejs` preference that script wrote, and trusts
the downloaded signing key only when its primary fingerprint is the one it pins; apt then checks
every Node.js package against that key. These tests run the REAL Node block of install.sh, cut out
by its own fences, with `curl`, `dpkg`, `apt-get` and `node` as stubs and the system paths it
writes moved under the test's directory.

`gpg` is the real one (#1930), over throwaway keys made for this module in a keyring home of its
own, and the block's pinned fingerprint is swapped for the throwaway one it should trust. The block
used to write the downloaded file to the keyring whole once its first key matched, so a second key
in the file was trusted too; the keyring a test reads back must hold the pinned key and no other.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.test_install_remote_url import INSTALL_SH, _block

BASH = shutil.which("bash") or "/bin/bash"
GPG = shutil.which("gpg") or "gpg"
KEY_URL = "https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key"

pytestmark = pytest.mark.skipif(shutil.which("gpg") is None, reason="gpg is not installed")


def _pinned(name: str) -> str:
    found = re.search(rf"^{name}=(\S+)$", INSTALL_SH.read_text(encoding="utf-8"), re.M)
    assert found, f"install.sh states no {name}"
    return found.group(1)


def _gpg(home: Path, *args: str, stdin: bytes | None = None) -> bytes:
    return subprocess.run(
        [GPG, "--homedir", str(home), "--batch", *args], input=stdin, capture_output=True, check=True, timeout=60
    ).stdout


def _fingerprints(home: Path, record: str, key_file: Path | None = None) -> list[str]:
    """The fingerprints of the `pub` (or `sub`) records in order: of a key file, or of the home."""
    what = ["--show-keys", str(key_file)] if key_file else ["--list-keys"]
    found, take = [], False
    for line in _gpg(home, "--no-autostart", "--with-colons", *what).decode().splitlines():
        fields = line.split(":")
        if fields[0] in ("pub", "sub"):
            take = fields[0] == record
        elif fields[0] == "fpr" and take:
            found.append(fields[9])
            take = False
    return found


class Keys:
    """Three throwaway keys: the one a test pins, another, and one whose SUBKEY a test pins."""

    def __init__(self, home: Path) -> None:
        self.home = home
        made = []
        for name in ("pinned", "other", "holder"):
            _gpg(home, "--pinentry-mode", "loopback", "--passphrase", "",
                 "--quick-gen-key", f"{name} <{name}@example.invalid>", "ed25519", "sign", "never")
            made.append(_fingerprints(home, "pub")[-1])
        self.pinned, self.other, self.holder = made
        _gpg(home, "--pinentry-mode", "loopback", "--passphrase", "",
             "--quick-add-key", self.holder, "cv25519", "encr", "never")
        self.holder_subkey = _fingerprints(home, "sub")[-1]

    def file(self, *fingerprints: str) -> str:
        """One armoured block holding these keys in this order, as NodeSource's file holds its own."""
        order = self.home.parent / "-".join(fpr[-8:] for fpr in fingerprints)
        if not order.exists():
            order.mkdir(mode=0o700)
            for fpr in fingerprints:
                _gpg(order, "--no-autostart", "--import", stdin=_gpg(self.home, "--export", fpr))
        return _gpg(order, "--no-autostart", "--armor", "--export").decode()


@pytest.fixture(scope="module")
def keys() -> Iterator[Keys]:
    # gpg puts its agent socket in the home when the user has no /run/user/<uid> (a runner's service
    # user), and an import fails once that path nears sun_path's 108 bytes: the homes stay under /tmp,
    # not under a long $TMPDIR such as a self-hosted runner's _work/_temp.
    base = Path(tempfile.mkdtemp(prefix="gnupg-", dir="/tmp"))
    home = base / "home"
    home.mkdir(mode=0o700)
    try:
        yield Keys(home)
    finally:
        # Making a key starts gpg-agent in this home; nothing the module started may outlive it.
        subprocess.run(["gpgconf", "--homedir", str(home), "--kill", "all"], capture_output=True, check=False)
        shutil.rmtree(base, ignore_errors=True)


def _stub(path: Path, body: str) -> None:
    path.write_text(f"#!{BASH}\n{body}", encoding="utf-8")
    path.chmod(0o755)


def _lines(log: Path) -> list[str]:
    return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


def _run(
    tmp_path: Path, key_file: str, *, pin: str, arch: str = "amd64", node: str | None = None
) -> tuple[subprocess.CompletedProcess[str], Path, list[str], list[str]]:
    """Run the Node block trusting `pin`; returns it, the moved root, the URLs curl got and the apt-get calls."""
    root = tmp_path / "root"
    (root / "etc" / "apt" / "sources.list.d").mkdir(parents=True, exist_ok=True)
    (root / "etc" / "apt" / "preferences.d").mkdir(parents=True, exist_ok=True)
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for tool in ("awk", "cat", "chmod", "cp", "env", "gpg", "mkdir", "mktemp", "rm", "sed", "tee"):
        found = shutil.which(tool)
        assert found, f"{tool} is not installed"
        (stubs / tool).symlink_to(found)
    curls, apts = tmp_path / "curl.log", tmp_path / "apt.log"
    (tmp_path / "key.asc").write_text(key_file, encoding="utf-8")
    _stub(stubs / "curl", f'echo "${{!#}}" >> "{curls}"\n'
          'while [ $# -gt 0 ]; do if [ "$1" = "-o" ]; then out="$2"; shift; fi; shift; done\n'
          f'cp "{tmp_path / "key.asc"}" "$out"\n')
    _stub(stubs / "dpkg", f"echo {arch}\n")
    _stub(stubs / "apt-get", f'echo "$*" >> "{apts}"\n')
    if node:
        _stub(stubs / "node", f"echo {node}\n")
    floor = f"NODE_FLOOR_MAJOR={_pinned('NODE_FLOOR_MAJOR')}\nNODE_FLOOR_MINOR={_pinned('NODE_FLOOR_MINOR')}\n"
    # The block's own first line is the pin; the throwaway one takes its place.
    pinned_line = f"NODESOURCE_FINGERPRINT={_pinned('NODESOURCE_FINGERPRINT')}\n"
    block = _block("NODESOURCE_FINGERPRINT=", "fi")
    assert block.startswith(pinned_line), block.splitlines()[0]
    block = f"NODESOURCE_FINGERPRINT={pin}\n" + block[len(pinned_line) :]
    for system in ("/usr/share/keyrings", "/etc/apt/"):
        block = block.replace(system, f"{root}{system}")
    harness = tmp_path / "node-block.sh"
    harness.write_text(
        'set -euo pipefail\nSUDO=""\n'
        + floor
        + _block("node_major() {", "}")
        + _block("node_minor() {", "}")
        + _block("node_below_floor() {", "}")
        + _block("log_step() {", "}")
        + _block("apt_get() {", "}")
        + block,
        encoding="utf-8",
    )
    env = {"PATH": str(stubs), "HOME": str(tmp_path), "TMPDIR": str(tmp_path)}
    proc = subprocess.run([BASH, str(harness)], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
    return proc, root, _lines(curls), _lines(apts)


def _keyring(tmp_path: Path, root: Path) -> list[str]:
    """The primary keys in the keyring apt was given, read in a keyring home of the test's own."""
    home = tmp_path / "reader"
    home.mkdir(mode=0o700)
    return _fingerprints(home, "pub", root / "usr/share/keyrings/nodesource.gpg")


def test_the_apt_source_is_written_once_the_key_checks_out(tmp_path: Path, keys: Keys) -> None:
    proc, root, urls, apts = _run(tmp_path, keys.file(keys.pinned), pin=keys.pinned)

    assert proc.returncode == 0, proc.stderr
    assert urls == [KEY_URL], "the key is the one download, and nothing downloaded is run"
    source = (root / "etc/apt/sources.list.d/nodesource.sources").read_text(encoding="utf-8")
    assert f"URIs: https://deb.nodesource.com/node_{_pinned('NODE_FLOOR_MAJOR')}.x\n" in source
    assert "Architectures: amd64\n" in source
    assert f"Signed-By: {root}/usr/share/keyrings/nodesource.gpg\n" in source
    assert _keyring(tmp_path, root) == [keys.pinned]
    assert "Pin: origin deb.nodesource.com" in (root / "etc/apt/preferences.d/nodejs").read_text(encoding="utf-8")
    quiet = "-o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold"
    assert apts == [f"{quiet} update", f"{quiet} install -y --no-install-recommends nodejs"]


@pytest.mark.parametrize("pinned_first", [True, False], ids=["pinned-first", "pinned-second"])
def test_a_second_key_in_the_file_never_reaches_the_keyring(tmp_path: Path, keys: Keys, pinned_first: bool) -> None:
    order = (keys.pinned, keys.other) if pinned_first else (keys.other, keys.pinned)

    proc, root, _urls, apts = _run(tmp_path, keys.file(*order), pin=keys.pinned)

    assert proc.returncode == 0, proc.stderr
    assert _keyring(tmp_path, root) == [keys.pinned], "apt trusts the pinned key and no other"
    assert len(apts) == 2


def test_a_key_with_another_fingerprint_is_refused(tmp_path: Path, keys: Keys) -> None:
    proc, root, urls, apts = _run(tmp_path, keys.file(keys.other), pin=keys.pinned)

    assert proc.returncode == 1
    assert "is not the one install.sh pins" in proc.stderr
    assert urls == [KEY_URL]
    assert not (root / "usr/share/keyrings/nodesource.gpg").exists()
    assert not (root / "etc/apt/sources.list.d/nodesource.sources").exists()
    assert apts == [], "apt is never pointed at a source it cannot check"


def test_the_pin_must_be_the_primary_key_not_a_subkey(tmp_path: Path, keys: Keys) -> None:
    # A key that carries the pinned fingerprint only on a subkey is another key: its primary signs.
    proc, root, _urls, apts = _run(tmp_path, keys.file(keys.holder), pin=keys.holder_subkey)

    assert proc.returncode == 1
    assert not (root / "usr/share/keyrings/nodesource.gpg").exists()
    assert apts == []


def test_an_architecture_nodesource_does_not_build_stops_before_any_download(tmp_path: Path, keys: Keys) -> None:
    proc, _root, urls, apts = _run(tmp_path, keys.file(keys.pinned), pin=keys.pinned, arch="armhf")

    assert proc.returncode == 1
    assert "amd64 and arm64 only" in proc.stderr
    assert urls == [] and apts == []


def test_an_old_list_file_gives_way_to_the_sources_file(tmp_path: Path, keys: Keys) -> None:
    # A box set up by an older NodeSource script has the one-line form; two sources for one
    # repository with different keyrings would stop apt.
    old = tmp_path / "root/etc/apt/sources.list.d/nodesource.list"
    old.parent.mkdir(parents=True)
    old.write_text("deb [signed-by=/usr/share/keyrings/nodesource.gpg] https://deb.nodesource.com/node_20.x nodistro main\n")

    proc, root, _urls, _apts = _run(tmp_path, keys.file(keys.pinned), pin=keys.pinned)

    assert proc.returncode == 0, proc.stderr
    assert not old.exists()
    assert (root / "etc/apt/sources.list.d/nodesource.sources").exists()


def test_a_node_on_the_floor_is_left_alone(tmp_path: Path, keys: Keys) -> None:
    floor = f"v{_pinned('NODE_FLOOR_MAJOR')}.{_pinned('NODE_FLOOR_MINOR')}.0"

    proc, _root, urls, apts = _run(tmp_path, keys.file(keys.pinned), pin=keys.pinned, node=floor)

    assert proc.returncode == 0, proc.stderr
    assert urls == [] and apts == []
