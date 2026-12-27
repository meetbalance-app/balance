"""The routes the public demo does not have (#1636), and the files it takes from a visitor (#2017).

The demo subprocess lets everyone in (`enforce_auth`), so a route there is something an anonymous
visitor can make the box do. `/system` and `/sync` are absent there as whole routers
(`_block_in_demo` in each). This is the same answer for single routes in routers the demo keeps:
every route that sends something out of the box (a notification, a push message, a mail, a request
to an AI provider or a blockchain API) or stores an address to send to. Their reads, deletes and
trigger choices stay, so the demo's seeded channels, schedule and wallet still draw. 404 rather
than 403, as there: a visitor is not told the route exists.

A visitor's receipt or report PDF lies on the operator's disk until the reseed: `limit_files_in_demo`.
"""

from __future__ import annotations

import os
from collections import Counter
from datetime import date

from fastapi import HTTPException, Request, status

from app.api.deps import _is_demo_subprocess
from app.core.client_ip import rate_key, resolve_client_ip
from app.core.config import data_dir
from app.core.timezone import today_local

# Receipts and report PDFs a day from one visitor and from all together (which bounds the table),
# and what the demo's data folder may hold before it takes none until the nightly reseed.
FILES_A_VISITOR_A_DAY = 10
FILES_A_DAY = 500
DATA_FOLDER_BYTES = 250 * 1024 * 1024

_files: Counter[str] = Counter()
_counted_on: date | None = None


async def block_in_demo() -> None:
    """404 in the demo subprocess; nothing on any other instance, the one that spawns it included."""
    if _is_demo_subprocess():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")


def _bytes_held() -> int:
    total = 0
    for folder, _dirs, names in os.walk(data_dir()):
        for name in names:
            try:
                total += os.lstat(os.path.join(folder, name)).st_size
            except OSError:
                continue
    return total


async def limit_files_in_demo(request: Request) -> None:
    """In the demo subprocess, count this visitor's file or refuse it; every attempt counts."""
    global _counted_on
    if not _is_demo_subprocess():
        return
    today = today_local()
    if _counted_on != today:
        _files.clear()
        _counted_on = today
    visitor = rate_key(resolve_client_ip(request))  # an IPv6 /64 is one visitor
    if _files[visitor] >= FILES_A_VISITOR_A_DAY:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"The demo takes {FILES_A_VISITOR_A_DAY} files a day from one visitor; try again tomorrow.",
        )
    if _files.total() >= FILES_A_DAY:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "The demo takes no more files today.")
    if _bytes_held() >= DATA_FOLDER_BYTES:
        raise HTTPException(
            status.HTTP_507_INSUFFICIENT_STORAGE, "The demo's storage is full until its nightly reset."
        )
    _files[visitor] += 1


def reset_for_tests() -> None:
    """Forget the day's counts. Tests only."""
    _files.clear()
