from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from sqlalchemy import Boolean, Float, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin
from app.models.money_minor_triggers import minor_twin

if TYPE_CHECKING:
    from app.models.category import Category

# Valid fields a rule pattern can match against
MatchField = Literal["description", "counterparty_name", "counterparty_iban"]


class Rule(Base, TimestampMixin):
    """
    A regex-based categorization rule.

    Rules are evaluated in descending priority order. The first rule
    whose `pattern` matches the specified `match_field` of a transaction
    wins, and its `category_id` is applied to that transaction.

    Transactions with `is_manual_override=True` are never touched by rules.
    """

    __tablename__ = "rules"

    id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=True,
    )
    pattern: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
        doc="Python-compatible regex pattern, applied case-insensitively.",
    )
    match_field: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        default="description",
        doc="Transaction field to match against: description | counterparty_name | counterparty_iban.",
    )
    category_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("categories.id", ondelete="SET NULL"),
        nullable=True,
        doc="Category to assign when this rule matches.",
    )
    priority: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        doc="Higher priority rules are evaluated first. Ties broken by id ASC.",
    )
    amount_min: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
        doc="Optional lower bound (inclusive) on transaction amount. Negative values for expenses.",
    )
    amount_min_minor: Mapped[int | None] = minor_twin(
        "`amount_min` in whole minor units of the base currency (#1847); written by triggers "
        "(the migration's, or `money_minor_triggers`' after a `create_all`) and read back after "
        "every flush (#1849); no money path reads it yet."
    )
    amount_max: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
        doc="Optional upper bound (inclusive) on transaction amount. Negative values for expenses.",
    )
    amount_max_minor: Mapped[int | None] = minor_twin(
        "`amount_max` in whole minor units of the base currency (#1847); written by triggers "
        "(the migration's, or `money_minor_triggers`' after a `create_all`) and read back after "
        "every flush (#1849); no money path reads it yet."
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        doc="Inactive rules are skipped during categorization.",
    )

    category: Mapped[Category | None] = relationship(
        "Category",
        back_populates="rules",
        lazy="joined",
    )

    def __repr__(self) -> str:
        return (
            f"<Rule id={self.id!r} pattern={self.pattern!r} "
            f"priority={self.priority!r} active={self.is_active!r}>"
        )
