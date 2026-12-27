"""The async tests run on the event loop the service runs the app on (#2266).

`balance.service` starts uvicorn, which picks its loop from `--loop` ("auto" when the unit names
none: uvloop, installed by `uvicorn[standard]`). pytest-asyncio picks the stdlib loop unless told
otherwise, so the suite ran every async test on a loop production never uses. `conftest.py`'s
`_ServiceLoopPolicy` now makes every loop the service's; this test fails the day the two differ —
the unit pins another `--loop`, or the policy goes.
"""

from __future__ import annotations

import asyncio
import shlex
from pathlib import Path

import pytest_asyncio
from uvicorn.config import Config

UNIT = Path(__file__).resolve().parents[1] / "balance.service"


def _service_loop() -> str:
    """The `--loop` the unit's uvicorn runs with, "auto" when it names none (uvicorn's default)."""
    (start,) = [line for line in UNIT.read_text().splitlines() if line.startswith("ExecStart=")]
    argv = shlex.split(start.removeprefix("ExecStart="))
    assert argv[0].endswith("/uvicorn"), start
    for i, arg in enumerate(argv):
        if arg == "--loop":
            return argv[i + 1]
        if arg.startswith("--loop="):
            return arg.removeprefix("--loop=")
    return "auto"


async def test_an_async_test_runs_on_the_loop_the_service_runs_on() -> None:
    factory = Config(app="app.main:app", loop=_service_loop()).get_loop_factory()
    assert factory is not None
    services = factory()
    try:
        # The suite runs a subclass of it that keeps its nets on (`_service_loop_class` in conftest).
        assert isinstance(asyncio.get_running_loop(), type(services))
    finally:
        services.close()


def test_the_service_runs_on_uvloop() -> None:
    """What "auto" means here: uvloop is installed, so the loop above is not the stdlib one."""
    import uvloop

    factory = Config(app="app.main:app", loop=_service_loop()).get_loop_factory()
    assert factory is not None
    services = factory()
    try:
        assert isinstance(services, uvloop.Loop)
    finally:
        services.close()


_BUILT: list[asyncio.AbstractEventLoop] = []


@pytest_asyncio.fixture(scope="session")
async def _built_once_a_session() -> None:
    _BUILT.append(asyncio.get_running_loop())


async def test_a_session_fixture_is_built_once(_built_once_a_session: None) -> None:
    """The loop comes from a policy, not a hook that rebuilt the session runner, and with it every
    session fixture (`setup_database`), for each async test (#2266)."""
    assert len(_BUILT) == 1


async def test_a_session_fixture_is_built_once_for_a_second_test_too(
    _built_once_a_session: None,
) -> None:
    assert len(_BUILT) == 1
