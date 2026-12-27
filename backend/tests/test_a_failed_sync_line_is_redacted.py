"""A sync that fails writes its error to the activity log through the redaction filter (#1983).

The button's round (`endpoints/sync.py:_run_sync`, three branches) and the scheduled one
(`main.py:_scheduled_sync`) stored `str(exc)[:200]` as the row's sentence, and `GET /activity`
shows it. A database error's text carries the statement's bound parameters, an amount and a name
among them; another error can quote an IBAN. The log's own rule is "an error's sentence, never an
amount, never a counterparty", and its sibling, the retrain's error, has been redacted since #1616.
The whole exception still reaches the server log, which has its own redaction filter.
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable

import pytest
from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.activity_event import ActivityEvent
from app.schemas.dashboard import SyncStatus
from app.services import sync_service
from app.services.enable_banking import EnableBankingError

pytestmark = pytest.mark.asyncio

IBAN = "NL91ABNA0417164300"


def _raising(exc: Exception) -> Callable[..., Awaitable[SyncStatus]]:
    async def _sync(session: AsyncSession, **_: object) -> SyncStatus:
        raise exc

    return _sync


async def _errors(db: AsyncSession) -> list[str]:
    rows = (await db.execute(select(ActivityEvent).order_by(ActivityEvent.id))).scalars().all()
    assert all(row.event == "sync.failed" and row.failed for row in rows)
    return [str(row.detail_json["error"]) for row in rows]


async def test_the_button_round_writes_each_error_redacted(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One error per branch: the provider's, the database's and any other."""
    from app.api.v1.endpoints import sync as sync_endpoint

    for exc in (
        EnableBankingError(f"EB API 400: {{'iban': '{IBAN}'}}", status_code=400),
        OperationalError(
            "INSERT INTO transactions (amount, counterparty_name) VALUES (?, ?)",
            (-54.2, "Albert Heijn"),
            Exception("database is locked"),
        ),
        RuntimeError(f"no account for {IBAN}"),
    ):
        monkeypatch.setattr(sync_service, "sync_all_accounts", _raising(exc))
        await sync_endpoint._run_sync()

    provider, database, other = await _errors(db_session)
    for error in (provider, database, other):
        assert IBAN not in error and "Albert Heijn" not in error and "54.2" not in error, error
    assert provider.startswith("EB API 400:")
    assert "database is locked" in database, "the error's sentence stays"
    assert other == "no account for [IBAN_REDACTED]"


async def test_the_scheduled_round_writes_its_error_redacted(
    db_session: AsyncSession, own_session: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    import app.main as main_module

    monkeypatch.setattr(sync_service, "sync_all_accounts", _raising(RuntimeError(f"no account for {IBAN}")))
    await main_module._scheduled_sync()

    assert await _errors(db_session) == ["no account for [IBAN_REDACTED]"]
