"""The landing's `security.txt` is renewed before it expires: the suite says so 60 days ahead (#1794).

RFC 9116 makes `Expires` a required field and tells a reader to treat a file past it as stale, so
on that day the reporting route it names stops counting, and nothing announced the date. This goes
red 60 days before it, while there is time to renew the file. It reads
`landing/public/.well-known/security.txt` when the tree carries one and skips when it does not;
the rule itself is measured on two texts of its own either way.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from pathlib import Path

import pytest

from app.core.timezone import local_tz, today_local

SECURITY_TXT = Path(__file__).resolve().parents[2] / "landing" / "public" / ".well-known" / "security.txt"

#: How long before `Expires` the suite turns red.
WARN_DAYS = 60


def _days_left(text: str, today: date) -> int:
    """Days from `today` to the file's `Expires` day, in Amsterdam: RFC 9116 asks for exactly one
    such field, written as an RFC 3339 moment."""
    found = re.findall(r"^Expires:[ \t]*(\S+)[ \t]*$", text, flags=re.MULTILINE | re.IGNORECASE)
    assert len(found) == 1, f"a security.txt carries exactly one Expires field, this one {len(found)}"
    expires = datetime.fromisoformat(found[0])
    assert expires.tzinfo is not None, f"Expires {found[0]!r} names no zone"
    return (expires.astimezone(local_tz()).date() - today).days


def test_the_rule_counts_the_days_to_expires() -> None:
    today = date(2026, 9, 29)

    assert _days_left("Contact: mailto:security@example.org\nExpires: 2026-11-27T00:00:00.000Z\n", today) == 59
    assert _days_left("Expires: 2027-09-28T00:00:00.000Z\n", today) == 364
    with pytest.raises(AssertionError, match="exactly one Expires"):
        _days_left("Contact: mailto:security@example.org\n", today)


@pytest.mark.wall_clock("a reminder on the real calendar: RFC 9116 keeps Expires within a year, so a year ahead it is always due")
def test_the_landing_security_txt_does_not_expire_within_sixty_days() -> None:
    if not SECURITY_TXT.exists():
        pytest.skip("this tree carries no landing/public/.well-known/security.txt")

    left = _days_left(SECURITY_TXT.read_text(encoding="utf-8"), today_local())

    assert left >= WARN_DAYS, (
        f"security.txt expires in {left} days: move its Expires line on (at most a year ahead, "
        "RFC 9116) and publish the landing again"
    )
