from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.services.settings_store import (
    DB_MANAGED_KEYS,
    set_setting_override,
)


@pytest.mark.asyncio
async def test_db_override_beats_env_and_coerces(db_session: AsyncSession) -> None:
    assert get_settings().LOW_BALANCE_THRESHOLD == 0.0  # default

    await set_setting_override(db_session, "LOW_BALANCE_THRESHOLD", "150.5")
    assert get_settings().LOW_BALANCE_THRESHOLD == 150.5  # float coercion + override wins

    await set_setting_override(db_session, "FX_AUTO_REFRESH", "true")
    assert get_settings().FX_AUTO_REFRESH is True  # bool coercion

    await set_setting_override(db_session, "SYNC_INTERVAL_HOURS", "9")
    assert get_settings().SYNC_INTERVAL_HOURS == 9  # int coercion


@pytest.mark.asyncio
async def test_set_persists_and_updates_existing(db_session: AsyncSession) -> None:
    await set_setting_override(db_session, "SALARY_DAY", "20")
    assert get_settings().SALARY_DAY == 20
    await set_setting_override(db_session, "SALARY_DAY", "28")  # upsert
    assert get_settings().SALARY_DAY == 28


@pytest.mark.asyncio
async def test_rejects_non_managed_key(db_session: AsyncSession) -> None:
    assert "SECRET_KEY" not in DB_MANAGED_KEYS
    with pytest.raises(ValueError):
        await set_setting_override(db_session, "SECRET_KEY", "anything")


@pytest.mark.asyncio
async def test_invalid_override_falls_back_to_env(db_session: AsyncSession) -> None:
    # A value that fails the field validator (SALARY_DAY 1..31) must not crash the
    # app: get_settings() falls back to the .env/default value.
    await set_setting_override(db_session, "SALARY_DAY", "99")
    assert get_settings().SALARY_DAY == 25  # default, override ignored
