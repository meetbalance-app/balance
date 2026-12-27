from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, Index, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class FoundingSurvey(Base):
    """Anonymous willingness-to-pay data point from the founding survey (its form went with the founding checkout, #2604).

    Deliberately holds no PII: just the guessed fair yearly price (EUR), the locale
    the question was shown in, and when it was submitted. It is never linked to a
    payment, email, or IP address.
    """

    __tablename__ = "founding_surveys"
    # ON EVERY REAL DATABASE SINCE ITS MIGRATION, AND IN NO TEST DATABASE (#666): the suite
    # builds its schema from these models, so an index only a migration created was invisible here.
    __table_args__ = (
        Index("ix_founding_surveys_created_at", "created_at"),
    )


    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    amount: Mapped[int] = mapped_column(Integer, nullable=False)
    locale: Mapped[str] = mapped_column(String(8), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
    )
