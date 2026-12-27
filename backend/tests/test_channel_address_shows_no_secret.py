"""A channel's masked address shows the scheme, and the host only for a server the reader runs (#2066).

`mask_target_url` returned the scheme plus whatever `urlparse` read as the host. The quick setup
puts the secret exactly there: Telegram's bot token (its `:` sent as `%3A`, which `urlparse` keeps
verbatim as an IPv6 zone), Pushover's app token, Slack's token A, Discord's webhook id. That string
is `target_masked` in every channel row the API returns, and the settings screens print it, while
the help and the remove dialog promise the address is never shown in full. These pin the seven
quick-setup shapes and the rule behind them, on the function and through `GET /channels`.
"""

from __future__ import annotations

from urllib.parse import quote

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.notification_channel import NotificationChannel
from app.services import notification_channels as channel_service

CHANNELS = "/api/v1/notifications/channels"

TELEGRAM_BOT_TOKEN = "123456789:AAHfakeBotTokenXyz"  # noqa: S105 — a made-up test value
TELEGRAM_CHAT_ID = "-1001234567890"
# Pushover's two values are the quick setup's own placeholders (notification-channels.tsx).
PUSHOVER_USER_PLACEHOLDER = "uQiRzpo4DXghDmr9QzzfQu27cmVRsG"
PUSHOVER_APP_PLACEHOLDER = "azGDORePK8LJCdXdxFAsQ4P2nJ6kE5"

# The seven quick-setup shapes, as `notification-channels.tsx` builds them: (name, target, the
# masked form, the fields that are secret).
QUICK_SETUP = [
    (
        "telegram",
        f"tgram://{quote(TELEGRAM_BOT_TOKEN, safe='')}/{TELEGRAM_CHAT_ID}",
        "tgram://***",
        [TELEGRAM_BOT_TOKEN, "AAHfakeBotTokenXyz", "123456789", TELEGRAM_CHAT_ID],
    ),
    (
        "pushover",
        f"pover://{PUSHOVER_USER_PLACEHOLDER}@{PUSHOVER_APP_PLACEHOLDER}",
        "pover://***",
        [PUSHOVER_USER_PLACEHOLDER, PUSHOVER_APP_PLACEHOLDER],
    ),
    (
        "slack",
        "slack://T00000000/B00000000/XXXXXXXXXXXXXXXX/#alerts",
        "slack://***",
        ["T00000000", "B00000000", "XXXXXXXXXXXXXXXX"],
    ),
    (
        "discord",
        "discord://123456789012345678/long_discord_webhook_token",
        "discord://***",
        ["123456789012345678", "long_discord_webhook_token"],
    ),
    (
        "gotify",
        "gotify://gotify.example.com/gotify_app_token",
        "gotify://gotify.example.com",
        ["gotify_app_token"],
    ),
    (
        "email",
        "mailto://alerts%40example.com:smtp_password@smtp.example.com:587?to=ops%40example.com",
        "mailto://smtp.example.com",
        ["alerts@example.com", "smtp_password", "ops@example.com", ":587"],
    ),
]


def _assert_holds_none(text: str, secrets: list[str]) -> None:
    for secret in secrets:
        for form in (secret, quote(secret, safe=""), secret.lower()):
            assert form not in text, f"{form!r} is in {text!r}"
            assert form.lower() not in text.lower(), f"{form!r} is in {text!r}"


@pytest.mark.parametrize(
    ("target", "masked", "secrets"),
    [case[1:] for case in QUICK_SETUP],
    ids=[case[0] for case in QUICK_SETUP],
)
def test_a_quick_setup_address_shows_no_secret(
    target: str, masked: str, secrets: list[str]
) -> None:
    shown = channel_service.mask_target_url(target)

    assert shown == masked
    _assert_holds_none(shown, secrets)


@pytest.mark.parametrize(
    ("target", "masked"),
    [
        # A channel saved before ntfy was removed still lists, its host (perhaps its topic) hidden.
        ("ntfy://secret-topic", "ntfy://***"),
        ("ntfys://ntfy.example.com/balance-alerts", "ntfys://***"),
        ("pbul://accesstoken123", "pbul://***"),
        ("pushover://userkey@apptoken", "pushover://***"),
        ("https://discord.com/api/webhooks/123/webhook_token", "https://***"),
        # Userinfo, port, path, query and fragment never show, not even for one's own server.
        ("json://user:pass@hooks.example.com/path?token=abc", "json://hooks.example.com"),
        ("gotify://gotify.example.com:8443/app_token#frag", "gotify://gotify.example.com"),
        ("apprise://", "apprise://***"),
        ("json://user:pass@/hook", "json://***"),
        ("no-scheme-at-all", "target://***"),
    ],
)
def test_only_a_self_run_server_shows_its_host(target: str, masked: str) -> None:
    assert channel_service.mask_target_url(target) == masked


@pytest.mark.parametrize(
    "scheme",
    [
        "gotify", "gotifys", "mailto", "mailtos", "json", "jsons", "xml", "xmls",
        "form", "forms", "apprise", "apprises",
    ],
)
def test_each_self_run_scheme_shows_its_host_alone(scheme: str) -> None:
    target = f"{scheme}://user:pw@server.example.com:8443/topic?token=abc#frag"

    assert channel_service.mask_target_url(target) == f"{scheme}://server.example.com"


async def test_the_channel_list_carries_no_token(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    # Written straight to the table, as a stored channel: a POST would resolve the host names.
    for name, target, _masked, _secrets in QUICK_SETUP:
        db_session.add(
            NotificationChannel(
                name=name,
                channel_type="apprise",
                target_encrypted=channel_service.encrypt_channel_target(target),
                triggers="daily_alerts",
                is_active=True,
            )
        )
    await db_session.commit()

    response = await client.get(CHANNELS)

    assert response.status_code == 200, response.text
    _assert_holds_none(
        response.text, [TELEGRAM_BOT_TOKEN, "AAHfakeBotTokenXyz", PUSHOVER_APP_PLACEHOLDER]
    )
    shown = {row["name"]: row["target_masked"] for row in response.json()}
    assert shown == {name: masked for name, _target, masked, _secrets in QUICK_SETUP}


async def test_an_address_urlparse_refuses_is_shown_as_invalid(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    db_session.add(
        NotificationChannel(
            name="broken",
            channel_type="apprise",
            target_encrypted=channel_service.encrypt_channel_target("json://[secret-host/hook"),
            triggers="daily_alerts",
            is_active=True,
        )
    )
    await db_session.commit()

    response = await client.get(CHANNELS)

    assert response.status_code == 200, response.text
    assert [row["target_masked"] for row in response.json()] == ["invalid://***"]
    assert "secret-host" not in response.text
