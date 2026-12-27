"""A cloud tenant's system health describes the tenant, not the machine it shares (#2330).

On a Balance Cloud node the memory, the filesystem, the unit state and the container's paths are
other tenants' headroom and the hosting side's layout. With `BALANCE_DEPLOYMENT=cloud`, then,
`/system/health`, `/system/version` and `/system/config` carry none of them, and the disk figure
(and the low-disk alert) is the quota the hosting side sets in `BALANCE_VOLUME_QUOTA_BYTES`
against what the data directory holds. A self-hosted box keeps every figure it had.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from httpx import AsyncClient
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.services import disk_space

pytestmark = pytest.mark.asyncio

GIB = disk_space.GIB


def _node_disk_is_not_read(_path: object) -> object:
    raise AssertionError("a cloud tenant read the node's filesystem")


@pytest.fixture(autouse=True)
def _fresh_walk(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(disk_space, "_tree_cache", {})


@pytest.fixture
def cloud_tenant(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """A cloud tenant whose data directory is `tmp_path/data`, holding 1 MiB in two files."""
    monkeypatch.setattr(get_settings(), "BALANCE_DEPLOYMENT", "cloud")
    monkeypatch.setattr(get_settings(), "OPERATOR_ACTIONS", False)
    monkeypatch.setattr(disk_space.shutil, "disk_usage", _node_disk_is_not_read)
    data = tmp_path / "data"
    (data / "attachments").mkdir(parents=True)
    (data / "balance.db").write_bytes(b"\0" * (768 * 1024))
    (data / "attachments" / "receipt.pdf").write_bytes(b"\0" * (256 * 1024))
    (data / "elsewhere").symlink_to(tmp_path)  # a link is not followed or counted
    monkeypatch.setattr(disk_space, "data_dir", lambda: data)
    return data


async def test_cloud_health_names_no_memory_unit_path_or_node_disk(
    client: AsyncClient, cloud_tenant: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "BALANCE_VOLUME_QUOTA_BYTES", None)
    body = (await client.get("/api/v1/system/health")).json()
    assert body["memory"] == {}
    assert body["services"] == {}
    assert body["writable"]["targets"] == []
    assert "all_ok" in body["writable"]
    assert body["version"]["db_path"] == ""
    storage = body["storage"]
    assert "db_path" not in storage
    for key in ("disk_total_bytes", "disk_free_bytes", "disk_used_pct"):
        assert key not in storage, f"{key} without a quota would be the node's"


async def test_cloud_version_and_config_name_no_path(client: AsyncClient, cloud_tenant: Path) -> None:
    assert (await client.get("/api/v1/system/version")).json()["db_path"] == ""
    assert (await client.get("/api/v1/system/config")).json()["enable_banking_cert_path"] == ""


async def test_cloud_disk_is_the_quota_against_the_data_directory(
    client: AsyncClient, cloud_tenant: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "BALANCE_VOLUME_QUOTA_BYTES", 4 * 1024 * 1024)
    storage = (await client.get("/api/v1/system/health")).json()["storage"]
    assert storage["disk_total_bytes"] == 4 * 1024 * 1024
    assert storage["disk_free_bytes"] == 3 * 1024 * 1024
    assert storage["disk_used_pct"] == 25.0


async def test_cloud_low_disk_alert_judges_the_tenant_volume(
    client: AsyncClient, cloud_tenant: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "DISK_ALERT_MIN_FREE_GB", 0.0)
    monkeypatch.setattr(get_settings(), "BALANCE_VOLUME_QUOTA_BYTES", 1024 * 1024 + 1024)
    space = disk_space.measure()
    assert space is not None
    assert space.path == ""
    assert space.free_bytes == 1024
    assert space.warning and space.critical

    body = (await client.get("/health")).json()
    assert body["disk"]["free_bytes"] == 1024
    assert body["disk"]["warning"] is True

    monkeypatch.setattr(get_settings(), "BALANCE_VOLUME_QUOTA_BYTES", 100 * 1024 * 1024)
    space = disk_space.measure()
    assert space is not None and not space.warning

    monkeypatch.setattr(get_settings(), "BALANCE_VOLUME_QUOTA_BYTES", None)
    assert disk_space.measure() is None, "no quota is an unknown disk, not the node's"


async def test_a_self_hosted_box_keeps_every_figure(client: AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    assert get_settings().BALANCE_DEPLOYMENT == "selfhost"
    # Even when set, the quota is read on a cloud tenant only.
    monkeypatch.setattr(get_settings(), "BALANCE_VOLUME_QUOTA_BYTES", 1024)
    body = (await client.get("/api/v1/system/health")).json()
    storage = body["storage"]
    assert storage.get("db_path")
    assert storage["disk_total_bytes"] > 1024
    assert body["writable"]["targets"], "the self-hosted card lists what the service may write"
    assert set(body["services"]) == {get_settings().SERVICE_UNIT_NAME, get_settings().FRONTEND_UNIT_NAME}
    if Path("/proc/meminfo").exists():
        assert body["memory"].get("total_mb")
    assert (await client.get("/api/v1/system/config")).json()["enable_banking_cert_path"]
    space = disk_space.measure()
    assert space is not None
    assert space.path and space.total_bytes == shutil.disk_usage(space.path).total


async def test_a_small_quota_is_not_judged_by_the_machine_floor(
    cloud_tenant: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The 2 GB floor is a machine's; a 1 GiB tenant holding 1 MiB is fine, and warns at 90% used."""
    monkeypatch.setattr(get_settings(), "DISK_ALERT_MIN_FREE_GB", 2.0)
    monkeypatch.setattr(get_settings(), "BALANCE_VOLUME_QUOTA_BYTES", GIB)
    space = disk_space.measure()
    assert space is not None
    assert not space.warning and not space.critical
    assert space.min_free_bytes == GIB // 10


async def test_the_walk_is_held_for_a_minute(cloud_tenant: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert disk_space.tree_bytes(cloud_tenant) == 1024 * 1024
    (cloud_tenant / "more.bin").write_bytes(b"\0" * 1024)
    assert disk_space.tree_bytes(cloud_tenant) == 1024 * 1024, "a second reader inside the minute walks nothing"
    clock = disk_space.time.monotonic() + disk_space.TREE_CACHE_SECONDS + 1
    monkeypatch.setattr(disk_space.time, "monotonic", lambda: clock)
    assert disk_space.tree_bytes(cloud_tenant) == 1024 * 1024 + 1024


@pytest.mark.parametrize(("raw", "quota"), [("", None), ("0", None), ("2147483648", 2 * GIB)])
async def test_the_quota_reads_empty_and_zero_as_none(raw: str, quota: int | None) -> None:
    read = Settings(BALANCE_VOLUME_QUOTA_BYTES=raw).BALANCE_VOLUME_QUOTA_BYTES
    assert read == quota


@pytest.mark.parametrize("raw", ["ten gigabytes", "-1", "1.5", 1.5, True])
async def test_a_quota_that_is_not_a_byte_count_refuses_the_start(raw: object) -> None:
    with pytest.raises(ValidationError, match="BALANCE_VOLUME_QUOTA_BYTES"):
        Settings(BALANCE_VOLUME_QUOTA_BYTES=raw)
