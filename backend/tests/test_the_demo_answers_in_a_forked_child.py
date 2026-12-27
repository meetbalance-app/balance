"""A forked test process builds its own demo databases (#2475).

mutmut runs the suite once in one pytest (its stats), which builds and caches the demo households'
in-memory databases, then forks one child per mutant. Each cached database is served by one worker
thread, and a thread does not survive fork: before tests/conftest.py forgot them in the child, the
child's first demo query never returned, and every mutant whose run reached a demo test was
reported "timeout" whatever it did. This test forks the way mutmut does and asks the child for rows.
"""
from __future__ import annotations

import asyncio
import os
import signal
import threading
import time

from sqlalchemy import func, select

from app.models.transaction import Transaction
from app.services import demo_data

# Building both households in the parent and again in the child took 6 s here. A hang never ends.
_CHILD_DEADLINE_S = 120


async def _rows(household: str) -> int:
    maker = await demo_data.get_demo_sessionmaker(household)
    async with maker() as session:
        return (await session.execute(select(func.count()).select_from(Transaction))).scalar_one()


def _child_counts_rows() -> int:
    """In the child: query both households on a fresh thread (this one still holds the parent's loop)."""
    counts: list[int] = []

    def run() -> None:
        counts.extend(asyncio.run(_both()))

    async def _both() -> list[int]:
        return [await _rows(household) for household in demo_data.DEMO_HOUSEHOLDS]

    worker = threading.Thread(target=run)
    worker.start()
    worker.join()
    return 0 if len(counts) == len(demo_data.DEMO_HOUSEHOLDS) and all(counts) else 3


async def test_a_forked_child_reads_the_demo_households_the_parent_had_built() -> None:
    for household in demo_data.DEMO_HOUSEHOLDS:
        assert await _rows(household) > 0

    pid = os.fork()
    if pid == 0:  # pragma: no cover - the child; its exit code is the verdict
        code = 2
        try:
            code = _child_counts_rows()
        finally:
            os._exit(code)

    deadline = time.monotonic() + _CHILD_DEADLINE_S
    while True:
        done, status = os.waitpid(pid, os.WNOHANG)
        if done:
            break
        if time.monotonic() > deadline:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
            raise AssertionError(
                f"the forked child's demo query did not return in {_CHILD_DEADLINE_S} s: "
                "it used the parent's demo engines, whose worker threads did not survive fork"
            )
        await asyncio.sleep(0.1)
    assert os.waitstatus_to_exitcode(status) == 0, (
        "the forked child could not read the demo households (exit code "
        f"{os.waitstatus_to_exitcode(status)}: 2 is an error, 3 an empty household)"
    )
