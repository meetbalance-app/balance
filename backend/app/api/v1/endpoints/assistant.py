"""Natural-language financial assistant endpoints (F1)."""
from __future__ import annotations

import asyncio
import json
import time
from collections import deque
from collections.abc import AsyncIterator
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi import status as http_status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.demo import block_in_demo
from app.api.deps import get_db as get_real_db
from app.api.deps import get_overlay_db as get_db
from app.core.client_ip import network_key, resolve_client_ip
from app.core.config import get_settings
from app.core.timezone import today_local
from app.models.assistant import AssistantConversation
from app.schemas.assistant import (
    AssistantActRequest,
    AssistantActResponse,
    AssistantAnswer,
    AssistantAskRequest,
    AssistantChatRequest,
    AssistantChatResponse,
    AssistantConversationDetail,
    AssistantConversationSummary,
    AssistantDigest,
    AssistantInsightWhy,
    AssistantInsightWhyRequest,
    AssistantMemoryCreate,
    AssistantMemoryItem,
    AssistantMessageRead,
    AssistantModelsRequest,
    AssistantModelsResponse,
    AssistantStatus,
    AssistantSuggestion,
    AssistantTestResult,
    ProposedAction,
)
from app.services import (
    assistant,
    assistant_agent,
    assistant_store,
    copilot_digest,
    insight_why,
    llm_providers,
    outbound_destination,
)
from app.services.llm_providers import ALL_PROVIDERS, DEFAULT_MODELS

router = APIRouter()


def _last_user_text(messages: list[dict]) -> str:
    return next((str(m["content"]) for m in reversed(messages) if m.get("role") == "user"), "")


# Per-client sliding window (an IPv6 /48 is one client, #2835) + a global per-day cap on
# cloud-backed calls. In-memory, like the sync/login limiters: sufficient for this single-instance
# deployment.
# State is module-level; tests reset it via the autouse fixture in conftest.
_chat_rate_history: dict[str, deque[float]] = {}
_daily_date: date | None = None
_daily_count: int = 0


def _check_chat_rate(client_ip: str) -> bool:
    """Sliding-window per-client rate check (60s). True when the call is allowed."""
    limit = get_settings().ASSISTANT_RATE_LIMIT_PER_MINUTE
    if limit <= 0:
        return True
    now = time.monotonic()
    cutoff = now - 60.0
    for ip in [ip for ip, h in _chat_rate_history.items() if not h or h[-1] < cutoff]:
        if ip != client_ip:
            del _chat_rate_history[ip]
    history = _chat_rate_history.setdefault(client_ip, deque())
    while history and history[0] < cutoff:
        history.popleft()
    if len(history) >= limit:
        return False
    history.append(now)
    return True


def _check_daily_cap() -> bool:
    """Consume one unit of the per-day cloud-call budget. True when allowed.
    Resets at midnight in the installation's timezone; counts only when a cloud provider is active."""
    global _daily_date, _daily_count
    cap = get_settings().ASSISTANT_DAILY_CALL_CAP
    if cap <= 0:
        return True
    today = today_local()
    if _daily_date != today:
        _daily_date = today
        _daily_count = 0
    if _daily_count >= cap:
        return False
    _daily_count += 1
    return True


def _enforce_chat_limits(request: Request) -> None:
    """Rate-limit every call; additionally consume the daily budget when a cloud
    provider is configured. The daily unit is consumed per accepted request (before
    the answer path is chosen), so a request that a cloud provider is set for counts
    even when the local engine ends up answering it."""
    # An IPv6 client by its /48, an IPv4 one by its address (#2835).
    if not _check_chat_rate(network_key(resolve_client_ip(request), ipv4_bits=32)):
        limit = get_settings().ASSISTANT_RATE_LIMIT_PER_MINUTE
        raise HTTPException(
            status_code=http_status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many requests. Max {limit} per minute.",
            headers={"Retry-After": "60"},
        )
    # The daily cap controls cloud cost; on-box Ollama is free, so it is never capped.
    cfg = llm_providers.active_config()
    is_cloud = cfg is not None and cfg[0] != "ollama"
    if is_cloud and not _check_daily_cap():
        cap = get_settings().ASSISTANT_DAILY_CALL_CAP
        raise HTTPException(
            status_code=http_status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Daily assistant limit reached ({cap}). Try again tomorrow.",
            headers={"Retry-After": "3600"},
        )


@router.post(
    "/ask",
    response_model=AssistantAnswer,
    summary="Ask the assistant",
    description=(
        "Answer a natural-language question about the user's finances. The question is "
        "resolved into a structured query and computed locally; an optional cloud-LLM is "
        "used only to parse free text, never to read financial data."
    ),
)
async def ask(
    payload: AssistantAskRequest, request: Request, db: AsyncSession = Depends(get_db)
) -> AssistantAnswer:
    """Resolve and answer a free-text finance question from the user's own data."""
    _enforce_chat_limits(request)
    return await assistant.answer_question(db, payload.question, locale=payload.locale)


@router.post(
    "/chat",
    response_model=AssistantChatResponse,
    summary="Chat with the copilot",
    description=(
        "Multi-turn agentic conversation. With a cloud-LLM configured the copilot runs "
        "queries over your data and may propose actions to confirm; otherwise it answers "
        "locally with a structured result. Read-only for the database in this call."
    ),
)
async def chat(
    payload: AssistantChatRequest, request: Request, db: AsyncSession = Depends(get_db)
) -> AssistantChatResponse:
    _enforce_chat_limits(request)
    messages = [m.model_dump() for m in payload.messages]
    result = await assistant_agent.run_agent(db, messages, payload.locale)
    conversation_id = await assistant_store.persist_turn(
        db,
        conversation_id=payload.conversation_id,
        user_text=_last_user_text(messages),
        assistant_content=result.reply,
        source=result.source,
        actions=result.actions,
        answer=result.answer,
    )
    return AssistantChatResponse(
        source=result.source,
        reply=result.reply,
        answer=AssistantAnswer.from_stored(result.answer) if result.answer else None,
        actions=[ProposedAction(**a) for a in result.actions],
        followups=result.followups,
        conversation_id=conversation_id,
    )


@router.post(
    "/chat/stream",
    summary="Stream a copilot reply",
    description=(
        "Server-Sent Events variant of `/chat`. The read/act loop runs server-side; the "
        "final answer is streamed token-by-token as `data:` events of the form "
        '`{"type":"token","text":...}`, followed by optional `{"type":"actions",...}` or a '
        '`{"type":"answer",...}` structured local fallback, then `{"type":"done","source":...}`.'
    ),
)
async def chat_stream(
    payload: AssistantChatRequest, request: Request, db: AsyncSession = Depends(get_db)
) -> StreamingResponse:
    """Stream the copilot's answer as Server-Sent Events."""
    _enforce_chat_limits(request)
    messages = [m.model_dump() for m in payload.messages]

    async def event_stream() -> AsyncIterator[bytes]:
        reply = ""
        actions: list[dict] = []
        answer: dict | None = None
        source = "llm"
        try:
            async for event in assistant_agent.run_agent_stream(db, messages, payload.locale):
                etype = event.get("type")
                if etype == "token":
                    reply += str(event.get("text") or "")
                elif etype == "actions":
                    actions = event.get("actions") or []
                elif etype == "answer":
                    answer = event.get("answer")
                elif etype == "done":
                    source = str(event.get("source") or "llm")
                yield f"data: {json.dumps(event)}\n\n".encode()
        except Exception:  # noqa: BLE001 — never break the SSE stream on an internal error
            yield f"data: {json.dumps({'type': 'done', 'source': 'llm'})}\n\n".encode()
        # Persist the turn and tell the client which conversation it belongs to.
        try:
            conversation_id = await assistant_store.persist_turn(
                db,
                conversation_id=payload.conversation_id,
                user_text=_last_user_text(messages),
                assistant_content=reply or None,
                source=source,
                actions=actions,
                answer=answer,
            )
            yield f"data: {json.dumps({'type': 'conversation', 'id': conversation_id})}\n\n".encode()
        except Exception:  # noqa: BLE001,S110 — persistence must never break the response
            pass

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@router.post(
    "/act",
    response_model=AssistantActResponse,
    summary="Apply a confirmed action",
    description="Apply an action the copilot proposed, after the user confirmed it.",
)
async def act(
    payload: AssistantActRequest, db: AsyncSession = Depends(get_real_db)
) -> AssistantActResponse:
    ok, message = await assistant_agent.execute_action(db, payload.kind, dict(payload.params))
    return AssistantActResponse(ok=ok, message=message)


@router.post(
    "/models",
    response_model=AssistantModelsResponse,
    summary="List available provider models",
    description=(
        "Fetch the chat-capable models the given provider/key can use, live from the "
        "provider API. Uses the supplied key, or the saved one when omitted. Returns an "
        "`error` string instead of failing the request when discovery does not succeed. An "
        "Ollama address that is not an allowed destination is refused with 422 before it is asked."
    ),
    dependencies=[Depends(block_in_demo)],
)
async def models(payload: AssistantModelsRequest) -> AssistantModelsResponse:
    """List the models available to the configured (or supplied) provider key."""
    provider = payload.provider.strip().lower()
    if provider not in ALL_PROVIDERS:
        return AssistantModelsResponse(models=[], error="Unknown provider.")
    if provider == "ollama":
        # On-box: no API key — discover the locally pulled models over the server URL
        # (api_key carries the base URL; the saved ASSISTANT_OLLAMA_URL is the fallback).
        api_key = (payload.api_key or "").strip() or (
            getattr(get_settings(), "ASSISTANT_OLLAMA_URL", "") or ""
        ).strip()
        # Judged before it is asked (#1768): the same rule as saving the address.
        try:
            await asyncio.to_thread(
                outbound_destination.check_destination, llm_providers._ollama_base(api_key)
            )
        except ValueError as exc:
            raise HTTPException(http_status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    else:
        api_key = (payload.api_key or "").strip() or llm_providers.provider_key(
            get_settings(), provider
        )
        if not api_key:
            return AssistantModelsResponse(models=[], error="No API key configured.")
    try:
        found = await llm_providers.list_models(provider, api_key)
    except Exception as exc:  # noqa: BLE001 — surface a readable reason to the UI
        return AssistantModelsResponse(models=[], error=assistant_agent._short_error(exc))
    return AssistantModelsResponse(models=found)


@router.post(
    "/test",
    response_model=AssistantTestResult,
    summary="Test the LLM connection",
    description="Send a tiny live request to the configured provider and report success or the error.",
    dependencies=[Depends(block_in_demo)],
)
async def test() -> AssistantTestResult:
    ok, message = await assistant_agent.test_connection()
    return AssistantTestResult(ok=ok, message=message)


@router.get(
    "/suggestions",
    response_model=list[AssistantSuggestion],
    summary="List suggested questions",
    description="Return example questions shown as quick-start chips in the assistant UI.",
)
async def suggestions(db: AsyncSession = Depends(get_db)) -> list[AssistantSuggestion]:
    """Suggested questions built from the user's own figures, static list on a fresh install."""
    return await assistant.dynamic_suggestions(db, today_local())


@router.get(
    "/status",
    response_model=AssistantStatus,
    summary="Assistant LLM status",
    description="Report whether an optional cloud-LLM provider is configured for the assistant.",
)
async def status() -> AssistantStatus:
    """Report whether an LLM provider is configured (cloud key, or on-box Ollama)."""
    settings = get_settings()
    provider = (getattr(settings, "ASSISTANT_PROVIDER", "") or "").strip().lower()
    if provider == "ollama":
        # On-box: no key — enabled once the user names a pulled model (server URL has a default).
        enabled = bool((getattr(settings, "ASSISTANT_MODEL", "") or "").strip())
    else:
        # Resolve the per-provider key (ASSISTANT_API_KEY_ANTHROPIC/_OPENAI) with the legacy
        # single key as a fallback — the Settings UI only ever writes the per-provider keys, so
        # checking the legacy key alone would report "Connect AI" while cloud calls actually work.
        api_key = llm_providers.provider_key(settings, provider)
        enabled = provider in DEFAULT_MODELS and bool(api_key)
    return AssistantStatus(
        llm_enabled=enabled,
        provider=provider if enabled else None,
        share_transactions=bool(getattr(settings, "ASSISTANT_SHARE_TRANSACTIONS", False)),
        insights_enabled=enabled and bool(getattr(settings, "ASSISTANT_INSIGHTS", False)),
    )




@router.get(
    "/digest",
    response_model=AssistantDigest,
    summary="Proactive copilot digest",
    description=(
        "A short 'what changed / what to watch' recap over the past week (or month). "
        "Figures are computed locally; an AI provider, if configured, writes the prose."
    ),
)
async def digest(
    period: str = "week", locale: str = "en", db: AsyncSession = Depends(get_db)
) -> AssistantDigest:
    """Build the proactive digest for the current period."""
    result = await copilot_digest.build_digest(db, period=period, locale=locale)
    return AssistantDigest(
        period=result.period,
        headline=result.headline,
        body=result.body,
        ai=result.ai,
        facts=result.facts,
    )


@router.post(
    "/insight-why",
    response_model=AssistantInsightWhy,
    summary="Explain an Insights finding",
    description=(
        "Explain in a few sentences why one finding on the Insights page stood out. The finding "
        "is recomputed here from the month and its number; the provider receives its "
        "category-level figures, and the merchants and the largest payment behind it only while "
        "sharing transactions is on. Refused unless a provider is enabled and Insights with AI "
        "is switched on."
    ),
    responses={
        404: {"description": "The page shows no finding with this number for that month"},
        409: {"description": "No provider is enabled, or Insights with AI is off"},
        503: {"description": "Today's budget is spent, or the provider gave no answer"},
    },
)
async def explain_insight(
    payload: AssistantInsightWhyRequest, db: AsyncSession = Depends(get_db)
) -> AssistantInsightWhy:
    """Recompute one finding and have the provider put it into words."""
    # The flag the page shows the button on is the gate itself: a hidden button is not one.
    if not (await status()).insights_enabled:
        raise HTTPException(
            status_code=http_status.HTTP_409_CONFLICT,
            detail="Insights with AI is off, or no AI provider is set.",
        )
    share = bool(getattr(get_settings(), "ASSISTANT_SHARE_TRANSACTIONS", False))
    facts = await insight_why.finding_facts(
        db, payload.month, payload.number, share_transactions=share
    )
    if facts is None:
        raise HTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND, detail="That month has no such finding."
        )
    text = await insight_why.explanation(facts, payload.locale)
    if text is None:
        raise HTTPException(
            status_code=http_status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="No explanation is available right now.",
        )
    return AssistantInsightWhy(text=text)


@router.get(
    "/conversations",
    response_model=list[AssistantConversationSummary],
    summary="List saved conversations",
    description="Recent copilot conversations, most recently updated first.",
)
async def list_conversations(db: AsyncSession = Depends(get_db)) -> list[AssistantConversationSummary]:
    """Return recent saved conversations for the history list."""
    rows = await assistant_store.list_conversations(db)
    return [
        AssistantConversationSummary(id=c.id, title=c.title, updated_at=c.updated_at.isoformat())
        for c in rows
    ]


@router.get(
    "/conversations/{conversation_id}",
    response_model=AssistantConversationDetail,
    summary="Get a conversation",
    description="A saved conversation with its full ordered message history.",
    responses={404: {"description": "Conversation not found"}},
)
async def get_conversation(
    conversation_id: str, db: AsyncSession = Depends(get_db)
) -> AssistantConversationDetail:
    """Return one conversation and its messages."""
    conv = await db.get(AssistantConversation, conversation_id)
    if conv is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    msgs = await assistant_store.get_messages(db, conversation_id)
    return AssistantConversationDetail(
        id=conv.id,
        title=conv.title,
        updated_at=conv.updated_at.isoformat(),
        messages=[
            AssistantMessageRead(
                role=m.role,
                content=m.content,
                source=m.source,
                actions=[ProposedAction(**a) for a in (m.actions or [])],
                answer=AssistantAnswer.from_stored(m.answer) if m.answer else None,
            )
            for m in msgs
        ],
    )


@router.delete(
    "/conversations/{conversation_id}",
    response_model=dict[str, bool],
    summary="Delete a conversation",
    responses={404: {"description": "Conversation not found"}},
)
async def delete_conversation(
    conversation_id: str, db: AsyncSession = Depends(get_real_db)
) -> dict[str, bool]:
    """Delete a saved conversation and its messages."""
    if not await assistant_store.delete_conversation(db, conversation_id):
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    return {"deleted": True}




@router.get(
    "/memory",
    response_model=list[AssistantMemoryItem],
    summary="List remembered facts",
    description="Durable facts/preferences the copilot keeps and uses to personalise answers.",
)
async def list_memory(db: AsyncSession = Depends(get_db)) -> list[AssistantMemoryItem]:
    """Return the copilot's remembered facts."""
    return [
        AssistantMemoryItem(id=m.id, content=m.content, created_at=m.created_at.isoformat())
        for m in await assistant_store.list_memory(db)
    ]


@router.post(
    "/memory",
    response_model=AssistantMemoryItem,
    status_code=http_status.HTTP_201_CREATED,
    summary="Add a remembered fact",
    description="Manually add a fact for the copilot to remember.",
)
async def add_memory(
    payload: AssistantMemoryCreate, db: AsyncSession = Depends(get_real_db)
) -> AssistantMemoryItem:
    """Add a memory the copilot should keep."""
    mem = await assistant_store.add_memory(db, payload.content)
    return AssistantMemoryItem(id=mem.id, content=mem.content, created_at=mem.created_at.isoformat())


@router.patch(
    "/memory/{memory_id}",
    response_model=AssistantMemoryItem,
    summary="Edit a remembered fact",
    description="Update the text of a fact the copilot remembers.",
    responses={404: {"description": "Memory not found"}},
)
async def edit_memory(
    memory_id: str, payload: AssistantMemoryCreate, db: AsyncSession = Depends(get_real_db)
) -> AssistantMemoryItem:
    """Edit a remembered fact."""
    mem = await assistant_store.update_memory(db, memory_id, payload.content)
    if mem is None:
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Memory not found")
    return AssistantMemoryItem(id=mem.id, content=mem.content, created_at=mem.created_at.isoformat())


@router.delete(
    "/memory/{memory_id}",
    response_model=dict[str, bool],
    summary="Delete a remembered fact",
    responses={404: {"description": "Memory not found"}},
)
async def delete_memory(
    memory_id: str, db: AsyncSession = Depends(get_real_db)
) -> dict[str, bool]:
    """Delete a remembered fact."""
    if not await assistant_store.delete_memory(db, memory_id):
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Memory not found")
    return {"deleted": True}
