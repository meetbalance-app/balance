from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth import AuthUser
from app.models.report_template import ReportTemplate
from app.services import report_lease
from app.services.report_lease import LEASE_SECONDS

#
# Service tests
#


@pytest.fixture(autouse=True)
def _clear_leases():
    """Clear leases before and after each test."""
    report_lease._LEASES.clear()
    yield
    report_lease._LEASES.clear()


@pytest.fixture
def fake_now(monkeypatch: pytest.MonkeyPatch) -> dict[str, float]:
    """Provides a controlled time.monotonic() that we can advance."""
    state = {"now": 1000.0}

    def _now():
        return state["now"]

    monkeypatch.setattr(report_lease, "_now", _now)
    return state


def test_service_take_free_report(fake_now: dict[str, float]):
    """A free report is taken."""
    lease = report_lease.claim("tpl_1", "holder_A")
    assert lease.holder == "holder_A"
    assert lease.since == 1000.0
    assert lease.expires == 1000.0 + LEASE_SECONDS


def test_service_refresh(fake_now: dict[str, float]):
    """The holder's refresh keeps `since` and moves `expires` on by `LEASE_SECONDS`."""
    lease_1 = report_lease.claim("tpl_1", "holder_A")

    fake_now["now"] = 1010.0
    lease_2 = report_lease.claim("tpl_1", "holder_A")

    assert lease_2.holder == "holder_A"
    assert lease_2.since == lease_1.since  # kept since
    assert lease_2.expires == 1010.0 + LEASE_SECONDS  # updated expires


def test_service_another_holder_gets_unchanged_lease(fake_now: dict[str, float]):
    """Another holder gets the current lease back, unchanged."""
    lease_1 = report_lease.claim("tpl_1", "holder_A")

    fake_now["now"] = 1010.0
    lease_2 = report_lease.claim("tpl_1", "holder_B")

    assert lease_2.holder == "holder_A"
    assert lease_2.since == 1000.0
    assert lease_2.expires == lease_1.expires


def test_service_takeover(fake_now: dict[str, float]):
    """`takeover=True` always wins, and the new holder's `since` is the takeover moment."""
    report_lease.claim("tpl_1", "holder_A")

    fake_now["now"] = 1020.0
    lease_2 = report_lease.claim("tpl_1", "holder_B", takeover=True)

    assert lease_2.holder == "holder_B"
    assert lease_2.since == 1020.0
    assert lease_2.expires == 1020.0 + LEASE_SECONDS


def test_service_expired_lease_is_gone(fake_now: dict[str, float]):
    """A lease at or past `expires` is gone: the next claimant takes it, and `_live` drops it."""
    report_lease.claim("tpl_1", "holder_A")

    fake_now["now"] = 1000.0 + LEASE_SECONDS + 1.0

    lease_2 = report_lease.claim("tpl_1", "holder_B")
    assert lease_2.holder == "holder_B"
    assert lease_2.since == fake_now["now"]


def test_service_release():
    """`release` by a different holder leaves the lease in place; `release` by the holder frees it."""
    report_lease.claim("tpl_1", "holder_A")

    # different holder leaves it in place
    report_lease.release("tpl_1", "holder_B")
    current = report_lease._live("tpl_1")
    assert current is not None
    assert current.holder == "holder_A"

    # holder frees it
    report_lease.release("tpl_1", "holder_A")
    assert report_lease._live("tpl_1") is None


#
# Endpoint tests
#


async def _seed_template(db_session: AsyncSession) -> str:
    user = AuthUser(username="lease_user", password_hash="dummy")
    db_session.add(user)
    await db_session.flush()

    template_id = "tpl_lease_1"
    template = ReportTemplate(
        id=template_id,
        user_id=user.id,
        name="Test Template",
        description="description",
        category="cashflow",
        config_json={"layout": [], "widgets": []},
    )
    db_session.add(template)
    await db_session.commit()
    return template_id


async def test_endpoint_two_holders(client, db_session: AsyncSession):
    """Two holders on one template: the second gets `is_you: false` and the first holder's name."""
    template_id = await _seed_template(db_session)

    # First holder claims
    resp1 = await client.post(
        f"/api/v1/reports/templates/{template_id}/lease",
        json={"holder": "sess_A", "takeover": False, "release": False},
    )
    assert resp1.status_code == 200
    data1 = resp1.json()
    assert data1["holder"] == "sess_A"
    assert data1["is_you"] is True

    # Second holder tries to claim
    resp2 = await client.post(
        f"/api/v1/reports/templates/{template_id}/lease",
        json={"holder": "sess_B", "takeover": False, "release": False},
    )
    assert resp2.status_code == 200
    data2 = resp2.json()
    assert data2["holder"] == "sess_A"
    assert data2["is_you"] is False


async def test_endpoint_takeover(client, db_session: AsyncSession):
    """With `takeover: true` the second wins."""
    template_id = await _seed_template(db_session)

    # First holder claims
    await client.post(
        f"/api/v1/reports/templates/{template_id}/lease",
        json={"holder": "sess_A", "takeover": False, "release": False},
    )

    # Second holder takes over
    resp = await client.post(
        f"/api/v1/reports/templates/{template_id}/lease",
        json={"holder": "sess_B", "takeover": True, "release": False},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["holder"] == "sess_B"
    assert data["is_you"] is True


async def test_endpoint_release(client, db_session: AsyncSession):
    """With `release: true` the answer is `holder: null`, `is_you: false`, `held_for_seconds: 0.0`."""
    template_id = await _seed_template(db_session)

    # First holder claims
    await client.post(
        f"/api/v1/reports/templates/{template_id}/lease",
        json={"holder": "sess_A", "takeover": False, "release": False},
    )

    # First holder releases
    resp = await client.post(
        f"/api/v1/reports/templates/{template_id}/lease",
        json={"holder": "sess_A", "takeover": False, "release": True},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["holder"] is None
    assert data["is_you"] is False
    assert data["held_for_seconds"] == 0.0


async def test_endpoint_unknown_template(client):
    """An unknown template answers 404."""
    resp = await client.post(
        "/api/v1/reports/templates/tpl_does_not_exist/lease",
        json={"holder": "sess_A", "takeover": False, "release": False},
    )
    assert resp.status_code == 404


async def test_endpoint_invalid_holder(client, db_session: AsyncSession):
    """A `holder` that is empty or longer than 64 characters answers 422."""
    template_id = await _seed_template(db_session)

    resp_empty = await client.post(
        f"/api/v1/reports/templates/{template_id}/lease",
        json={"holder": "", "takeover": False, "release": False},
    )
    assert resp_empty.status_code == 422

    long_holder = "A" * 65
    resp_long = await client.post(
        f"/api/v1/reports/templates/{template_id}/lease",
        json={"holder": long_holder, "takeover": False, "release": False},
    )
    assert resp_long.status_code == 422
