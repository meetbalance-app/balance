"""Can this install write the things Balance is expected to write?

WHY THIS EXISTS. `balance.service` runs under ``ProtectSystem=strict`` with
``ReadWritePaths=/opt/balance/backend/data /opt/balance/backend/.env`` — the whole filesystem is
read-only except one directory and one file. Four features wrote outside that and nobody knew until
a reader pressed a button and met "Internal server error.": saving a setting, uploading a
certificate, attaching a receipt, and a copilot action. Each was repaired where it stood. This
answers the same question BEFORE the button, and keeps answering it for whatever is added next.

EVIDENCE, NOT CONFIGURATION — the rule the other probes in this directory state for themselves.
Reading `ReadWritePaths` out of the unit file would prove an intention; a unit can be edited without
being installed, a drop-in can widen it, and a bind mount can be missing. So this asks the
filesystem, in the process that actually has to do the writing.

IT WRITES NOTHING. ``os.open(path, O_WRONLY | O_APPEND)`` opens an existing file for writing and
appends nothing; ``os.access(dir, W_OK)`` does not touch the disk at all. A probe that created a
scratch file to prove it could create a scratch file would be its own smallest bug.

NEVER RAISES — a health check must not break a page. Same contract as ``backup_health.collect`` and
``history_health.collect``.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path

from app.core.config import data_dir, env_file_path

logger = logging.getLogger(__name__)

# Named separately so a test can point them somewhere else, the way the endpoints' own constants
# are monkeypatched.
ENV_FILE = env_file_path()
DATA_DIR = data_dir()


@dataclass(frozen=True)
class WriteTarget:
    """One thing Balance has to be able to write, and whether it can."""

    name: str
    path: str
    writable: bool
    reason: str | None = None


@dataclass(frozen=True)
class CapabilityHealth:
    """What this install lets the service write. Empty targets means the probe itself failed."""

    targets: tuple[WriteTarget, ...] = ()

    @property
    def all_writable(self) -> bool:
        return bool(self.targets) and all(t.writable for t in self.targets)


def _probe_file(name: str, path: Path) -> WriteTarget:
    """Open the file for append and close it — no bytes, no new inode."""
    try:
        fd = os.open(path, os.O_WRONLY | os.O_APPEND)
    except OSError as exc:
        return WriteTarget(name, str(path), False, exc.strerror or str(exc))
    os.close(fd)
    return WriteTarget(name, str(path), True)


def _probe_dir(name: str, path: Path) -> WriteTarget:
    """Ask about the directory rather than creating something in it."""
    if not path.is_dir():
        return WriteTarget(name, str(path), False, "No such directory")
    if not os.access(path, os.W_OK | os.X_OK):
        return WriteTarget(name, str(path), False, "Read-only file system")
    return WriteTarget(name, str(path), True)


def _probe() -> tuple[WriteTarget, ...]:
    """The targets, in the order a reader meets them."""
    return (
        _probe_file("config", ENV_FILE),
        _probe_dir("data", DATA_DIR),
    )


def collect() -> CapabilityHealth:
    """What this install can write. Never raises."""
    try:
        return CapabilityHealth(targets=_probe())
    except Exception:
        logger.warning("Capability health check failed (non-fatal).", exc_info=True)
        return CapabilityHealth()
