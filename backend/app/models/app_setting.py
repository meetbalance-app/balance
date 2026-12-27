from __future__ import annotations

from sqlalchemy import Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base

# Not a setting: the newest migration with an `upgrade_floor` the database went through (#1953).
NEWEST_CONTRACTION_KEY = "schema.newest_contraction"


class AppSetting(Base):
    """Database-backed application setting (one row per config key).

    User-managed preferences live here instead of in ``.env``, so ``.env`` is
    reserved for secrets + bootstrap. Loaded as an override layer over the
    ``.env``-derived ``Settings`` at startup and on every change
    (see ``app/services/settings_store.py``); values are stored as strings and
    coerced by Pydantic when the ``Settings`` object is rebuilt.
    """

    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(primary_key=True)
    # TEXT because every existing database holds it (#666); the migration decides that, not the model.
    value: Mapped[str] = mapped_column(Text, nullable=False)
