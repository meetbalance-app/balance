from __future__ import annotations

from sqlalchemy import String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin

# A CHOICE BELONGS TO THE READER, NOT TO THE BROWSER: the preferences below live here, and
# `localStorage` keeps a mirror of them for the first paint (the server is the truth).
#
# WHAT DELIBERATELY STAYS ON THE DEVICE, and both exclusions are about meaning rather than size:
#   * the four WebAuthn app-lock keys (`balance.app-lock.v1.*`). A credential registered on one
#     device is not a credential on another; carrying them across would claim a lock that is not
#     there.
#   * `balance.offline.last-live-read-at`: when THIS browser last reached the API, a per-device
#     fact; shared, it would tell a phone dark for a day that its data is minutes old.
#
# An ALLOWLIST rather than a free key/value store: it caps what a bug can write, and it is the one
# place a reader of this code can see where the line runs.
READER_PREFERENCE_KEYS: frozenset[str] = frozenset(
    {
        "dashboard.config",  # hidden cards, column arrangement, which cards are compact
        "dashboard.rest",  # Zen on or off
        "locale",  # the language
        "theme",  # light or dark
        "categorize.recent",  # recently used categories in the picker
        "investments.first-value-notice",  # a dismissed notice
        "app-lock-onboarding",  # a dismissed prompt
        "txn.presets",  # saved transaction filters — WORK the reader made, not a preference
        "questions.state",  # the question round, what was closed with "I don't know", the strip (#1310)
        "welcome-card",  # the welcome card's route ("bank" or "import"), or "closed" (#1276)
        "insights.row",  # the Insights page's row of up to six category ids, a JSON array
        "tester.labels",  # the tester's fifty sampled ids and the choice per id (#1563)
        "loans.payment-marks",  # what the reader said a loan payment was: the instalment or an extra (#2953)
        "recurring.duplicate-choices",  # whether bills told apart under one payee are one bill (#2991)
    }
)

# Big enough for the largest of them by a wide margin (the whole set measures ~1.4 kB typically and
# 5.3 kB at its worst), small enough that a runaway writer cannot fill the database. Saved
# transaction filters are the one that could grow, which is why the cap is stated rather than left
# to `Text`'s absence of one.
READER_PREFERENCE_MAX_BYTES = 64 * 1024


class ReaderPreference(Base, TimestampMixin):
    """One reader-level preference, so a choice survives a change of device.

    No ``user_id``: Balance is single-user by design (CLAUDE.md), and the closest precedent —
    ``RecurringTabOverride``, the one whose docstring already argued for surviving device changes —
    carries none either. ``DashboardAlertAcknowledgement`` does, but it hangs off ``auth_users``
    for the acknowledgement's own lifecycle rather than for tenancy.

    The value is an opaque string. What is inside it belongs to the browser that wrote it (JSON for
    the board's layout, ``"1"``/``"0"`` for a flag), and the server deliberately does not parse it:
    a schema here would be a second definition of the frontend's shapes, and it is the frontend
    that changes them.
    """

    __tablename__ = "reader_preferences"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
