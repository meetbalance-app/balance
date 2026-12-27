"""Optional cloud-LLM layer for the assistant (F1).

When a provider + API key are configured the LLM is used **only** to translate a
free-text question into a structured :class:`AssistantQuery`. The question text and
the intent schema are the only things sent to the provider — never any transaction,
balance, or account data. The resulting query is executed locally, so the numbers
in the answer always come from the user's own database.

Supported providers: Anthropic, OpenAI, Ollama.

Ollama is an ON-BOX (local) option: it talks to a local Ollama server over its
OpenAI-compatible API, needs no API key, and keeps every byte on the machine. The
``api_key`` argument these helpers take is repurposed for Ollama to carry the server
base URL, so the ``(provider, api_key, model)`` shape used throughout stays unchanged.
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import re
from datetime import date
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.schemas.assistant import INTENTS, AssistantQuery
from app.services import outbound_destination

logger = logging.getLogger(__name__)

_TIMEOUT = 20.0
# A local model can be slow on its first token; still bounded, so a hung server falls back to the
# local engine instead of hanging the request.
_OLLAMA_TIMEOUT = 120.0
_RETRYABLE_STATUS = {429, 500, 502, 503, 504}
_MAX_RETRIES = 2
# The longest one retry waits, whatever Retry-After asks: the bank client's bound (#1735).
_MAX_RETRY_AFTER_SECONDS = 30.0

OLLAMA_DEFAULT_URL = "http://localhost:11434"
# Prompt cache, five minutes: each loop step reads the last one's write. Only the copilot's loop asks
# (`cache=True`); every other call sends a prompt nothing sends again, so a write is 1.25x for
# nothing (#2243 the stream, #2265 item 4 the rest).
_ANTHROPIC_CACHE = {"type": "ephemeral"}


def _log_cache_usage(message: object) -> None:
    """Log what Anthropic's cache wrote and read for one call: counts only, never prompt text."""
    usage = message.get("usage") if isinstance(message, dict) else None
    fields = usage if isinstance(usage, dict) else {}
    written, read, uncached = (
        value if isinstance(value, int) else 0
        for value in (
            fields.get("cache_creation_input_tokens"),
            fields.get("cache_read_input_tokens"),
            fields.get("input_tokens"),
        )
    )
    logger.info("Anthropic prompt cache: %d written, %d read, %d uncached input", written, read, uncached)


def _ollama_base(url: str) -> str:
    """Normalise an Ollama base URL (strip a trailing slash; fall back to the default).

    A base carries no query or fragment (#1730): the client appends its own path, which would
    land inside either. Such an address raises ``ValueError``, as does any on a cloud tenant.
    """
    if get_settings().BALANCE_DEPLOYMENT == "cloud":
        # An Ollama server on the box has no meaning in a hosted container (#2328): every route
        # to one is closed there, a provider saved before included.
        raise ValueError("Ollama is not offered on Balance Cloud.")
    base = (url or "").strip()
    if "?" in base or "#" in base:
        raise ValueError("The Ollama address must not contain a query (?) or a fragment (#).")
    return base.rstrip("/") or OLLAMA_DEFAULT_URL


async def _judged_ollama_base(url: str) -> str:
    """``_ollama_base``, judged as a destination before anything is asked (#1779): an address
    written to `.env` by hand never met the check on save. Raises ``ValueError``."""
    base = _ollama_base(url)
    await asyncio.to_thread(outbound_destination.check_destination, base)
    return base


async def _send_with_retry(
    client: httpx.AsyncClient, method: str, url: str, **kwargs: Any
) -> httpx.Response:
    """Send a request, retrying transient 429/5xx with backoff (respects Retry-After).

    A hard quota 429 won't recover, but per-minute rate limits and brief upstream
    blips do. We never retry 4xx other than 429.
    """
    resp = await client.request(method, url, **kwargs)
    for attempt in range(_MAX_RETRIES):
        if resp.status_code not in _RETRYABLE_STATUS:
            return resp
        retry_after = resp.headers.get("retry-after", "")
        try:
            seconds = float(retry_after) if retry_after else math.nan
        except ValueError:
            seconds = math.nan
        # Up to the bank client's bound (#1735); `inf`, `nan`, a negative or a date take the backoff.
        if math.isfinite(seconds) and seconds >= 0:
            wait = min(seconds, _MAX_RETRY_AFTER_SECONDS)
        else:
            wait = min(8.0, 1.5 * (2**attempt))
        await asyncio.sleep(wait)
        resp = await client.request(method, url, **kwargs)
    return resp

# Provider → default model used when no override is configured. Ollama has no built-in
# default: the user must name a model they have pulled (e.g. llama3.1), so it is absent
# here and ``ALL_PROVIDERS`` is the set of recognised providers instead.
DEFAULT_MODELS: dict[str, str] = {
    "anthropic": "claude-haiku-4-5-20251001",
    "openai": "gpt-4o-mini",
}

# Every recognised provider, including Ollama (which has no default model). Use this for
# "is this a known provider?" checks; use DEFAULT_MODELS only for the default model lookup.
ALL_PROVIDERS: tuple[str, ...] = ("anthropic", "openai", "ollama")

# Provider → fast/balanced/powerful tier → concrete model id (S7). Lets a user pick a STABLE tier
# instead of a raw model id, so the copilot tracks new provider releases without a config change.
TIER_MODELS: dict[str, dict[str, str]] = {
    "anthropic": {
        "fast": "claude-haiku-4-5-20251001",
        "balanced": "claude-sonnet-4-6",
        "powerful": "claude-opus-4-8",
    },
    "openai": {
        "fast": "gpt-4o-mini",
        "balanced": "gpt-4o",
        "powerful": "gpt-4o",
    },
}


def resolve_model(provider: str, model_setting: str) -> str:
    """Resolve ``ASSISTANT_MODEL`` to a concrete model id: a tier keyword (fast/balanced/powerful)
    maps to the provider's model for that tier; a non-empty raw id is used verbatim (escape hatch);
    empty falls back to the provider default."""
    setting = (model_setting or "").strip()
    tier = TIER_MODELS.get(provider, {})
    if setting in tier:
        return tier[setting]
    return setting or DEFAULT_MODELS.get(provider, "")


def _system_prompt(today: date) -> str:
    return (
        "You translate a personal-finance question into a strict JSON object. "
        "Do not answer the question or invent any numbers. "
        f"Today is {today.isoformat()}.\n"
        f"Valid intents: {', '.join(INTENTS)}.\n"
        "Return ONLY a JSON object with keys: "
        '"intent" (one of the valid intents, or "unknown"), '
        '"entity" (a category or merchant name, or null), '
        '"period" (one of: this_month, last_month, this_year, last_year, '
        'last_3_months, custom), '
        '"date_from" (YYYY-MM-DD or null), "date_to" (YYYY-MM-DD or null). '
        "Use entity for spend_by_category (category) and spend_at_merchant (merchant)."
    )


def _period_from_label(label: str, today: date) -> tuple[date, date]:
    """The bounds of a period label: the local parser's own table (#1453), never a second copy."""
    from app.services.assistant import period_for_label

    return period_for_label(label, today)


def _extract_json(text: str) -> dict[str, Any] | None:
    """Best-effort extraction of one JSON object from a model reply.

    Tolerates ```json code fences, leading/trailing prose, and multiple objects
    (returns the first that parses) — important for providers without a strict JSON
    mode (Anthropic). Falls back to a greedy first-to-last brace match.
    """
    if not text:
        return None
    fenced = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL)
    candidate = fenced.group(1) if fenced else text

    # Fast path: the whole candidate is a JSON object.
    stripped = candidate.strip()
    try:
        parsed = json.loads(stripped)
        if isinstance(parsed, dict):
            return parsed
    except (ValueError, TypeError):
        pass

    # Scan for the first complete, balanced {...} object.
    depth = 0
    start = -1
    in_str = False
    escape = False
    for i, ch in enumerate(candidate):
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth > 0:
            depth -= 1
            if depth == 0 and start >= 0:
                try:
                    obj = json.loads(candidate[start : i + 1])
                except (ValueError, TypeError):
                    start = -1
                    continue
                if isinstance(obj, dict):
                    return obj
                start = -1

    # Last resort: greedy first-to-last brace.
    match = re.search(r"\{.*\}", candidate, re.DOTALL)
    if match:
        try:
            parsed = json.loads(match.group(0))
        except (ValueError, TypeError):
            return None
        return parsed if isinstance(parsed, dict) else None
    return None


def _to_query(parsed: dict[str, Any], today: date) -> AssistantQuery | None:
    intent = str(parsed.get("intent") or "").strip()
    if intent not in INTENTS:
        return None
    label = str(parsed.get("period") or "this_month").strip()
    date_from = _parse_iso(parsed.get("date_from"))
    date_to = _parse_iso(parsed.get("date_to"))
    # A range ends today at the latest (#1453), as `resolve_period` bounds a month named before it is
    # over: a model's own range ran on past today.
    if date_to is not None and date_to > today:
        date_to = today
    if label == "custom" and date_from and date_to and date_from <= date_to:
        pass
    else:
        date_from, date_to = _period_from_label(label, today)
        if label not in {"this_month", "last_month", "this_year", "last_year", "last_3_months"}:
            label = "custom"
    entity = parsed.get("entity")
    return AssistantQuery(
        intent=intent,
        entity=str(entity).strip() if entity else None,
        period_label=label,
        date_from=date_from,
        date_to=date_to,
    )


def _parse_iso(value: Any) -> date | None:
    if not value or not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


async def chat_completion(
    provider: str,
    api_key: str,
    model: str,
    *,
    system: str,
    messages: list[dict[str, str]],
    json_mode: bool = True,
    max_tokens: int = 1024,
    cache: bool = False,
) -> str | None:
    """Generic multi-turn completion. `messages` is [{role: user|assistant, content}].

    ``cache`` asks Anthropic for its prompt cache: only for a caller whose next call repeats this
    one's prefix (the copilot's read/act loop). The other providers ignore it.

    For Ollama, ``api_key`` carries the local server base URL (not a secret).
    """
    if provider == "ollama":
        base = await _judged_ollama_base(api_key)
        async with httpx.AsyncClient(timeout=_OLLAMA_TIMEOUT, transport=outbound_destination.judged_transport()) as client:
            ollama_body: dict[str, object] = {
                "model": model,
                "messages": [{"role": "system", "content": system}, *messages],
                "temperature": 0,
                "stream": False,
            }
            if json_mode:
                # Ollama's OpenAI-compatible endpoint honours response_format and also a
                # native top-level `format: json` — send both so older/newer builds comply.
                ollama_body["response_format"] = {"type": "json_object"}
                ollama_body["format"] = "json"
            resp = await _send_with_retry(
                client,
                "POST",
                f"{base}/v1/chat/completions",
                json=ollama_body,
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"]

    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        if provider == "anthropic":
            anthropic_body: dict[str, object] = {
                "model": model,
                "max_tokens": max_tokens,
                "temperature": 0,
                "system": system,
                "messages": messages,
            }
            if cache:
                anthropic_body["cache_control"] = _ANTHROPIC_CACHE
            resp = await _send_with_retry(
                client,
                "POST",
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                },
                json=anthropic_body,
            )
            resp.raise_for_status()
            data = resp.json()
            _log_cache_usage(data)
            return data["content"][0]["text"]

        if provider == "openai":
            body: dict[str, object] = {
                "model": model,
                "messages": [{"role": "system", "content": system}, *messages],
                "temperature": 0,
            }
            if json_mode:
                body["response_format"] = {"type": "json_object"}
            resp = await _send_with_retry(
                client,
                "POST",
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json=body,
            )
            resp.raise_for_status()
            return resp.json()["choices"][0]["message"]["content"]

    return None


async def list_models(provider: str, api_key: str) -> list[str]:
    """Fetch the chat-capable model IDs available to this API key, newest first.

    Hits each provider's models endpoint live so the settings dropdown always
    reflects what the key can actually use. Raises on HTTP errors so the caller
    can surface a precise message (bad key, quota, etc.).

    For Ollama, ``api_key`` carries the local server base URL and the locally pulled
    models are listed from ``{url}/api/tags``.
    """
    if provider == "ollama":
        base = await _judged_ollama_base(api_key)
        async with httpx.AsyncClient(timeout=_TIMEOUT, transport=outbound_destination.judged_transport()) as client:
            resp = await _send_with_retry(client, "GET", f"{base}/api/tags")
            resp.raise_for_status()
            ids = [str(m["name"]) for m in resp.json().get("models", []) if m.get("name")]
            return sorted(ids)

    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        if provider == "anthropic":
            resp = await _send_with_retry(
                client,
                "GET",
                "https://api.anthropic.com/v1/models",
                headers={"x-api-key": api_key, "anthropic-version": "2023-06-01"},
                params={"limit": 100},
            )
            resp.raise_for_status()
            ids = [str(m["id"]) for m in resp.json().get("data", []) if str(m.get("id", "")).startswith("claude")]
            return ids  # Anthropic already returns newest first.

        if provider == "openai":
            resp = await _send_with_retry(
                client, "GET", "https://api.openai.com/v1/models",
                headers={"Authorization": f"Bearer {api_key}"},
            )
            resp.raise_for_status()
            ids = [
                str(m["id"]) for m in resp.json().get("data", [])
                if str(m.get("id", "")).startswith("gpt")
                and not any(x in str(m.get("id", "")) for x in ("audio", "realtime", "transcribe", "search", "image"))
            ]
            return sorted(set(ids), reverse=True)

    return []


async def stream_completion(
    provider: str,
    api_key: str,
    model: str,
    *,
    system: str,
    messages: list[dict[str, str]],
    max_tokens: int = 1024,
):
    """Stream a plain-text completion token-by-token (async generator of str chunks).

    Used for the copilot's final user-facing answer so tokens appear as they are
    produced. Tool-calling stays on the non-streaming `chat_completion`.

    For Ollama, ``api_key`` carries the local server base URL.
    """
    if provider == "ollama":
        base = await _judged_ollama_base(api_key)
        async with httpx.AsyncClient(timeout=_OLLAMA_TIMEOUT, transport=outbound_destination.judged_transport()) as client:
            async with client.stream(
                "POST",
                f"{base}/v1/chat/completions",
                json={
                    "model": model,
                    "messages": [{"role": "system", "content": system}, *messages],
                    "temperature": 0,
                    "stream": True,
                },
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    try:
                        obj = json.loads(payload)
                    except (ValueError, TypeError):
                        continue
                    delta = (obj.get("choices") or [{}])[0].get("delta", {}).get("content")
                    if delta:
                        yield delta
            return

    async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
        if provider == "anthropic":
            async with client.stream(
                "POST",
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": api_key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                },
                json={
                    "model": model,
                    "max_tokens": max_tokens,
                    "temperature": 0,
                    "system": system,
                    "messages": messages,
                    "stream": True,
                },
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    try:
                        obj = json.loads(line[5:].strip())
                    except (ValueError, TypeError):
                        continue
                    if obj.get("type") == "message_start":
                        _log_cache_usage(obj.get("message"))
                    elif obj.get("type") == "content_block_delta":
                        text = (obj.get("delta") or {}).get("text")
                        if text:
                            yield text
            return

        if provider == "openai":
            async with client.stream(
                "POST",
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": model,
                    "messages": [{"role": "system", "content": system}, *messages],
                    "temperature": 0,
                    "stream": True,
                },
            ) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    try:
                        obj = json.loads(payload)
                    except (ValueError, TypeError):
                        continue
                    delta = (obj.get("choices") or [{}])[0].get("delta", {}).get("content")
                    if delta:
                        yield delta
            return


async def _call_provider(
    provider: str, api_key: str, model: str, question: str, today: date
) -> str | None:
    """Single-shot intent extraction (used by the local `/ask` fallback)."""
    return await chat_completion(
        provider,
        api_key,
        model,
        system=_system_prompt(today),
        messages=[{"role": "user", "content": question}],
        json_mode=True,
        max_tokens=256,
    )


_PROVIDER_KEY_ATTR = {
    "anthropic": "ASSISTANT_API_KEY_ANTHROPIC",
    "openai": "ASSISTANT_API_KEY_OPENAI",
}


def provider_key(settings: object, provider: str) -> str:
    """The key a provider may be sent: its own, or the legacy single ASSISTANT_API_KEY only for the
    provider in ASSISTANT_PROVIDER, the one it was saved for (#1960). An empty one names none."""
    attr = _PROVIDER_KEY_ATTR.get(provider)
    if attr is None:
        return ""
    key = (getattr(settings, attr, "") or "").strip()
    if key or provider != (getattr(settings, "ASSISTANT_PROVIDER", "") or "").strip().lower():
        return key
    return (getattr(settings, "ASSISTANT_API_KEY", "") or "").strip()


def active_config() -> tuple[str, str, str] | None:
    """Resolved (provider, api_key, model) from settings, or None when not configured.

    For Ollama (on-box) there is no API key: the ``api_key`` slot carries the local
    server base URL instead, and a model name is required (no built-in default).
    """
    settings = get_settings()
    provider = (getattr(settings, "ASSISTANT_PROVIDER", "") or "").strip().lower()
    if provider not in ALL_PROVIDERS:
        return None
    if provider == "ollama":
        model = (getattr(settings, "ASSISTANT_MODEL", "") or "").strip()
        if not model:
            return None  # Ollama has no default model — the user must name a pulled one.
        try:
            base_url = _ollama_base(getattr(settings, "ASSISTANT_OLLAMA_URL", ""))
        except ValueError as exc:
            # A fixed sentence, never the address: a query or a fragment in it, or a cloud tenant.
            logger.warning("Ollama is off: %s", exc)
            return None
        return provider, base_url, model
    api_key = provider_key(settings, provider)
    if not api_key:
        return None
    model = resolve_model(provider, getattr(settings, "ASSISTANT_MODEL", ""))
    return provider, api_key, model


def error_kind(exc: BaseException) -> str:
    """A provider error for the log, its kind and HTTP status: its text can echo the request."""
    status = getattr(getattr(exc, "response", None), "status_code", None)
    return type(exc).__name__ if status is None else f"{type(exc).__name__}, status {status}"


async def parse_question_llm(
    db: AsyncSession, question: str, *, today: date
) -> AssistantQuery | None:
    """Translate a question to a structured query via the configured LLM.

    Returns None when no provider is configured or anything goes wrong — the caller
    then treats the question as not understood. `db` is accepted for symmetry with
    the local parser (entity names are validated downstream by the executor).
    """
    cfg = active_config()
    if cfg is None:
        return None
    provider, api_key, model = cfg

    try:
        raw = await _call_provider(provider, api_key, model, question, today)
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
        logger.warning("Assistant LLM call failed (%s): %s", provider, error_kind(exc))
        return None
    if not raw:
        return None

    parsed = _extract_json(raw)
    if parsed is None:
        return None
    return _to_query(parsed, today)
