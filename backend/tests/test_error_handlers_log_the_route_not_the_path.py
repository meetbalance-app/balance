"""The error handlers write the route's template, never the path a name stands in (#2105, item 2).

The access line names the route's template since #2021, but the three handlers behind it wrote
``request.url.path`` into their own WARNING or ERROR: a conflict the database refused, a number past
its range and an unhandled error on ``/counterparties/Jansen`` each put the counterparty's name in
the journal. The handlers are main.py's own, mounted on a small app with one route per fault.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError

from app.main import (
    _integrity_error_handler,
    _overflow_error_handler,
    _unhandled_exception_handler,
)

_NAME = "Jansen"


def _integrity() -> None:
    raise IntegrityError("INSERT INTO probe", {}, Exception("UNIQUE constraint failed"))


def _overflow() -> None:
    raise OverflowError("Python int too large to convert to SQLite INTEGER")


def _unhandled() -> None:
    raise RuntimeError("probe fault")


def _wrapped_integrity() -> None:
    try:
        _integrity()
    except IntegrityError as exc:
        raise RuntimeError("session teardown failed") from exc


_FAULTS: dict[str, tuple[Callable[[], None], int]] = {
    "integrity": (_integrity, 409),
    "overflow": (_overflow, 422),
    "unhandled": (_unhandled, 500),
    "integrity-wrapped": (_wrapped_integrity, 409),
}


def _app() -> FastAPI:
    probe = FastAPI()
    probe.add_exception_handler(IntegrityError, _integrity_error_handler)
    probe.add_exception_handler(OverflowError, _overflow_error_handler)
    probe.add_exception_handler(Exception, _unhandled_exception_handler)

    @probe.get("/api/v1/probe/{fault}/{name}")
    async def _route(fault: str, name: str) -> None:
        _FAULTS[fault][0]()

    return probe


@pytest.mark.asyncio
@pytest.mark.parametrize("fault", list(_FAULTS))
async def test_the_handler_names_the_route_not_the_name(
    fault: str, caplog: pytest.LogCaptureFixture
) -> None:
    transport = ASGITransport(app=_app(), raise_app_exceptions=False)
    with caplog.at_level(logging.WARNING, logger="app.main"):
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get(f"/api/v1/probe/{fault}/{_NAME}")

    assert resp.status_code == _FAULTS[fault][1]
    lines = [r.getMessage() for r in caplog.records if r.name == "app.main"]
    assert any("GET /api/v1/probe/{fault}/{name}" in line for line in lines), lines
    assert _NAME not in caplog.text
