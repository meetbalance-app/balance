"""Persistence for the copilot: conversations, messages and durable memory (F1)."""
from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.sql_functions import unicode_fold
from app.core.timezone import now_utc
from app.models.assistant import (
    AssistantConversation,
    AssistantMemory,
    AssistantMessage,
)


def _now():
    # Naive UTC, the convention of every stamp column (#1799). Rows from before it hold the local
    # wall time; they sort up to two hours late among the new ones and are pruned that much later.
    return now_utc()


async def persist_turn(
    db: AsyncSession,
    *,
    conversation_id: str | None,
    user_text: str,
    assistant_content: str | None,
    source: str,
    actions: list[dict],
    answer: dict | None,
) -> str:
    """Append the new user message + assistant reply to a conversation.

    Creates the conversation when ``conversation_id`` is missing/unknown. Returns the
    conversation id so the client can keep appending to the same thread.
    """
    now = _now()
    conv = None
    if conversation_id:
        conv = await db.get(AssistantConversation, conversation_id)
    if conv is None:
        conv = AssistantConversation(
            id=f"cnv_{uuid.uuid4().hex[:16]}",
            title=(user_text or "").strip()[:80] or None,
            created_at=now,
            updated_at=now,
        )
        db.add(conv)
    else:
        conv.updated_at = now
        if not conv.title and user_text.strip():
            conv.title = user_text.strip()[:80]

    db.add(
        AssistantMessage(
            id=f"msg_{uuid.uuid4().hex[:16]}",
            conversation_id=conv.id,
            role="user",
            content=user_text,
            created_at=now,
        )
    )
    db.add(
        AssistantMessage(
            id=f"msg_{uuid.uuid4().hex[:16]}",
            conversation_id=conv.id,
            role="assistant",
            content=assistant_content or "",
            source=source,
            actions=actions or None,
            answer=answer,
            # 1µs after the user message so the pair always orders user → assistant,
            # even when both are written within the same wall-clock microsecond.
            created_at=now + timedelta(microseconds=1),
        )
    )
    await db.commit()
    return conv.id


async def list_conversations(db: AsyncSession, *, limit: int = 30) -> list[AssistantConversation]:
    rows = (
        await db.execute(
            select(AssistantConversation)
            .order_by(AssistantConversation.updated_at.desc())
            .limit(limit)
        )
    ).scalars().all()
    return list(rows)


async def get_messages(db: AsyncSession, conversation_id: str) -> list[AssistantMessage]:
    rows = (
        await db.execute(
            select(AssistantMessage)
            .where(AssistantMessage.conversation_id == conversation_id)
            .order_by(AssistantMessage.created_at, AssistantMessage.id)
        )
    ).scalars().all()
    return list(rows)


async def delete_conversation(db: AsyncSession, conversation_id: str) -> bool:
    conv = await db.get(AssistantConversation, conversation_id)
    if conv is None:
        return False
    await db.execute(
        delete(AssistantMessage).where(AssistantMessage.conversation_id == conversation_id)
    )
    await db.delete(conv)
    await db.commit()
    return True


async def list_memory(db: AsyncSession) -> list[AssistantMemory]:
    rows = (
        await db.execute(select(AssistantMemory).order_by(AssistantMemory.created_at))
    ).scalars().all()
    return list(rows)


async def add_memory(db: AsyncSession, content: str) -> AssistantMemory:
    content = content.strip()[:500]
    # A duplicate in any case (#2149) returns the oldest, so "remember X" twice is harmless.
    existing = (
        await db.execute(
            select(AssistantMemory)
            .where(func.unicode_lower(AssistantMemory.content) == unicode_fold(content))
            .order_by(AssistantMemory.created_at)
            .limit(1)
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    mem = AssistantMemory(id=f"mem_{uuid.uuid4().hex[:16]}", content=content, created_at=_now())
    db.add(mem)
    await db.commit()
    await db.refresh(mem)
    return mem


async def delete_memory(db: AsyncSession, memory_id: str) -> bool:
    mem = await db.get(AssistantMemory, memory_id)
    if mem is None:
        return False
    await db.delete(mem)
    await db.commit()
    return True


async def update_memory(db: AsyncSession, memory_id: str, content: str) -> AssistantMemory | None:
    mem = await db.get(AssistantMemory, memory_id)
    if mem is None:
        return None
    mem.content = content.strip()[:500]
    await db.commit()
    await db.refresh(mem)
    return mem


async def memory_block(db: AsyncSession) -> str:
    """A short grounding block of remembered facts for the system prompt, or ''."""
    rows = await list_memory(db)
    if not rows:
        return ""
    lines = "\n".join(f"- {m.content}" for m in rows[:30])
    return (
        "Things to remember about this user (use them to personalise answers, "
        f"do not repeat them verbatim unless relevant):\n{lines}\n"
    )
