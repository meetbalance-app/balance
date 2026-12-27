"""The disk the app writes on is measured once and read by the alert, `/health` and `/metrics` (#1111).

A full disk breaks SQLite writes, the daily backup and the journal, and the first signal used to
be a 500. The dashboard alert measured it; the two surfaces a monitor reads without logging in did
not. `shutil.disk_usage` is patched to 5% free on a 100 GiB disk, and all three surfaces have to
say so — and the absolute floor fires on a small disk where the share would not.
"""

from __future__ import annotations

from collections import namedtuple

import pytest
from httpx import AsyncClient

from app.services import alerts as alerts_service
from app.services import disk_space

Usage = namedtuple("Usage", "total used free")
GIB = disk_space.GIB


def _disk(monkeypatch: pytest.MonkeyPatch, total_gib: float, free_gib: float) -> None:
    monkeypatch.setattr(
        disk_space.shutil,
        "disk_usage",
        lambda _p: Usage(int(total_gib * GIB), int((total_gib - free_gib) * GIB), int(free_gib * GIB)),
    )


@pytest.mark.asyncio
async def test_health_carries_a_disk_block_that_warns_at_five_percent_free(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _disk(monkeypatch, 100, 5)
    body = (await client.get("/health")).json()
    assert body["disk"]["warning"] is True
    assert body["disk"]["critical"] is True, "95% used is the critical line"
    assert body["disk"]["free_bytes"] == 5 * GIB
    assert body["disk"]["free_ratio"] == pytest.approx(0.05)

    _disk(monkeypatch, 100, 50)
    body = (await client.get("/health")).json()
    assert body["disk"]["warning"] is False


@pytest.mark.asyncio
async def test_metrics_export_the_free_space(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    _disk(monkeypatch, 100, 5)
    text = (await client.get("/metrics")).text
    samples = {
        line.split(" ")[0]: float(line.split(" ")[1])
        for line in text.splitlines()
        if line.startswith("balance_disk_free_")
    }
    assert samples == {"balance_disk_free_bytes": float(5 * GIB), "balance_disk_free_ratio": 0.05}


def test_the_absolute_floor_fires_where_the_share_would_not(monkeypatch: pytest.MonkeyPatch) -> None:
    """20 GB disk, 1.5 GB free: 92.5% used trips the share too — so take 10 GB with 1.5 GB free,
    85% used, under the 90% share and under the 2 GB floor. The old rule said nothing here."""
    _disk(monkeypatch, 10, 1.5)
    space = disk_space.measure()
    assert space is not None and space.used_pct == 85.0
    assert space.warning is True
    assert space.critical is False, "critical is half the floor (1 GB)"
    alert = alerts_service._low_disk_alerts()
    assert len(alert) == 1 and alert[0].severity == "warning"

    _disk(monkeypatch, 10, 0.5)
    space = disk_space.measure()
    assert space is not None and space.critical is True


def test_an_unreadable_disk_is_unknown_not_fine(monkeypatch: pytest.MonkeyPatch) -> None:
    def _raise(_p: object) -> Usage:
        raise OSError("gone")

    monkeypatch.setattr(disk_space.shutil, "disk_usage", _raise)
    assert disk_space.measure() is None
    assert alerts_service._low_disk_alerts() == []
