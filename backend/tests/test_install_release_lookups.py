"""#2237 — install.sh's release lookups: which repository they ask, how long they wait, what they name.

These run install.sh's REAL helpers (cut out by their own lines, as test_install_remote_url's harness
cuts them) against sandbox repositories, with a `curl` on the PATH that serves a test's release
directory and writes down how it was called, so nothing here reaches GitHub.
"""

from __future__ import annotations

import os
import re
import shutil
import signal
import socket
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.test_install_remote_url import INSTALL_SH, NO_SERVICE_USER, REPO_ROOT, _block, _git

HELPER = Path(os.environ.get("HELPER_UNDER_TEST") or REPO_ROOT / "scripts" / "install_prebuilt_bundle.sh")

ARCH = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}.get(os.uname().machine)

pytestmark = pytest.mark.skipif(ARCH is None, reason="the release bundles are built for x86_64 and aarch64 only")

# A curl that answers from $RELEASES (the path after `/releases/download/`) and logs each call's arguments.
CURL = r"""#!/bin/bash
echo "$*" >> "$CALLS_LOG"
url="${@: -1}"
file="$RELEASES/${url#*/releases/download/}"
[[ -f "$file" ]] || exit 22
"""


def _fns(*names: str) -> str:
    """Each function, from the line that defines it (not one whose name ends in it) to its brace."""
    lines = INSTALL_SH.read_text(encoding="utf-8").splitlines()
    out = []
    for name in names:
        start = lines.index(f"{name}() {{")
        out.extend(lines[start : lines.index("}", start) + 1])
    return "\n".join(out) + "\n"


def _env(tmp: Path, **extra: str) -> dict[str, str]:
    stubs = tmp / "stubs"
    stubs.mkdir(exist_ok=True)
    (stubs / "curl").write_text(CURL, encoding="utf-8")
    (stubs / "curl").chmod(0o755)
    (tmp / "calls.log").touch()
    env = {k: v for k, v in os.environ.items() if not k.startswith("BALANCE_")}
    env.update({
        "PATH": f"{stubs}:{os.environ['PATH']}",
        "CALLS_LOG": str(tmp / "calls.log"),
        "RELEASES": str(tmp / "releases"),
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_TERMINAL_PROMPT": "0",
    })
    env.update(extra)
    return env


def _publish(tmp: Path, version: str) -> None:
    """The checksum release.yml attaches beside this machine's dashboard, the one thing a lookup reads."""
    out = tmp / "releases" / f"v{version}"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"balance-frontend-{version}-{ARCH}.tar.gz.sha256").write_text("0" * 64 + "\n", encoding="utf-8")


def _bash(script: str, env: dict[str, str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", "-c", "set -euo pipefail\nSUDO=''\n" + NO_SERVICE_USER + script],
                          cwd=cwd, env=env, capture_output=True, text=True)


def _checkout(tmp: Path, versions: list[str]) -> Path:
    """A clone whose origin/main holds a commit per version, each tagged `v<version>`."""
    seed = tmp / "seed"
    _git("init", "-q", "-b", "main", str(seed), cwd=tmp)
    for version in versions:
        _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", version, cwd=seed)
        _git("tag", f"v{version}", cwd=seed)
    checkout = tmp / "opt-balance"
    _git("clone", "-q", str(seed), str(checkout), cwd=tmp)
    return checkout


# ── 1. The repository's page, from every origin form the updater reads ─────────────────────────


@pytest.mark.parametrize("persisted", [
    "https://github.com/a-fork/balance",
    "https://github.com/a-fork/balance.git",
    "git@github.com:a-fork/balance.git",
    "ssh://git@github.com/a-fork/balance.git",
])
def test_repo_web_url_reads_the_https_and_both_ssh_forms_of_a_github_origin(tmp_path: Path, persisted: str) -> None:
    proc = _bash(f'REPO_URL_PERSISTED="{persisted}"\n' + _fns("repo_web_url") + "repo_web_url\n",
                 _env(tmp_path), tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "https://github.com/a-fork/balance"


@pytest.mark.parametrize("persisted", ["https://git.example.org/mirror/balance.git", "/srv/upstream.git",
                                       "git@git.example.org:mirror/balance.git"])
def test_repo_web_url_names_nothing_for_another_host(tmp_path: Path, persisted: str) -> None:
    proc = _bash(f'REPO_URL_PERSISTED="{persisted}"\n' + _fns("repo_web_url") + "repo_web_url\n",
                 _env(tmp_path), tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == ""


def test_an_ssh_origin_installs_the_newest_published_release_as_an_https_one_does(tmp_path: Path) -> None:
    """With an ssh origin release_published had no repository to ask, so every tag read as
    unpublished and the newest was taken, even one whose release attaches no dashboard yet."""
    checkout = _checkout(tmp_path, ["0.1.0", "0.2.0"])
    _publish(tmp_path, "0.1.0")  # v0.2.0's release is still being published
    script = (
        'REPO_URL_PERSISTED="git@github.com:a-fork/balance.git"\n'
        + _fns("env_value", "follows_main", "repo_git", "newest_release_tag", "repo_web_url", "release_published")
        + f'INSTALL_DIR="{checkout}"\nnewest_release_tag "$INSTALL_DIR"\n'
    )
    proc = _bash(script, _env(tmp_path), tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "v0.1.0"
    asked = (tmp_path / "calls.log").read_text(encoding="utf-8")
    assert "https://github.com/a-fork/balance/releases/download/v0.2.0/" in asked, asked


# ── 2. A lookup that cannot hang ─────────────────────────────────────────────────────────────────

# The real curl, with each limit it is handed cut to one second, so a test waits seconds where a
# box waits a minute; a curl handed no limit at all keeps waiting, as on a box.
FAST_CURL = r"""#!/bin/bash
echo "$*" >> "$CALLS_LOG"
args=()
while (($#)); do
  case "$1" in
    --connect-timeout | --max-time | --retry-max-time | --speed-time) args+=("$1" 1); shift 2 ;;
    *) args+=("$1"); shift ;;
  esac
done
exec "$REAL_CURL" "${args[@]}"
"""


@pytest.fixture
def silent_server() -> Iterator[str]:
    """A server that takes the connection and never answers, as a GitHub that drops packets does."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(16)
    held: list[socket.socket] = []
    stop = threading.Event()

    def accept() -> None:
        listener.settimeout(0.2)
        while not stop.is_set():
            try:
                held.append(listener.accept()[0])
            except OSError:
                continue

    thread = threading.Thread(target=accept, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{listener.getsockname()[1]}/releases/download"
    stop.set()
    thread.join()
    for conn in held:
        conn.close()
    listener.close()


def _fast_env(tmp: Path, downloads: str) -> dict[str, str]:
    real = shutil.which("curl")
    assert real, "needs curl"
    env = _env(tmp, BALANCE_RELEASE_DOWNLOADS=downloads, REAL_CURL=real)
    (tmp / "stubs" / "curl").write_text(FAST_CURL, encoding="utf-8")
    return env


def _bounded(argv: list[str], env: dict[str, str]) -> tuple[int, str]:
    """Run `argv` for twenty seconds at most, in a session of its own so a curl left waiting goes too."""
    proc = subprocess.Popen(argv, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            start_new_session=True)
    try:
        out, _ = proc.communicate(timeout=20)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        pytest.fail("it kept waiting on a server that never answers")
    return proc.returncode, out


def _helper_tree(tmp: Path) -> Path:
    root = tmp / "install"
    (root / "scripts").mkdir(parents=True)
    shutil.copy(HELPER, root / "scripts" / "install_prebuilt_bundle.sh")
    return root / "scripts" / "install_prebuilt_bundle.sh"


def test_the_installers_lookup_gives_up_on_a_silent_server_and_reads_as_unpublished(
    tmp_path: Path, silent_server: str
) -> None:
    script = 'REPO_URL_PERSISTED=""\n' + _fns("repo_web_url", "release_published") + 'release_published 0.5.0 || echo "not published"\n'
    code, out = _bounded(["bash", "-c", "set -euo pipefail\n" + script], _fast_env(tmp_path, silent_server))
    assert out.strip() == "not published", out


@pytest.mark.parametrize("args", [("--available", "--version", "0.5.0"), ("--version", "0.5.0")],
                         ids=["the-question", "the-download"])
def test_the_bundle_helper_gives_up_on_a_silent_server(tmp_path: Path, silent_server: str, args: tuple[str, ...]) -> None:
    helper = _helper_tree(tmp_path)
    env = _fast_env(tmp_path, silent_server) | {"BALANCE_SERVICE_USER": "no-such-user-2237"}
    code, out = _bounded(["bash", str(helper), *args], env)
    assert code == 1, out


def _limits(text: str, name: str) -> str:
    found = re.search(rf"(?:^|\s){name}=\(([^)]*)\)$", text, re.MULTILINE)
    assert found, f"no {name}"
    return found[1]


def test_every_release_curl_carries_its_limits_and_the_installer_uses_the_helpers_numbers() -> None:
    helper = HELPER.read_text(encoding="utf-8")
    published = _block("release_published() {", "}")
    assert _limits(published, "limits") == _limits(helper, "LOOKUP_LIMITS"), "one rule for a lookup, in both scripts"
    for text in (helper, published):
        for call in re.findall(r"^\s*(?:if ! )?curl [^\n]*", text, re.MULTILINE):
            assert "_LIMITS[@]}" in call or "${limits[@]}" in call, call
    assert all(flag in _limits(helper, "LOOKUP_LIMITS") for flag in ("--connect-timeout", "--max-time", "--retry-max-time"))
    download = _limits(helper, "DOWNLOAD_LIMITS")
    assert all(flag in download for flag in ("--connect-timeout", "--speed-limit", "--speed-time", "--retry-max-time"))
    assert "--max-time" not in download, "a total bound cuts a slow line's download (#2262)"


@pytest.fixture
def slow_server() -> Iterator[str]:
    """A server that sends a 24 KB file at 8 KB/s: slow, never stalled, three seconds in all."""
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen(4)
    stop = threading.Event()

    def serve() -> None:
        listener.settimeout(0.2)
        while not stop.is_set():
            try:
                conn = listener.accept()[0]
            except OSError:
                continue
            with conn:
                conn.recv(4096)
                conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 24576\r\nConnection: close\r\n\r\n")
                for _ in range(24):
                    if stop.is_set():
                        break
                    conn.sendall(b"x" * 1024)
                    time.sleep(0.125)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{listener.getsockname()[1]}/bundle.tar.gz"
    stop.set()
    thread.join()
    listener.close()


def test_a_slow_download_that_never_stalls_finishes(tmp_path: Path, slow_server: str) -> None:
    """#2262 item 4: the bundle's limits, each cut to one second as on a box they are minutes, let a
    three-second download that keeps moving finish; a total bound of one second cut it."""
    env = _fast_env(tmp_path, slow_server)
    limits = _limits(HELPER.read_text(encoding="utf-8"), "DOWNLOAD_LIMITS")
    script = f"DOWNLOAD_LIMITS=({limits})\n" + f'curl -fsSL "${{DOWNLOAD_LIMITS[@]}}" -o "{tmp_path / "bundle"}" "{slow_server}"\n'
    code, out = _bounded(["bash", "-c", "set -euo pipefail\n" + script], env)
    assert code == 0, out
    assert (tmp_path / "bundle").stat().st_size == 24576


# ── 4. A new installation's header names the release step 3 installs ───────────────────────────


def _released_upstream(tmp: Path, versions: list[str]) -> Path:
    """A bare repository whose main carries each version's commit, tag and release notes."""
    seed = tmp / "upstream-seed"
    _git("init", "-q", "-b", "main", str(seed), cwd=tmp)
    (seed / "docs" / "releases").mkdir(parents=True)
    for version in versions:
        (seed / "docs" / "releases" / f"v{version}.md").write_text(f"v{version}\n", encoding="utf-8")
        _git("add", "-A", cwd=seed)
        _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", version, cwd=seed)
        _git("-c", "user.name=t", "-c", "user.email=t@t", "tag", "-a", f"v{version}", "-m", version, cwd=seed)
    bare = tmp / "upstream.git"
    _git("clone", "-q", "--bare", str(seed), str(bare), cwd=tmp)
    return bare


def _header(tmp: Path, bare: Path, env: dict[str, str]) -> str:
    script = (
        f'REPO_URL="{bare}"\nREPO_URL_PERSISTED="{bare}"\nINSTALL_DIR="{tmp / "not-yet"}"\nNEWEST_RELEASE=""\n'
        + _fns("env_value", "follows_main", "repo_web_url", "release_published",
               "versions_for_install")
        + 'versions_for_install\necho "HEADER=$NEWEST_RELEASE"\n'
    )
    proc = _bash(script, env, tmp)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip().removeprefix("HEADER=")


def test_the_header_of_a_new_installation_names_the_release_step_3_installs(tmp_path: Path) -> None:
    """v0.5.1 is tagged and its release still being published: step 3 installs v0.5.0, and the
    header promised v0.5.1."""
    from tests.test_install_follows_the_newest_release import _run

    bare = _released_upstream(tmp_path, ["0.5.0", "0.5.1"])
    _publish(tmp_path, "0.5.0")
    downloads = tmp_path / "releases"
    env = _env(tmp_path, BALANCE_RELEASE_DOWNLOADS=downloads.as_uri())
    (tmp_path / "stubs" / "curl").unlink()  # the real curl reads the file:// directory

    header = _header(tmp_path, bare, env)
    nowhere = tmp_path / "nowhere"
    nowhere.mkdir()
    installed = _run(tmp_path, root_dir=nowhere, install_dir=tmp_path / "opt-balance", upstream=bare, downloads=downloads)

    assert installed["RELEASE"] == "v0.5.0"
    assert header == "0.5.0", "the header names what step 3 installs"


def test_the_header_promises_no_version_it_cannot_confirm(tmp_path: Path) -> None:
    """Where no release can be asked (another host, no mirror), the newest tag may be one step 3
    passes over; the header then names none, and step 3's own line says what it installs."""
    bare = _released_upstream(tmp_path, ["0.5.0", "0.5.1"])
    assert _header(tmp_path, bare, _env(tmp_path)) == ""


# ── 5. The release HEAD stands on is a release, not any tag ─────────────────────────────────────


def _release_at_head(tmp: Path, checkout: Path) -> str:
    script = _fns("env_value", "follows_main", "repo_git", "release_at_head") + f'release_at_head "{checkout}"\n'
    proc = _bash(script, _env(tmp), tmp)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout.strip()


def _stray_tag(checkout: Path, name: str) -> None:
    """A tag the service user made in the installation, where origin never had it."""
    _git("-c", "user.name=t", "-c", "user.email=t@t", "tag", "-a", name, "-m", "stray", cwd=checkout)


def test_a_stray_tag_at_head_is_not_the_release_step_5_deploys(tmp_path: Path) -> None:
    bare = _released_upstream(tmp_path, ["0.5.0"])
    checkout = tmp_path / "opt-balance"
    _git("clone", "-q", str(bare), str(checkout), cwd=tmp_path)
    _stray_tag(checkout, "v9.9.9")  # on HEAD, which origin/main holds, but main carries no notes for it

    assert _release_at_head(tmp_path, checkout) == "v0.5.0"


def test_a_tag_on_a_commit_origin_main_does_not_hold_is_no_release(tmp_path: Path) -> None:
    bare = _released_upstream(tmp_path, ["0.5.0"])
    checkout = tmp_path / "opt-balance"
    _git("clone", "-q", str(bare), str(checkout), cwd=tmp_path)
    (checkout / "docs" / "releases" / "v9.9.9.md").write_text("v9.9.9\n", encoding="utf-8")
    _git("add", "-A", cwd=checkout)
    _git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "local", cwd=checkout)
    _stray_tag(checkout, "v9.9.9")

    assert _release_at_head(tmp_path, checkout) == ""


def test_the_release_at_head_is_still_found_where_main_carries_no_notes(tmp_path: Path) -> None:
    """A fork or a repository from before the notes (#2161): every tag origin/main holds counts,
    as newest_release_tag reads it."""
    checkout = _checkout(tmp_path, ["0.1.0", "0.2.0"])

    assert _release_at_head(tmp_path, checkout) == "v0.2.0"
