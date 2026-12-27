"""One measurement of the disk the app writes on, read by three surfaces (#1111).

A full disk breaks SQLite writes, the daily backup and the journal. The dashboard alert
(`alerts._low_disk_alerts`), `/health` and `/metrics` (the two surfaces a monitor reads without
logging in) all read this module, so a threshold moves in one place.

Two floors, either of which is a warning: a share of the partition free (`DISK_ALERT_THRESHOLD_PCT`
used, i.e. 100 minus it free) and an absolute amount free (`DISK_ALERT_MIN_FREE_GB`). On a 4 TB
disk 10% free is 400 GB while on a 20 GB VPS it is 2 GB: the absolute floor fires where it matters.
"""

from __future__ import annotations

import os
import shutil
import stat
import time
from dataclasses import dataclass
from pathlib import Path

from app.core.config import BASE_DIR, data_dir, get_settings

GIB = 1024**3


@dataclass(frozen=True)
class DiskSpace:
    """Bytes on the partition holding `path`, and the verdict the configured floors give."""

    path: str
    total_bytes: int
    free_bytes: int
    free_ratio: float
    used_pct: float
    threshold_pct: int
    min_free_bytes: int
    warning: bool
    critical: bool


# One walk of a tenant's data directory serves every reader for this long: `/health` (polled by a
# monitor), `/metrics`, the low-disk alert and the System card all call `measure`, which runs in
# the event loop, so a walk per call would be paid many times a minute (#2330).
TREE_CACHE_SECONDS = 60.0
_tree_cache: dict[Path, tuple[float, int]] = {}


def tree_bytes(root: Path) -> int:
    """Bytes of the regular files under `root`, symlinks not followed; what cannot be read counts 0.

    A cloud tenant's data directory is its volume (#2330): the database, its journal, the
    attachments, the certificate and the report archives. It costs what the tenant holds, not what
    the node does, and is walked at most once per `TREE_CACHE_SECONDS`.
    """
    now = time.monotonic()
    held = _tree_cache.get(root)
    if held is not None and now - held[0] < TREE_CACHE_SECONDS:
        return held[1]
    total = 0
    for folder, _dirs, files in os.walk(root):
        for name in files:
            try:
                st = os.lstat(os.path.join(folder, name))
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode):
                total += st.st_size
    _tree_cache[root] = (now, total)
    return total


def measure(path: Path | None = None) -> DiskSpace | None:
    """The partition under `path` (the install by default), or None when it cannot be read.

    None is a withheld measurement, not a healthy one: every reader says "unknown" rather than
    "fine" — the same rule the money paths carry for a figure that could not be computed.
    """
    settings = get_settings()
    threshold = int(settings.DISK_ALERT_THRESHOLD_PCT)
    min_free = int(float(settings.DISK_ALERT_MIN_FREE_GB) * GIB)
    where = path or BASE_DIR

    cloud = settings.BALANCE_DEPLOYMENT == "cloud"
    if cloud:
        # A cloud tenant's filesystem is the node's, shared with other tenants: its free space is
        # their headroom, not this tenant's (#2330). The quota the hosting side sets is the size,
        # and what this tenant's data directory holds is the use. No quota, no measurement.
        quota = settings.BALANCE_VOLUME_QUOTA_BYTES
        if not quota:
            return None
        usage_total = quota
        usage_free = max(0, quota - tree_bytes(data_dir()))
        # The absolute floor is set for a machine's disk (2 GB by default); against a quota of a
        # few GB it would warn for good. On a tenant it is at most a tenth of the quota.
        min_free = min(min_free, quota // 10)
    else:
        try:
            usage = shutil.disk_usage(where)
        except OSError:
            return None
        if not usage.total:
            return None
        usage_total = usage.total
        usage_free = usage.free

    free_ratio = usage_free / usage_total
    used_pct = round((usage_total - usage_free) / usage_total * 100, 1)
    enabled = threshold > 0
    low_share = enabled and used_pct >= threshold
    low_absolute = min_free > 0 and usage_free < min_free
    return DiskSpace(
        path="" if cloud else str(where),
        total_bytes=usage_total,
        free_bytes=usage_free,
        free_ratio=free_ratio,
        used_pct=used_pct,
        threshold_pct=threshold,
        min_free_bytes=min_free,
        warning=low_share or low_absolute,
        critical=(enabled and used_pct >= 95) or (min_free > 0 and usage_free < min_free / 2),
    )
