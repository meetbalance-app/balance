from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class AssistantConversation(Base):
    """A persisted copilot conversation (F1). Single user, but many conversations."""

    __tablename__ = "assistant_conversations"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    title: Mapped[str | None] = mapped_column(
        String(200), nullable=True, doc="Short title, derived from the first user message."
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    def __repr__(self) -> str:
        return f"<AssistantConversation id={self.id!r} title={self.title!r}>"


class AssistantMessage(Base):
    """One persisted message in a conversation."""

    __tablename__ = "assistant_messages"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    conversation_id: Mapped[str] = mapped_column(
        String,
        ForeignKey("assistant_conversations.id", ondelete="CASCADE"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False, doc="'user' or 'assistant'.")
    content: Mapped[str] = mapped_column(Text, nullable=False, default="")
    source: Mapped[str | None] = mapped_column(
        String(16), nullable=True, doc="For assistant messages: 'local' or 'llm'."
    )
    actions: Mapped[list | None] = mapped_column(
        JSON, nullable=True, doc="Proposed actions attached to an assistant message."
    )
    answer: Mapped[dict | None] = mapped_column(
        JSON, nullable=True, doc="Structured local answer attached to an assistant message."
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    __table_args__ = (
        Index("ix_assistant_messages_conversation", "conversation_id", "created_at"),
    )

    def __repr__(self) -> str:
        return f"<AssistantMessage id={self.id!r} role={self.role!r}>"


class AssistantMemory(Base):
    """A durable fact/preference the copilot remembers about the user (consent-based)."""

    __tablename__ = "assistant_memory"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    content: Mapped[str] = mapped_column(String(500), nullable=False, doc="The remembered fact.")
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)

    def __repr__(self) -> str:
        return f"<AssistantMemory id={self.id!r} content={self.content!r}>"
