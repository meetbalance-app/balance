"""A notice that cannot be sent fails its scheduled job, where the scheduler logs it as an error (#1973).

The daily checks and digests caught every failure and logged it at DEBUG, which the service does
not print, so the scheduler recorded each run as done and nobody heard that nothing went out. Now
the error leaves the job: APScheduler logs a job that raised at ERROR, with its traceback. The
daily digest still tries the phone when the channels fail, and fails after it.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from types import SimpleNamespace

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

import app.main as main
from app.core.config import get_settings
from app.core.timezone import today_local
from app.schemas.dashboard import Alert
from app.services import alerts, copilot_digest, email_alerts, push_notifications
from app.services import notification_channels as nc

pytestmark = pytest.mark.asyncio


class Down(RuntimeError):
    pass


async def _down(*_args: object, **_kwargs: object) -> int:
    raise Down("the channel is down")


def _returning(found: object) -> Callable[..., Awaitable[list[object]]]:
    async def _found(*_args: object, **_kwargs: object) -> list[object]:
        return [found]

    return _found


@pytest.mark.parametrize(
    ("job", "detectors"),
    [
        (
            main._scheduled_budget_check,
            {"budget_overrun_alerts": SimpleNamespace(severity="critical", label="Groceries", pct=112.0)},
        ),
        (main._scheduled_upcoming_bill_check, {"upcoming_bill_alerts": SimpleNamespace()}),
        (
            main._scheduled_large_debit_check,
            {
                # The second name is the one the check reads since #1973; the first, before it.
                name: SimpleNamespace(
                    id="t_x", counterparty_name="Garage", amount_minor=-90000, currency="EUR",
                    booking_date=today_local(),
                )
                for name in ("detect_large_debit_transactions", "large_debits_to_tell")
            },
        ),
    ],
    ids=["budget", "upcoming_bill", "large_debit"],
)
async def test_a_daily_check_whose_notice_fails_raises(
    own_session: None,
    monkeypatch: pytest.MonkeyPatch,
    job: Callable[[], Awaitable[None]],
    detectors: dict[str, object],
) -> None:
    for name, found in detectors.items():
        monkeypatch.setattr(alerts, name, _returning(found), raising=False)
    monkeypatch.setattr(push_notifications, "upcoming_bill_body", lambda _bill: "Rent: ~€950.00")
    monkeypatch.setattr(nc, "dispatch_apprise_notification", _down)

    with pytest.raises(Down):
        await job()


@pytest.mark.parametrize(
    "job", [main._scheduled_copilot_digest, main._scheduled_monthly_report], ids=["weekly", "monthly"]
)
async def test_a_digest_that_fails_raises(
    own_session: None, monkeypatch: pytest.MonkeyPatch, job: Callable[[], Awaitable[None]]
) -> None:
    monkeypatch.setattr(copilot_digest, "dispatch_digest", _down)

    with pytest.raises(Down):
        await job()


async def test_the_daily_digest_still_tries_the_phone_and_then_raises(
    own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    pushed: list[str] = []

    async def _alerts(_db: AsyncSession) -> list[object]:
        return [SimpleNamespace(severity="critical", label="Disk space low", message="95% used")]

    async def _no_mail(_db: AsyncSession, **_kwargs: object) -> None:
        return None

    async def _push(_db: AsyncSession, _alerts: list[object]) -> None:
        pushed.append("push")

    monkeypatch.setattr(email_alerts, "collect_active_alerts", _alerts)
    monkeypatch.setattr(email_alerts, "send_alert_email", _no_mail)
    monkeypatch.setattr(nc, "dispatch_daily_alert_digest", _down)
    monkeypatch.setattr(push_notifications, "notify_daily_alert_digest", _push)

    with pytest.raises(Down):
        await main._scheduled_alert_email()
    assert pushed == ["push"], "a channel that is down does not keep the phone from hearing"


class _SmtpDown:
    def __init__(self, *_args: object, **_kwargs: object) -> None:
        raise ConnectionRefusedError("the mail server is down")


def _mail_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = get_settings()
    for attr, value in {
        "SMTP_HOST": "smtp.example.test", "SMTP_PORT": 587, "ALERT_EMAIL_TO": "owner@example.test",
        "ALERT_EMAIL_ENABLED": True,
    }.items():
        monkeypatch.setattr(settings, attr, value, raising=False)
    monkeypatch.setattr(email_alerts, "check_address", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(email_alerts.smtplib, "SMTP", _SmtpDown)


@pytest.mark.parametrize("channels_down", [False, True], ids=["mail down", "mail and channels down"])
async def test_a_mail_that_fails_fails_the_digest_after_the_channels_and_the_phone(
    own_session: None, monkeypatch: pytest.MonkeyPatch, channels_down: bool
) -> None:
    """The alert mail swallowed its own failure, so the job read as done (#2122, item 2)."""
    tried: list[str] = []

    async def _alerts(_db: AsyncSession) -> list[Alert]:
        return [Alert(id="low_disk", kind="low_disk", severity="critical", label="Disk space low", message="95% used")]

    async def _channels(_db: AsyncSession, _alerts: list[Alert]) -> int:
        tried.append("channels")
        if channels_down:
            raise Down("the channel is down")
        return 1

    async def _push(_db: AsyncSession, _alerts: list[Alert]) -> None:
        tried.append("push")

    _mail_configured(monkeypatch)
    monkeypatch.setattr(email_alerts, "collect_active_alerts", _alerts)
    monkeypatch.setattr(nc, "dispatch_daily_alert_digest", _channels)
    monkeypatch.setattr(push_notifications, "notify_daily_alert_digest", _push)

    with pytest.raises(Down if channels_down else ConnectionRefusedError):
        await main._scheduled_alert_email()
    assert tried == ["channels", "push"], "a mail that fails keeps neither the channels nor the phone from trying"
