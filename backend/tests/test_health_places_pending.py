"""`/health` says "pending" before the first load of the shop list since the start, not null (#1887).

The owner read `"places":{"fixture":null}` in the first minute after an update and took it for a
fault; the list was there, and the first round 45 s in said "ok". The state starts as "pending".
Read in a child process, because the suite's own module has long since been set by other tests.
"""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys

import pytest
from httpx import AsyncClient

from app.services import merchant_fixture as mf

BACKEND = pathlib.Path(__file__).resolve().parents[1]


def test_a_fresh_process_starts_pending() -> None:
    child = subprocess.run(
        [sys.executable, "-c", "from app.services import merchant_fixture as m; print(repr(m.fixture_state))"],
        cwd=BACKEND, env=dict(os.environ), capture_output=True, text=True, check=False,
    )
    assert child.returncode == 0, child.stderr
    assert child.stdout.strip() == "'pending'"


@pytest.mark.asyncio
async def test_health_reads_pending_until_the_first_round(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mf, "fixture_state", "pending")
    assert (await client.get("/health")).json()["places"] == {"fixture": "pending"}
    monkeypatch.setattr(mf, "fixture_state", "ok")
    assert (await client.get("/health")).json()["places"] == {"fixture": "ok"}
