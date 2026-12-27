"""tests/test_metrics_endpoint.py — Prometheus /metrics endpoint (item 8.3)."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.mark.asyncio
async def test_metrics_endpoint_exposes_prometheus_text(client: AsyncClient) -> None:
    # Generate at least one request so the counter holds something.
    await client.get("/health")

    response = await client.get("/metrics")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")

    body = response.text
    # The standard Prometheus instrumentator metrics must be present.
    assert "http_requests_total" in body
    assert "http_request_duration_seconds" in body


@pytest.mark.asyncio
async def test_the_metrics_bearer_is_compared_in_constant_time(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """#1379: `/metrics` compared its bearer with `!=`, the one token comparison in the app that
    did. A right and a wrong token answer the same with either comparison, so the spy on
    `hmac.compare_digest` is what makes this fail on the old line. And a token that is not ASCII is
    a 401, not a 500: compare_digest refuses such a str, so the comparison is made on bytes."""
    import hmac

    from app import main as main_module

    token = "m" * 40
    monkeypatch.setattr(main_module.settings, "API_TOKEN", token)
    compared: list[tuple[bytes, bytes]] = []
    real = hmac.compare_digest

    def spy(a: bytes, b: bytes) -> bool:
        compared.append((a, b))
        return real(a, b)

    monkeypatch.setattr(main_module.hmac, "compare_digest", spy)

    assert (await client.get("/metrics")).status_code == 401
    wrong = await client.get("/metrics", headers={"Authorization": "Bearer wrong"})
    assert wrong.status_code == 401
    right = await client.get("/metrics", headers={"Authorization": f"Bearer {token}"})
    assert right.status_code == 200
    assert (b"Bearer wrong", f"Bearer {token}".encode()) in compared
    odd = await client.get("/metrics", headers={"Authorization": "Bearer \xe9".encode("latin-1")})
    assert odd.status_code == 401


@pytest.mark.asyncio
async def test_metrics_excludes_its_own_handler(client: AsyncClient) -> None:
    await client.get("/metrics")
    response = await client.get("/metrics")
    body = response.text
    # /metrics and /health are excluded from instrumentation (excluded_handlers).
    assert 'handler="/metrics"' not in body
    assert 'handler="/health"' not in body


# ── Bank-sync freshness (Issue #115) ──────────────────────────────────────────
#
# WHY THIS METRIC IS READ FROM THE DATABASE. Sync health used to live only inside the running
# process: `_last_sync_at` and friends in `sync_service` are module globals that reset to `None`
# on every restart of `balance.service`. A sync that stops RUNNING then produces no error, no
# push and no alert — the one silence `docs/help/notifications.md` promises the reader they are
# protected from. So the gauge is sourced from the ledger at scrape time — since #1296 through
# `sync_history.last_success_at`, the answer `/sync/status` and `/health` give — and these tests
# assert exactly that difference: the process has never synced in any of them, and the number
# still has to be right.
#
# WHY NO COUNTER. `backend/app/services/sync_service.py` is hard-blocked by the Enable-Banking
# guard, and a counter would have to be incremented inside it. A gauge read from the database
# touches no guarded file, which is why this is the shape the issue settled on.

METRIC = "balance_bank_sync_last_success_timestamp"


def _metric_value(body: str, name: str) -> float | None:
    """The sample's value, or None when the metric is absent (comments never count as samples)."""
    for line in body.splitlines():
        if line.startswith("#") or not line.startswith(name):
            continue
        rest = line[len(name):]
        if rest[:1] not in {" ", ""}:  # `..._created` and friends are different metrics
            continue
        return float(rest.strip())
    return None


@pytest.mark.asyncio
async def test_bank_sync_freshness_is_the_newest_last_synced_in_the_database(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.models.account import Account
    from app.models.enable_banking_session import EnableBankingSession
    from app.services import sync_service

    older = datetime(2026, 9, 3, 6, 0, 0)
    newest = datetime(2026, 9, 4, 18, 30, 0)
    # A bank was linked once: only then are the accounts' stamps a bank's, and a floor for the
    # answer the gauge shares with `/sync/status` (#1296). No round is logged here, so the floor
    # answers.
    db_session.add(EnableBankingSession(session_id="sess-metrics", aspsp_name="Test Bank", authorized=True))
    db_session.add_all([
        Account(id="acc-old", iban="NL91ABNA0417164300", name="Betaal", balance=100.0,
                currency="EUR", is_active=True, is_manual=False, last_synced=older),
        Account(id="acc-new", iban="NL20INGB0001234567", name="Spaar", balance=200.0,
                currency="EUR", is_active=True, is_manual=False, last_synced=newest),
    ])
    await db_session.commit()

    # A DECOY IN THE PROCESS, WHICH IS THE WHOLE POINT. The first version of this asserted that the
    # in-process timestamp was None, reasoning that the test process has never run a sync. That is
    # true of the file on its own and false in a full suite run — some earlier test sets the global,
    # and the assertion failed in CI while passing locally, on ordering rather than on behaviour.
    #
    # Standing a DIFFERENT value in the process is the stronger test anyway: it proves the gauge
    # ignores what the process thinks even when the process thinks something, which is exactly the
    # failure the metric exists for — a restart, or a stale global, reporting itself as a fresh sync.
    decoy = datetime(2020, 1, 1, 12, 0, 0)
    monkeypatch.setattr(sync_service, "_last_sync_at", decoy, raising=False)
    assert sync_service.get_sync_status().last_sync_at == decoy

    body = (await client.get("/metrics")).text
    exported = _metric_value(body, METRIC)
    assert exported == newest.replace(tzinfo=UTC).timestamp()
    assert exported != decoy.replace(tzinfo=UTC).timestamp(), "the gauge read the process, not the DB"


@pytest.mark.asyncio
async def test_bank_sync_freshness_is_absent_when_nothing_has_ever_synced(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """An install with no synced account exports no sample — never a 0, which reads as 1970.

    A freshness alert on a zero would fire forever on a manual-only install, so absence is the
    honest answer: there is no last successful sync to be stale.
    """
    from app.models.account import Account

    db_session.add(
        Account(id="acc-manual", iban="NL44RABO0123456789", name="Contant", balance=50.0,
                currency="EUR", is_active=True, is_manual=True, last_synced=None)
    )
    await db_session.commit()

    body = (await client.get("/metrics")).text
    assert _metric_value(body, METRIC) is None


@pytest.mark.asyncio
async def test_bank_sync_freshness_is_absent_on_a_seeded_ledger(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    """#1296: accounts a seed stamped, on an install that never held a bank session, are not a sync
    that happened. The gauge read `MAX(last_synced)` on its own and exported them as a freshness;
    it now reads the function `/sync/status` reads, which has known that since #1299."""
    from app.models.account import Account

    db_session.add(
        Account(id="acc-seeded", iban="NL44RABO0123456780", name="Seeded", balance=0.0,
                currency="EUR", is_active=True, is_manual=False, last_synced=datetime(2026, 8, 19, 8, 50))
    )
    await db_session.commit()

    body = (await client.get("/metrics")).text
    assert _metric_value(body, METRIC) is None
