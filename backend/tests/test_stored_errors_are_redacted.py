"""Every stored ``last_error`` goes through the redactor, and two INFO lines lose their figures (#1616).

``last_error`` was written from ``str(exc)`` and read back by the API and the settings screens; the
blocks that wrote it redacted only the HTTP reply. A wallet's error also carried the Etherscan key
and the full address, which httpx puts in its error text. Log lines are read as their call sites
wrote them: the root handlers' filter rewrites the record in place, and would hide the difference.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.auth import AuthUser
from app.models.crypto_wallet import CryptoWallet
from app.models.exchange_rate import ExchangeRate
from app.models.notification_channel import NotificationChannel
from app.models.report_template import ReportSubscription
from app.services import notification_channels as channel_service
from app.services import report_subscriptions as subscription_service
from app.services.crypto_service import sync_wallet
from tests.test_report_subscriptions import _open_api_without_auth, _template_for

_IBAN = "NL91ABNA0417164300"
# What a delivery or a render error can carry: an account number and a counterparty's name.
_LEAKY = f"refused for iban={_IBAN} counterparty_name=Jane Doe"
_ADDRESS = "0xAbCd1234abcd1234abcd1234abcd1234abcd1234"


def _assert_redacted(stored: str | None) -> None:
    assert stored is not None
    assert _IBAN not in stored and "Jane Doe" not in stored
    assert "[IBAN_REDACTED]" in stored and "[NAME_REDACTED]" in stored


@contextmanager
def _as_written(logger_name: str) -> Iterator[list[str]]:
    """The messages a logger's call sites wrote, taken before the root handlers' filter runs."""
    messages: list[str] = []

    class _Keep(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            messages.append(record.getMessage())

    logger = logging.getLogger(logger_name)
    keep = _Keep(logging.DEBUG)
    saved_level = logger.level
    logger.addHandler(keep)
    logger.setLevel(logging.INFO)
    try:
        yield messages
    finally:
        logger.removeHandler(keep)
        logger.setLevel(saved_level)


def _wallet(**fields: object) -> CryptoWallet:
    values: dict[str, object] = {
        "id": "cw_redaction_1616",
        "label": "Savings of Jane",
        "blockchain": "BTC",
        "address": "1A1zP1eP5QGefi2DMPTfTL5SLmv7Divfna",
        "balance_native": 0.0,
        "balance_eur": 0.0,
        "is_active": True,
        "created_at": datetime(2026, 9, 1),
        "updated_at": datetime(2026, 9, 1),
    }
    values.update(fields)
    return CryptoWallet(**values)


def _http_client(*, response: object = None, error: Exception | None = None) -> AsyncMock:
    client = AsyncMock()
    client.__aenter__.return_value = client
    client.get = AsyncMock(return_value=response, side_effect=error)
    return client


async def test_a_wallet_error_keeps_neither_the_api_key_nor_the_address(
    db_session: AsyncSession,
) -> None:
    wallet = _wallet(blockchain="ETH", address=_ADDRESS)
    db_session.add(wallet)
    await db_session.flush()
    httpx_text = (
        "Client error '403 Forbidden' for url 'https://api.etherscan.io/api?module=account"
        f"&action=balance&address={_ADDRESS}&tag=latest&apikey=PROBEKEY123'"
    )

    with (
        patch(
            "app.services.crypto_service.httpx.AsyncClient",
            return_value=_http_client(error=Exception(httpx_text)),
        ),
        patch(
            "app.services.crypto_service.refresh_crypto_rates",
            new_callable=AsyncMock,
            return_value={},
        ),
        _as_written("app.services.crypto_service") as logged,
    ):
        await sync_wallet(wallet, db_session)

    stored = wallet.last_error
    assert stored is not None
    assert "403 Forbidden" in stored, "the diagnosis stays readable"
    assert "PROBEKEY123" not in stored
    assert _ADDRESS not in stored and _ADDRESS[:10] in stored
    assert logged, "the failure is logged"
    assert not any("PROBEKEY123" in line or _ADDRESS in line for line in logged)


async def test_a_wallet_sync_logs_neither_its_label_nor_its_balance(db_session: AsyncSession) -> None:
    db_session.add(ExchangeRate(currency="BTC", rate=60_000.0, source="coingecko"))
    wallet = _wallet()
    db_session.add(wallet)
    await db_session.flush()
    response = Mock()
    response.json.return_value = {"chain_stats": {"funded_txo_sum": 150_000_000, "spent_txo_sum": 0}}
    response.raise_for_status = Mock()

    with (
        patch(
            "app.services.crypto_service.httpx.AsyncClient",
            return_value=_http_client(response=response),
        ),
        patch(
            "app.services.crypto_service.refresh_crypto_rates",
            new_callable=AsyncMock,
            return_value={},
        ),
        _as_written("app.services.crypto_service") as logged,
    ):
        await sync_wallet(wallet, db_session)

    assert wallet.balance_eur == pytest.approx(90_000.0)
    assert any(line.startswith("Crypto sync OK") for line in logged)
    assert not any("Savings of Jane" in line for line in logged)
    assert not any("90000" in line or "1.50000000" in line for line in logged)


async def _new_channel(client: AsyncClient) -> int:
    created = await client.post(
        "/api/v1/notifications/channels",
        json={
            "name": "Ops room",
            "target_url": "discord://webhook_id/webhook_token",
            "triggers": channel_service.TRIGGER_SYNC_ERROR,
        },
    )
    assert created.status_code == 201, created.text
    return int(created.json()["id"])


async def test_a_channel_test_stores_its_error_redacted(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    channel_id = await _new_channel(client)

    async def _failing_send(_channel: NotificationChannel) -> None:
        raise RuntimeError(_LEAKY)

    monkeypatch.setattr(channel_service, "send_test_notification", _failing_send)

    response = await client.post(f"/api/v1/notifications/channels/{channel_id}/test")

    assert response.status_code == 502
    channel = await db_session.get(NotificationChannel, channel_id)
    assert channel is not None
    _assert_redacted(channel.last_error)


async def test_a_failed_channel_send_stores_its_error_redacted(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    channel_id = await _new_channel(client)

    def _refusing(target_url: str, *, title: str, body: str, url: str | None = None) -> None:
        raise RuntimeError(_LEAKY)

    monkeypatch.setattr(channel_service, "_send_to_apprise_url", _refusing)

    sent = await channel_service.dispatch_apprise_notification(
        db_session, trigger=channel_service.TRIGGER_SYNC_ERROR, title="Sync failed", body="…"
    )

    assert sent == 0
    channel = await db_session.get(NotificationChannel, channel_id)
    assert channel is not None
    _assert_redacted(channel.last_error)


async def test_a_failed_test_send_stores_its_error_redacted(
    client: AsyncClient, db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    await _open_api_without_auth(monkeypatch)
    db_session.add(AuthUser(username="redaction_report_owner", password_hash="dummy_hash"))
    await db_session.flush()
    owner_id = (await db_session.execute(select(AuthUser.id))).scalars().first()
    assert owner_id is not None
    await _template_for(db_session, "tpl_redaction", owner_id)
    created = await client.post(
        "/api/v1/reports/subscriptions",
        json={
            "name": "Monthly digest",
            "recipient_email": "digest@example.com",
            "template_id": "tpl_redaction",
            "day_of_month": 1,
        },
    )
    assert created.status_code == 201, created.text
    subscription_id = created.json()["id"]

    async def _failing_dispatch(**_kwargs: object) -> None:
        raise RuntimeError(_LEAKY)

    monkeypatch.setattr(
        "app.api.v1.endpoints.reports.report_subscription_service.dispatch_subscription_once",
        _failing_dispatch,
    )

    response = await client.post(f"/api/v1/reports/subscriptions/{subscription_id}/test")

    assert response.status_code == 502
    row = await db_session.get(ReportSubscription, subscription_id)
    assert row is not None
    _assert_redacted(row.last_error)


async def test_the_dispatcher_stores_both_kinds_of_failure_redacted(
    db_session: AsyncSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    owner = AuthUser(username="redaction_dispatch_owner", password_hash="dummy_hash")
    db_session.add(owner)
    await db_session.flush()
    await _template_for(db_session, "tpl_redaction_due", owner.id)
    for subscription_id, day in (("rpt_sub_render_failed", 10), ("rpt_sub_nobody_got_it", 12)):
        db_session.add(
            ReportSubscription(
                id=subscription_id,
                user_id=owner.id,
                name=subscription_id,
                recipient_email="digest@example.com",
                report_format="pdf",
                template_id="tpl_redaction_due",
                locale="nl",
                day_of_month=day,
                is_active=True,
            )
        )
    await db_session.commit()

    async def _failing_dispatch(**kwargs: object) -> None:
        subscription = kwargs["subscription"]
        assert isinstance(subscription, ReportSubscription)
        if subscription.id == "rpt_sub_nobody_got_it":
            raise subscription_service.ReportDispatchFailed(_LEAKY)
        raise RuntimeError(_LEAKY)

    monkeypatch.setattr(subscription_service, "dispatch_subscription_once", _failing_dispatch)

    stats = await subscription_service.dispatch_due_report_subscriptions(
        db_session, run_date=date(2026, 6, 20)
    )

    assert stats["failed"] == 2
    for subscription_id in ("rpt_sub_render_failed", "rpt_sub_nobody_got_it"):
        row = await db_session.get(ReportSubscription, subscription_id)
        assert row is not None
        _assert_redacted(row.last_error)


async def test_the_month_close_logs_its_count_and_not_its_money(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    # `db_session` empties the database first: an open envelope a test before this one left in an
    # older month sends the close to the catch-up, and it logs no count (the mutation run's order).
    from app.main import _scheduled_envelope_close
    from app.services import budget_envelopes

    async def _closed_two(_session: object, *, month_key: str, carry_deficit: bool) -> SimpleNamespace:
        return SimpleNamespace(closed_count=2, rolled_over_total=1234.56)

    monkeypatch.setattr(budget_envelopes, "close_month", _closed_two)
    with _as_written("app.main") as logged:
        await _scheduled_envelope_close()

    closing = [line for line in logged if line.startswith("Envelope auto-close")]
    assert closing and "closed=2" in closing[0]
    assert not any("1234.56" in line for line in logged)
