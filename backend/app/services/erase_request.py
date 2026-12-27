"""A cloud tenant's request to erase their account (#2208), recorded for the hosting side.

On a box of the owner's own, removing the box is erasure, and on a box somebody runs for them the
operator runs `scripts/erase_instance.py`. A Balance Cloud tenant has neither: the container, its
data volume and the backups of it are the hosting side's, so the app cannot erase them itself. It
records the request where the hosting side reads it — a file beside the database, on the tenant's
data volume, and the background status the operator token reads — and the hosting side's procedure
removes the stack, the data, the backups and the name.

The file holds the moment of the first request and nothing else; a second request keeps it.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from app.core.config import data_dir

FILE_NAME = "erase-requested.json"


def request_file() -> Path:
    return data_dir() / FILE_NAME


def requested_at() -> datetime | None:
    """When the erase was requested, or None when it was not (or the file cannot be read)."""
    try:
        return datetime.fromisoformat(json.loads(request_file().read_text("utf-8"))["requested_at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def record() -> datetime:
    """Record the request once and return its moment; a recorded request is kept as it was."""
    existing = requested_at()
    if existing is not None:
        return existing
    moment = datetime.now(tz=UTC)
    target = request_file()
    # Written whole beside it, then linked into place: a link never replaces, so of two requests at
    # once the first one's moment stands and the second reads it.
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{FILE_NAME}.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"requested_at": moment.isoformat()}) + "\n")
        os.link(tmp, target)
    except FileExistsError:
        return requested_at() or moment
    finally:
        os.unlink(tmp)
    return moment
