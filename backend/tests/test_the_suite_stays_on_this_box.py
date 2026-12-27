"""The suite reaches no host but this one, and nothing of the running app (#1793).

Two holes, both measured on 29 September 2026: a test on old code sent a real request to a bank's
API, because nothing stopped a socket from leaving the box; and three report tests reached
`fetch_period_words` unstubbed, which posts to whatever holds :3000 — on a developer's box the
live app. The brake and the stubs live in conftest.py; these hold them there.
"""

from __future__ import annotations

import asyncio
import errno
import inspect
import socket

import pytest

from app.services import report_pdf_renderer

# Taken at import, before any test's fixtures: the real functions the suite must never call.
_REAL_FETCHES = {
    name: fn
    for name, fn in vars(report_pdf_renderer).items()
    if name.startswith("fetch_") and inspect.iscoroutinefunction(fn)
}


def test_every_fetch_of_the_renderer_is_stubbed_in_a_test() -> None:
    assert _REAL_FETCHES, "the renderer has no fetch_* left: this test no longer measures anything"
    unstubbed = sorted(name for name, fn in _REAL_FETCHES.items() if getattr(report_pdf_renderer, name) is fn)
    assert unstubbed == [], f"conftest.py leaves these reaching the frontend on :3000: {unstubbed}"


@pytest.mark.parametrize(
    ("host", "port"),
    [
        ("192.0.2.1", 443),  # TEST-NET-1: never a real host, and off this box
        ("127.0.0.1", 3000),  # loopback, but the running frontend's port
        ("::1", 8000),  # the same for the backend, over IPv6
    ],
)
def test_a_connect_beyond_the_box_or_to_an_app_port_is_refused(
    network_brake: list[str], host: str, port: int
) -> None:
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    try:
        sock = socket.socket(family, socket.SOCK_STREAM)
    except OSError as exc:
        # A box without IPv6 (our own CI runners boot with ipv6.disable=1) cannot even open the socket, so nothing
        # leaves over it: a stronger refusal than the brake's, and the only one such a box can show.
        assert family == socket.AF_INET6 and exc.errno == errno.EAFNOSUPPORT, exc
        return
    with sock, pytest.raises(ConnectionRefusedError, match="no host but this one"):
        sock.connect((host, port))
    assert network_brake == [f"{host}:{port}"]
    network_brake.clear()  # recorded, and cleared here, or the brake fails this test at teardown


def test_loopback_on_a_port_of_its_own_passes() -> None:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        with socket.create_connection(server.getsockname(), timeout=2):
            pass


async def test_a_connect_on_the_services_loop_is_refused_too(network_brake: list[str]) -> None:
    """uvloop connects in libuv, past `socket.socket.connect`: the loop itself judges it (#2266)."""
    with pytest.raises(ConnectionRefusedError, match="no host but this one"):
        await asyncio.open_connection("192.0.2.1", 9)
    assert network_brake == ["192.0.2.1:9"]
    network_brake.clear()  # recorded, and cleared here, or the brake fails this test at teardown


async def test_loopback_on_a_port_of_its_own_passes_on_the_services_loop() -> None:
    server = await asyncio.start_server(lambda r, w: w.close(), "127.0.0.1", 0)
    async with server:
        _reader, writer = await asyncio.open_connection(*server.sockets[0].getsockname()[:2])
        writer.close()
        await writer.wait_closed()


async def test_a_name_the_services_loop_resolves_reaches_the_suites_resolver(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """uvloop resolves in libuv, past a test's patched `socket.getaddrinfo`; the loop asks it (#2266)."""
    asked: list[object] = []

    def resolver(host: object, *args: object, **kwargs: object) -> list[object]:
        asked.append(host)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 9))]

    monkeypatch.setattr(socket, "getaddrinfo", resolver)
    loop = asyncio.get_running_loop()
    assert await loop.getaddrinfo("bank.example", 443) == [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 9))]
    assert asked == ["bank.example"]
