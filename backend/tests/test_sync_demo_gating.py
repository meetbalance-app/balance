"""The demo subprocess has no bank surface (#1117).

The demo subprocess inherits the operator's environment — `SECRET_KEY`, the Enable Banking app-id,
the certificate path — and `enforce_auth` lets everyone in there. The sync router had no demo
guard, so a demo visitor could reach `/sync/connect` and send the OPERATOR's key to Enable Banking;
and the sync job was registered there too, failing every six hours on a seeded database with no
sessions. Now the router 404s in the demo the way `/system/*` does, and the two bank jobs are not
registered there — measured on the source of `app.main`, the way `test_schedule_offset.py`
measures the offset, because the registration is reachable only through the lifespan.
"""

from __future__ import annotations

import inspect

import pytest
from httpx import AsyncClient

from app.api.v1.endpoints import sync as sync_endpoints

pytestmark = pytest.mark.asyncio


async def test_sync_status_reachable_outside_demo(client: AsyncClient) -> None:
    assert (await client.get("/api/v1/sync/status")).status_code == 200


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/api/v1/sync/status"),
        ("get", "/api/v1/sync/connect?aspsp_name=Testbank&country=NL"),
        ("get", "/api/v1/sync/list-aspsps?country=NL"),
        ("get", "/api/v1/sync/list-sessions"),
        ("post", "/api/v1/sync/trigger"),
    ],
)
async def test_the_whole_sync_router_is_absent_inside_the_demo_subprocess(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch, method: str, path: str
) -> None:
    monkeypatch.setattr(sync_endpoints, "_is_demo_subprocess", lambda: True)

    resp = await getattr(client, method)(path)

    assert resp.status_code == 404


def test_the_bank_jobs_are_registered_only_outside_the_demo_subprocess() -> None:
    """Both `add_job` calls for the bank sit under `if _bank_jobs:`, and that flag is the demo
    predicate negated — the ledger read that feeds the first run is skipped there as well."""
    import app.main as main

    source = inspect.getsource(main)
    assert "_bank_jobs = not _is_demo_subprocess()" in source
    for job_id in ("sync_all_accounts", "daily_token_expiry_check"):
        registration = source.index(f'id="{job_id}"')
        guard = source.rfind("if _bank_jobs:", 0, registration)
        assert guard != -1, f"{job_id} is registered outside the demo guard"
        assert source[guard:registration].count("scheduler.add_job(") == 1, job_id
    assert "if _bank_jobs else None" in source
