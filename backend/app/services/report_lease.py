"""The soft lock — one report, one editor at a time, and nothing is ever lost by it.

Her section 19 rules that a composition cannot be merged: moving a block and deleting that same
block have no average. Whoever arrives later watches the report move and can take the editing over
with one button. Taking over costs nothing, because there is no unsaved work — which is exactly why
this works with automatic saving and would not with a Save button.

WHY THIS IS IN MEMORY AND NOT IN THE DATABASE, and it is a property of what a lease IS rather than a
shortcut. A lease is true for the next forty seconds and false afterwards; it has no history worth
keeping, nothing reconciles against it, and a restart SHOULD drop every one of them — an editor who
is gone is gone. Persisting it would add a table, a migration and a cleanup job to hold a value
whose whole meaning is that it expires.

WHAT A HOLDER IS. Balance signs in as one account, so two people in a household are two SESSIONS of
the same user rather than two users. The lease is therefore keyed on the session, and the line the
loser sees says that the report is being edited elsewhere rather than naming a person — the app has
no name to name. That is a deliberate departure from her drawing, which shows "Marit bewerkt nu".
"""

from __future__ import annotations

import time
from dataclasses import dataclass

# Long enough to survive a slow tab and a lost frame, short enough that a closed window frees the
# report before anyone gets impatient. The client refreshes at a third of it.
LEASE_SECONDS = 45.0


@dataclass(frozen=True)
class Lease:
    """Who holds a report, and since when."""

    holder: str
    since: float
    expires: float


_LEASES: dict[str, Lease] = {}


def _now() -> float:
    return time.monotonic()


def _live(template_id: str) -> Lease | None:
    lease = _LEASES.get(template_id)
    if lease is None:
        return None
    if lease.expires <= _now():
        _LEASES.pop(template_id, None)
        return None
    return lease


def claim(template_id: str, holder: str, *, takeover: bool = False) -> Lease:
    """Take or refresh the lease.

    A free report is taken. A report you already hold is refreshed. A report somebody else holds is
    left alone unless `takeover` says otherwise — and a takeover always succeeds, because there is
    never unsaved work to lose. That is the whole design: the lock is soft, and the reason it can be
    is that the report saves itself.
    """
    now = _now()
    current = _live(template_id)

    if current is not None and current.holder != holder and not takeover:
        return current

    since = current.since if current is not None and current.holder == holder else now
    lease = Lease(holder=holder, since=since, expires=now + LEASE_SECONDS)
    _LEASES[template_id] = lease
    return lease


def release(template_id: str, holder: str) -> None:
    """Give it up on leaving. A holder can only release their own lease."""
    current = _live(template_id)
    if current is not None and current.holder == holder:
        _LEASES.pop(template_id, None)
