from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """
    Declarative base for all SQLAlchemy ORM models.

    All models inherit from this class, ensuring they share
    a common MetaData registry used by Alembic for migrations.
    """

    pass


class TimestampMixin:
    """
    Mixin that adds `created_at` and `updated_at` audit columns.

    `updated_at` is automatically refreshed on every UPDATE via
    SQLAlchemy's `onupdate` hook. No trigger required.
    """

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        nullable=False,
        doc="UTC timestamp when this record was first created.",
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
        doc="UTC timestamp of the last update to this record.",
    )
