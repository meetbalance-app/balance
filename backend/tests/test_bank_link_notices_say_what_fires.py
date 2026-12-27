"""The two bank-link rows of the notification grid say what fires (#2026).

`token_expiry` goes out, by push and to the channels, while a bank connection has a few days left;
`bank_disconnect` goes to the channels once the connection has expired. The grid said the reverse:
"Token expired — has already expired" over the early warning and "Bank session expiry — within 7
days of expiring" over the lapse, and the help repeated it. Here the window is read from the
sentence the grid shows and driven through the real sync, so the copy and the code cannot part
again; the lapse row and the help are held to the same facts.
"""

from __future__ import annotations

import json
import re
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.timezone import today_local
from app.services import sync_service
from app.services.notification_channels import TRIGGER_BANK_DISCONNECT, TRIGGER_TOKEN_EXPIRY
from tests.sync_harness import CHECKING, mock_client, wire_balance

REPO_ROOT = Path(__file__).resolve().parents[2]
NUMBER_WORDS = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven"}


def _matrix(locale: str) -> dict[str, str]:
    messages = json.loads((REPO_ROOT / f"frontend/src/lib/i18n/messages/{locale}.json").read_text(encoding="utf-8"))
    return messages["settings"]["notifMatrix"]


def _window() -> int:
    """The days the early-warning row promises, as the grid writes them."""
    match = re.search(r"within (\d+) days", _matrix("en")["triggerTokenExpiryDesc"])
    assert match, "the early-warning row names no window"
    return int(match.group(1))


def _help_row(event: str) -> str:
    text = (REPO_ROOT / "docs/help/notifications.md").read_text(encoding="utf-8")
    rows = [line for line in text.splitlines() if line.startswith(f"| {event} |")]
    assert len(rows) == 1, f"the help grid has no single row for {event!r}"
    return rows[0]


async def _triggers_sent(db: AsyncSession, monkeypatch: pytest.MonkeyPatch, days_ahead: int) -> list[str]:
    """The channel triggers one real sync sends for a consent that ends `days_ahead` from today."""
    for name, value in (("_is_syncing", False), ("_last_sync_at", None), ("_expiry_date", None)):
        monkeypatch.setattr(sync_service, name, value)
    valid_until = f"{(today_local() + timedelta(days=days_ahead)).isoformat()}T00:00:00Z"
    stored = {"session_id": "session-2026", "access": {"valid_until": valid_until}, "accounts": [CHECKING]}
    client = mock_client([CHECKING], {CHECKING["uid"]: wire_balance("100.00")})
    client.__aenter__.return_value.get_session = AsyncMock(
        return_value={"accounts": [CHECKING], "access": {"valid_until": valid_until}}
    )
    apprise = AsyncMock()
    with (
        patch("app.services.sync_service.load_sessions_db", AsyncMock(return_value=[stored])),
        patch("app.services.sync_service.upsert_session_db", AsyncMock(return_value=None)),
        patch("app.services.sync_service.EnableBankingClient", return_value=client),
        patch("app.services.notification_channels.dispatch_apprise_notification", apprise),
        patch("app.services.push_notifications.notify_sync_error", AsyncMock()),
        patch("app.services.push_notifications.notify_token_expiry", AsyncMock()),
    ):
        await sync_service.sync_all_accounts(db)
    return [call.kwargs["trigger"] for call in apprise.await_args_list]


async def test_the_early_warning_goes_out_on_the_last_day_of_the_window_its_row_names(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = await _triggers_sent(db_session, monkeypatch, _window())
    assert TRIGGER_TOKEN_EXPIRY in sent and TRIGGER_BANK_DISCONNECT not in sent, sent


async def test_the_early_warning_stays_silent_a_day_before_that_window(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent = await _triggers_sent(db_session, monkeypatch, _window() + 1)
    assert TRIGGER_TOKEN_EXPIRY not in sent and TRIGGER_BANK_DISCONNECT not in sent, sent


def test_each_row_is_named_for_its_own_event_in_english_and_dutch() -> None:
    en, nl = _matrix("en"), _matrix("nl")
    days = _window()
    assert en["triggerTokenExpiry"] == "Bank connection expiring"
    assert en["triggerBankDisconnect"] == "Bank connection expired"
    assert "has expired" in en["triggerBankDisconnectDesc"]
    assert nl["triggerTokenExpiry"] == "Bankkoppeling verloopt"
    assert nl["triggerBankDisconnect"] == "Bankkoppeling verlopen"
    assert f"binnen {days} dagen" in nl["triggerTokenExpiryDesc"]
    assert "verlopen" in nl["triggerBankDisconnectDesc"]


def test_the_help_grid_says_the_same() -> None:
    days = NUMBER_WORDS[_window()]
    assert f"within {days} days" in _help_row("Bank connection expiring")
    assert "has expired" in _help_row("Bank connection expired")
