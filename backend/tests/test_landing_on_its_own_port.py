"""Every instance on a host runs its own landing server, and stops only its own (#1596).

The backend started its landing server by killing whatever listened on :3100 and binding
0.0.0.0:3100. A second instance on the same host (a review stack, a second install) therefore
stopped the first one's landing and served its own in its place. Address and port are this
instance's settings now: `LANDING_HOST`, all interfaces by default for a reverse proxy on another
machine (127.0.0.1 when the proxy runs on the same host), and `LANDING_PORT`. The one process a
start stops is the leftover this instance recorded itself, while that pid is still a landing
server on this port. The post-update smoke check follows the address, on loopback for a wildcard
bind.

These start real processes: the landing servers `main.start_landing` spawns, and stand-ins whose
command line reads like one. Without the change `start_landing` and both settings do not exist,
and the smoke check probed 127.0.0.1:3100 whatever the address of the instance.
"""

from __future__ import annotations

import os
import signal
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest

from app import main
from app.core.config import Settings, get_settings

REPO_ROOT = Path(__file__).resolve().parents[2]

#: A stand-in whose command line reads like a landing server on the port it is given, and which
#: holds that port the way one would.
_LOOKALIKE = (
    "import socket, sys, time\n"
    "s = socket.socket()\n"
    "s.bind(('127.0.0.1', int(sys.argv[3])))\n"
    "s.listen()\n"
    "time.sleep(60)\n"
)


def _free_ports(count: int) -> list[int]:
    """`count` distinct ports nothing listens on, held open together so none is handed out twice."""
    probes = [socket.socket() for _ in range(count)]
    try:
        for probe in probes:
            probe.bind(("127.0.0.1", 0))
        return [int(probe.getsockname()[1]) for probe in probes]
    finally:
        for probe in probes:
            probe.close()


def _cfg(port: int) -> Settings:
    return get_settings().model_copy(update={"LANDING_PORT": port})


def _lookalike(port: int) -> list[str]:
    return [sys.executable, "-c", _LOOKALIKE, "app.landing_static:app", "--port", str(port)]


def _holding(proc: subprocess.Popen[bytes], port: int) -> None:
    """Wait until a lookalike holds its port. Popen returns once the exec has begun, while
    /proc/<pid>/cmdline can still be empty, so a start that reads it at once finds no landing
    there and leaves it running: the CI flake of 5 October 2026 (TimeoutExpired below)."""
    deadline = time.monotonic() + 30
    while True:
        try:
            socket.create_connection(("127.0.0.1", port), timeout=1).close()
            return
        except OSError:
            if proc.poll() is not None or time.monotonic() > deadline:
                raise
            time.sleep(0.05)


def _page(port: int) -> str:
    """The page served on `port`, once the server there answers; it takes a moment to start."""
    deadline = time.monotonic() + 30
    while True:
        try:
            return httpx.get(f"http://127.0.0.1:{port}/", timeout=2, trust_env=False).text
        except httpx.TransportError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.2)


@pytest.fixture
def dist(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A built landing of one page; a spawned server reads its path from the environment."""
    built = tmp_path / "dist"
    built.mkdir()
    (built / "index.html").write_text("<!doctype html><title>landing</title>", encoding="utf-8")
    monkeypatch.setenv("LANDING_DIST_PATH", str(built))
    return built


@pytest.fixture
def processes() -> Iterator[list[subprocess.Popen[bytes]]]:
    """Every process a test starts, stopped when the test ends."""
    started: list[subprocess.Popen[bytes]] = []
    yield started
    for proc in started:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=10)


def test_two_instances_with_their_own_port_serve_side_by_side(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, processes: list[subprocess.Popen[bytes]]
) -> None:
    """THE ACCEPTANCE LINE: two instances on one host, each with its own landing port, both serve
    their own page, and starting the second left the first one running."""
    ports = dict(zip(("first", "second"), _free_ports(2), strict=True))
    for name, port in ports.items():
        instance = tmp_path / name
        (instance / "dist").mkdir(parents=True)
        (instance / "dist" / "index.html").write_text(
            f"<!doctype html><title>{name}</title>", encoding="utf-8"
        )
        monkeypatch.setenv("LANDING_DIST_PATH", str(instance / "dist"))
        processes.append(main.start_landing(_cfg(port), pid_file=instance / "landing.pid"))

    for name, port in ports.items():
        assert f"<title>{name}</title>" in _page(port), f"the {name} instance does not serve its page"
    assert [proc.poll() for proc in processes] == [None, None]


def test_the_landing_listens_on_all_interfaces_by_default_and_records_its_pid(
    dist: Path, tmp_path: Path, processes: list[subprocess.Popen[bytes]]
) -> None:
    """All interfaces by default, for a reverse proxy on another machine; a proxy on the same host
    sets 127.0.0.1."""
    assert Settings.model_fields["LANDING_HOST"].default == "0.0.0.0"
    (port,) = _free_ports(1)
    pid_file = tmp_path / "landing.pid"

    proc = main.start_landing(_cfg(port), pid_file=pid_file)
    processes.append(proc)

    # Right after the spawn the child may not have exec'd yet, and its cmdline reads empty.
    deadline = time.monotonic() + 10
    cmdline = Path(f"/proc/{proc.pid}/cmdline").read_bytes()
    while not cmdline and time.monotonic() < deadline:
        time.sleep(0.05)
        cmdline = Path(f"/proc/{proc.pid}/cmdline").read_bytes()
    assert b"--host\x000.0.0.0\x00" in cmdline
    assert pid_file.read_text(encoding="utf-8") == str(proc.pid)


def test_a_start_stops_the_leftover_it_recorded(
    dist: Path, tmp_path: Path, processes: list[subprocess.Popen[bytes]]
) -> None:
    """An unclean stop leaves the server holding the port; the next start clears exactly that."""
    (port,) = _free_ports(1)
    leftover = subprocess.Popen(_lookalike(port))
    processes.append(leftover)
    _holding(leftover, port)
    pid_file = tmp_path / "landing.pid"
    pid_file.write_text(str(leftover.pid), encoding="utf-8")

    processes.append(main.start_landing(_cfg(port), pid_file=pid_file))

    assert leftover.wait(timeout=10) == -signal.SIGKILL


@pytest.mark.parametrize(
    "case",
    [
        "another instance holds this port",
        "the pid file names a landing on another port",
        "the pid file names no landing at all",
    ],
)
def test_a_start_leaves_every_other_process_alone(
    case: str, dist: Path, tmp_path: Path, processes: list[subprocess.Popen[bytes]]
) -> None:
    """The first case is the one #1596 is about: what holds the port is not this instance's."""
    port, other = _free_ports(2)
    pid_file = tmp_path / "landing.pid"
    if case == "another instance holds this port":
        bystander = subprocess.Popen(_lookalike(port))
    elif case == "the pid file names a landing on another port":
        bystander = subprocess.Popen(_lookalike(other))
        pid_file.write_text(str(bystander.pid), encoding="utf-8")
    else:
        bystander = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        pid_file.write_text(str(bystander.pid), encoding="utf-8")
    processes.append(bystander)
    if case != "the pid file names no landing at all":
        _holding(bystander, port if case == "another instance holds this port" else other)

    processes.append(main.start_landing(_cfg(port), pid_file=pid_file))

    with pytest.raises(subprocess.TimeoutExpired):
        bystander.wait(timeout=1)


@pytest.mark.parametrize(
    ("answer", "probed"),
    [("0.0.0.0 3107", "http://127.0.0.1:3107/"), ("192.0.2.10 3107", "http://192.0.2.10:3107/")],
    ids=["wildcard-bind", "one-address"],
)
def test_the_smoke_check_probes_the_address_of_this_instance(
    answer: str, probed: str, tmp_path: Path
) -> None:
    """With the landing on :3107 the post-update smoke check asks :3107, on loopback for a wildcard
    bind and on the address itself otherwise. It asked 127.0.0.1:3100 whatever the settings, so an
    instance with a landing of its own failed the check and had its update rolled back."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    probes = tmp_path / "probes.log"
    # The backend's own settings parser, for an instance whose landing is at `answer`.
    (bin_dir / "uv").write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        f'  *LANDING_HOST*) echo "{answer}" ;;\n'
        "  *LANDING_PAGE*) echo 1 ;;\n"
        "  *) echo 0 ;;\n"
        "esac\n",
        encoding="utf-8",
    )
    # Every probe answers 200 and is written down.
    (bin_dir / "curl").write_text(
        f"#!/bin/sh\nprintf '%s\\n' \"$*\" >> '{probes}'\nprintf 200\n", encoding="utf-8"
    )
    for stub in bin_dir.iterdir():
        stub.chmod(0o755)
    env = {name: value for name, value in os.environ.items() if name != "BALANCE_LANDING_URL"}
    env["PATH"] = f"{bin_dir}:{env['PATH']}"

    subprocess.run(
        ["bash", str(REPO_ROOT / "scripts" / "smoke_check.sh"), "--health"],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )

    asked = probes.read_text(encoding="utf-8")
    assert probed in asked
    assert ":3100" not in asked
