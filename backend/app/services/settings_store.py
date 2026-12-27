"""DB-backed settings overlay store.

User-managed preferences live in the ``app_settings`` table instead of ``.env``,
so ``.env`` is reserved for secrets + bootstrap. This module loads those rows as
an override layer over the ``.env``-derived ``Settings`` (see config.py). Values
are stored as strings and coerced by Pydantic when the ``Settings`` object is
rebuilt; an invalid value is ignored on its own (that key falls back to ``.env``).
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import apply_db_overrides, fixed_by_hosting_side, get_settings
from app.models.app_setting import AppSetting

# Config keys whose value is managed from the dashboard and stored in the DB
# instead of ``.env``. Everything NOT listed here (secrets like API keys/SMTP
# password, and bootstrap such as SECRET_KEY/DATABASE_URL/ENVIRONMENT/CORS) stays
# in ``.env``. SYNC_INTERVAL_HOURS and INSTALLATION_TIMEZONE, the two keys here that shape a
# scheduler trigger, reach the running jobs through ``reschedule_sync_job`` and
# ``reschedule_to_installation_zone`` and a restart through the start's read of
# ``get_settings()`` after this layer loads (#1630, #1799).
DB_MANAGED_KEYS: frozenset[str] = frozenset(
    {
        "SYNC_INTERVAL_HOURS",
        "INSTALLATION_COUNTRY",
        "INSTALLATION_TIMEZONE",
        "TRANSACTION_HISTORY_MODE",
        "TRANSACTION_HISTORY_DAYS",
        "TRANSACTION_SYNC_OVERLAP_DAYS",
        "TRANSFER_MATCH_WINDOW_DAYS",
        "SALARY_CYCLE_ENABLED",
        "SALARY_DAY_AUTO",
        "SALARY_DAY",
        "SALARY_DETECT_WINDOW_DAYS",
        "FORECAST_INCOME_CATEGORY_IDS",
        "FORECAST_INCOME_AUTO",
        "LOW_BALANCE_THRESHOLD",
        "LOW_BALANCE_AUTO",
        "FX_AUTO_REFRESH",
        "ML_AUTO_RETRAIN",
        "CATEGORY_PROPOSALS_ENABLED",
        "ALERT_EMAIL_ENABLED",
        "ALERT_EMAIL_TO",
        "SMTP_HOST",
        "SMTP_PORT",
        "SMTP_USER",
        "SMTP_FROM",
        "ASSISTANT_PROVIDER",
        "ASSISTANT_OLLAMA_URL",
        "ASSISTANT_MODEL",
        "ASSISTANT_SHARE_TRANSACTIONS",
        "ASSISTANT_INSIGHTS",
    }
)


class FixedSettingRefused(PermissionError):
    """A save of a setting the hosting side fixes (#2331); the app answers it with 403."""

    def __init__(self, keys: list[str]) -> None:
        self.keys = keys
        super().__init__(
            f"{', '.join(keys)} is set by the hosting side and cannot be changed here."
        )


async def load_settings_overrides(db: AsyncSession) -> None:
    """Load all DB-managed settings and apply them as the override layer."""
    rows = (await db.execute(select(AppSetting.key, AppSetting.value))).all()
    overrides = {k: v for k, v in rows if k in DB_MANAGED_KEYS}
    apply_db_overrides(overrides)


async def set_setting_overrides(db: AsyncSession, values: dict[str, str]) -> None:
    """Persist several DB-managed settings (upsert) and refresh the layer once."""
    for key in values:
        if key not in DB_MANAGED_KEYS:
            raise ValueError(f"{key} is not a DB-managed setting")
    # Before any write: a refused save leaves every row as it was.
    fixed = sorted(fixed_by_hosting_side(get_settings()) & values.keys())
    if fixed:
        raise FixedSettingRefused(fixed)
    for key, value in values.items():
        existing = await db.get(AppSetting, key)
        if existing is not None:
            existing.value = value
        else:
            db.add(AppSetting(key=key, value=value))
    await db.commit()
    await load_settings_overrides(db)


async def set_setting_override(db: AsyncSession, key: str, value: str) -> None:
    """Persist one DB-managed setting and refresh the override layer."""
    await set_setting_overrides(db, {key: value})
