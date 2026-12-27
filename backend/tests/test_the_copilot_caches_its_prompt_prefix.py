"""The cloud copilot caches its prompt prefix at Anthropic, and logs what the cache did (#2207).

The agent's read/act loop sends Anthropic the same system prompt on every step of one question, and
the conversation only grows. Neither Anthropic call asked for caching, so every step paid the whole
prefix again. The loop's call now carries a top-level `cache_control` (automatic caching, five
minutes); the streamed final answer does not, since its system prompt is its own and a cache it
wrote nothing would read (#2243). Nor does any other caller of `chat_completion` — the connection
test, the question parser, the digest prose and the Insights explanation each send a prompt no
next call repeats, so only the loop asks (`cache=True`, #2265 item 4). Each call logs the cache's own counts from the response's `usage`: tokens written, read and
sent uncached. Counts only: the log carries no prompt text. OpenAI caches by itself and Ollama runs
on the box, so neither request changes.

No test reaches a provider: every request goes to a fake transport that answers as Anthropic does,
with a cache that only a request asking for it gets.
"""
from __future__ import annotations

import json
import logging
from collections.abc import Callable
from datetime import date
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.services import (
    assistant_agent,
    copilot_digest,
    insight_why,
    llm_providers,
    outbound_destination,
)

#: A marker in the system prompt and the question: neither may reach the log.
_SECRET_TEXT = "kestrel-provisions-marker"
_LOGGER = "app.services.llm_providers"


def _fake_provider(
    monkeypatch: pytest.MonkeyPatch, answer: Callable[[dict[str, Any]], httpx.Response]
) -> list[dict[str, Any]]:
    """Send every request of `llm_providers` to `answer`; return the bodies it was handed."""
    bodies: list[dict[str, Any]] = []
    real_client = httpx.AsyncClient

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        return answer(body)

    def client(**kwargs: Any) -> httpx.AsyncClient:
        return real_client(**{**kwargs, "transport": httpx.MockTransport(handler)})

    monkeypatch.setattr(llm_providers.httpx, "AsyncClient", client)
    return bodies


def _usage_lines(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        r.getMessage() for r in caplog.records
        if r.name == _LOGGER and r.getMessage().startswith("Anthropic prompt cache")
    ]


def _message(text: str, usage: dict[str, Any] | None) -> httpx.Response:
    body: dict[str, Any] = {"content": [{"type": "text", "text": text}]}
    if usage is not None:
        body["usage"] = usage
    return httpx.Response(200, json=body)


def _stream(text: str, usage: dict[str, Any] | None) -> httpx.Response:
    message: dict[str, Any] = {"id": "msg_1", "role": "assistant"}
    if usage is not None:
        message["usage"] = usage
    events = [
        {"type": "message_start", "message": message},
        {"type": "content_block_delta", "delta": {"type": "text_delta", "text": text}},
        {"type": "message_stop"},
    ]
    sse = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
    return httpx.Response(200, content=sse.encode(), headers={"content-type": "text/event-stream"})


async def _chat(provider: str = "anthropic", base: str = "k", *, cache: bool = True) -> str | None:
    return await llm_providers.chat_completion(
        provider, base, "claude-haiku-4-5-20251001",
        system=f"System {_SECRET_TEXT}", messages=[{"role": "user", "content": _SECRET_TEXT}],
        cache=cache,
    )


async def _streamed(provider: str = "anthropic", base: str = "k") -> str:
    chunks = [
        chunk async for chunk in llm_providers.stream_completion(
            provider, base, "claude-haiku-4-5-20251001",
            system=f"System {_SECRET_TEXT}", messages=[{"role": "user", "content": _SECRET_TEXT}],
        )
    ]
    return "".join(chunks)


_USAGE = {"input_tokens": 12, "cache_creation_input_tokens": 4500, "cache_read_input_tokens": 0}


async def test_the_anthropic_call_asks_for_the_cache_and_logs_its_counts(monkeypatch, caplog) -> None:
    bodies = _fake_provider(monkeypatch, lambda _body: _message("OK", _USAGE))

    with caplog.at_level(logging.INFO, logger=_LOGGER):
        assert await _chat() == "OK"

    assert bodies[0]["cache_control"] == {"type": "ephemeral"}
    assert _usage_lines(caplog) == ["Anthropic prompt cache: 4500 written, 0 read, 12 uncached input"]
    assert _SECRET_TEXT not in caplog.text


async def test_the_anthropic_call_asks_for_no_cache_unless_told(monkeypatch, caplog) -> None:
    """#2265 item 4: the cache is the caller's choice, and the default is none."""
    usage = {"input_tokens": 4512, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
    bodies = _fake_provider(monkeypatch, lambda _body: _message("OK", usage))

    with caplog.at_level(logging.INFO, logger=_LOGGER):
        assert await _chat(cache=False) == "OK"
        assert await llm_providers.chat_completion(
            "anthropic", "k", "claude-haiku-4-5-20251001", system="S", messages=[{"role": "user", "content": "q"}]
        ) == "OK"

    assert len(bodies) == 2
    assert all("cache_control" not in body for body in bodies)
    assert _usage_lines(caplog)[0] == "Anthropic prompt cache: 0 written, 0 read, 4512 uncached input"


async def test_the_anthropic_stream_asks_for_no_cache_and_logs_its_counts(monkeypatch, caplog) -> None:
    """#2243 item 1: the stream's system prompt is its own, so a cache it wrote nothing would read."""
    usage = {"input_tokens": 4530, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
    bodies = _fake_provider(monkeypatch, lambda _body: _stream("Fine.", usage))

    with caplog.at_level(logging.INFO, logger=_LOGGER):
        assert await _streamed() == "Fine."

    assert "cache_control" not in bodies[0]
    assert bodies[0]["stream"] is True
    assert _usage_lines(caplog) == ["Anthropic prompt cache: 0 written, 0 read, 4530 uncached input"]
    assert _SECRET_TEXT not in caplog.text


@pytest.mark.parametrize(
    "usage",
    [
        pytest.param(None, id="no-usage"),
        pytest.param({}, id="empty-usage"),
        pytest.param({"input_tokens": 12}, id="no-cache-fields"),
        pytest.param({"cache_read_input_tokens": None, "cache_creation_input_tokens": "x"}, id="not-counts"),
        pytest.param("usage", id="usage-not-an-object"),
    ],
)
async def test_counts_the_response_lacks_are_logged_as_zero_without_failing(
    usage: Any, monkeypatch, caplog
) -> None:
    _fake_provider(
        monkeypatch, lambda body: _stream("Fine.", usage) if body.get("stream") else _message("OK", usage)
    )
    with caplog.at_level(logging.INFO, logger=_LOGGER):
        assert await _chat() == "OK"
    lines = _usage_lines(caplog)
    assert len(lines) == 1 and lines[0].startswith("Anthropic prompt cache: 0 written, 0 read"), lines

    caplog.clear()
    with caplog.at_level(logging.INFO, logger=_LOGGER):
        assert await _streamed() == "Fine."
    lines = _usage_lines(caplog)
    assert len(lines) == 1 and lines[0].startswith("Anthropic prompt cache: 0 written, 0 read"), lines


async def test_a_stream_whose_start_is_not_an_object_still_streams(monkeypatch, caplog) -> None:
    sse = (
        'data: {"type": "message_start", "message": "odd"}\n\n'
        'data: {"type": "content_block_delta", "delta": {"text": "Fine."}}\n\n'
    )
    _fake_provider(monkeypatch, lambda _body: httpx.Response(200, content=sse.encode()))
    with caplog.at_level(logging.INFO, logger=_LOGGER):
        assert await _streamed() == "Fine."


@pytest.mark.parametrize("provider", ["openai", "ollama"])
async def test_only_the_anthropic_requests_carry_the_cache_field(provider: str, monkeypatch, caplog) -> None:
    monkeypatch.setattr(outbound_destination, "check_destination", lambda _base: None)
    openai_reply = {"choices": [{"message": {"content": "OK"}}]}
    bodies = _fake_provider(
        monkeypatch,
        lambda body: httpx.Response(200, content=b"data: [DONE]\n\n")
        if body.get("stream")
        else httpx.Response(200, json=openai_reply),
    )
    base = "http://ollama.test:11434" if provider == "ollama" else "k"

    with caplog.at_level(logging.INFO, logger=_LOGGER):
        assert await _chat(provider, base) == "OK"
        await _streamed(provider, base)

    assert len(bodies) == 2
    assert all("cache_control" not in body for body in bodies)
    assert _usage_lines(caplog) == []


class _CachingAnthropic:
    """Answers as Anthropic's automatic cache would: a request that asks for the cache and whose
    system prompt and earlier turns were sent before reads them; any other request writes them."""

    def __init__(self, replies: list[str]) -> None:
        self.replies = replies
        self.seen: list[tuple[str, list[dict[str, Any]]]] = []

    def __call__(self, body: dict[str, Any]) -> httpx.Response:
        system, messages = body["system"], body["messages"]
        prefix = 4500 + 100 * (len(messages) - 1)
        hit = body.get("cache_control") == {"type": "ephemeral"} and any(
            system == old_system and messages[: len(old)] == old for old_system, old in self.seen
        )
        self.seen.append((system, messages))
        usage = (
            {"input_tokens": 40, "cache_creation_input_tokens": 100, "cache_read_input_tokens": prefix - 100}
            if hit
            else {"input_tokens": 40, "cache_creation_input_tokens": prefix, "cache_read_input_tokens": 0}
        )
        return _message(self.replies[len(self.seen) - 1], usage)


async def test_a_question_of_several_steps_reads_the_cache_from_step_two(
    db_session: AsyncSession, monkeypatch, caplog
) -> None:
    """Point 2 and "done when": the prefix holds nothing that changes between the steps of one
    question, so the second and third step read what the first wrote."""
    monkeypatch.setattr(get_settings(), "ASSISTANT_SHARE_TRANSACTIONS", False)
    monkeypatch.setattr(
        llm_providers, "active_config", lambda: ("anthropic", "k", "claude-haiku-4-5-20251001")
    )
    provider = _CachingAnthropic([
        json.dumps({"tool": "query", "args": {"intent": "expense_total", "period": "this_month"}}),
        json.dumps({"tool": "query", "args": {"intent": "income_total", "period": "last_month"}}),
        json.dumps({"final": {"reply": "You spent nothing this month."}}),
    ])
    bodies = _fake_provider(monkeypatch, provider)

    with caplog.at_level(logging.INFO, logger=_LOGGER):
        result = await assistant_agent.run_agent(
            db_session, [{"role": "user", "content": f"How is my month? {_SECRET_TEXT}"}], "en"
        )

    assert result.reply == "You spent nothing this month."
    assert len(bodies) == 3
    assert all(body["system"] == bodies[0]["system"] for body in bodies)
    for earlier, later in zip(bodies, bodies[1:], strict=False):
        assert later["messages"][: len(earlier["messages"])] == earlier["messages"]
    lines = _usage_lines(caplog)
    assert len(lines) == 3, lines
    assert " 0 read" in lines[0]
    assert all(" 0 read" not in line for line in lines[1:]), lines
    assert _SECRET_TEXT not in caplog.text


async def test_the_streamed_answer_writes_no_cache_nothing_reads(
    db_session: AsyncSession, monkeypatch, caplog
) -> None:
    """#2243 item 1: the loop's steps read their shared prefix, but the streamed final answer has a
    system prompt of its own (the loop's draft is in it), so it must not ask for a cache write that
    no later call reads: past the model's minimum that is 1.25x the input price for nothing."""
    monkeypatch.setattr(get_settings(), "ASSISTANT_SHARE_TRANSACTIONS", False)
    monkeypatch.setattr(
        llm_providers, "active_config", lambda: ("anthropic", "k", "claude-haiku-4-5-20251001")
    )
    loop = _CachingAnthropic([
        json.dumps({"tool": "query", "args": {"intent": "expense_total", "period": "this_month"}}),
        json.dumps({"final": {"reply": "You spent nothing this month."}}),
    ])
    written: list[int] = []

    def answer(body: dict[str, Any]) -> httpx.Response:
        if not body.get("stream"):
            return loop(body)
        # Anthropic writes the whole prefix of a request that asks for the cache and matches none.
        wrote = 4600 if body.get("cache_control") == {"type": "ephemeral"} else 0
        written.append(wrote)
        usage = {"input_tokens": 4600 - wrote, "cache_creation_input_tokens": wrote,
                 "cache_read_input_tokens": 0}
        return _stream("You spent nothing this month.", usage)

    bodies = _fake_provider(monkeypatch, answer)

    with caplog.at_level(logging.INFO, logger=_LOGGER):
        events = [
            event async for event in assistant_agent.run_agent_stream(
                db_session, [{"role": "user", "content": f"How is my month? {_SECRET_TEXT}"}], "en"
            )
        ]

    assert events[-1] == {"type": "done", "source": "llm"}
    loop_bodies = [body for body in bodies if not body.get("stream")]
    stream_bodies = [body for body in bodies if body.get("stream")]
    assert len(loop_bodies) == 2 and len(stream_bodies) == 1
    assert all(body["cache_control"] == {"type": "ephemeral"} for body in loop_bodies)
    assert stream_bodies[0]["system"] != loop_bodies[0]["system"]
    assert "cache_control" not in stream_bodies[0]
    assert written == [0]
    assert _SECRET_TEXT not in caplog.text


_DIGEST_FACTS = {"from": "2026-10-01", "to": "2026-10-07", "net": 120.0, "expenses": 80.0, "alert_count": 0}


async def _connection_test(_db: AsyncSession) -> None:
    assert (await assistant_agent.test_connection())[0] is True


async def _question_parser(db: AsyncSession) -> None:
    await llm_providers.parse_question_llm(db, "How much did I spend?", today=date(2026, 10, 23))


async def _digest_prose(_db: AsyncSession) -> None:
    assert await copilot_digest._prose(dict(_DIGEST_FACTS), "en") == "OK"


async def _insights_explanation(_db: AsyncSession) -> None:
    assert await insight_why.explanation({"kind": "spend_up", "amount": 12}, "en") == "OK"


@pytest.mark.parametrize(
    "caller",
    [
        pytest.param(_connection_test, id="connection-test"),
        pytest.param(_question_parser, id="question-parser"),
        pytest.param(_digest_prose, id="digest-prose"),
        pytest.param(_insights_explanation, id="insights-explanation"),
    ],
)
async def test_a_call_no_next_call_repeats_asks_for_no_cache(
    caller: Callable[[AsyncSession], Any], db_session: AsyncSession, monkeypatch
) -> None:
    """#2265 item 4: each of these sends one prompt that no later call repeats, so a cache write
    would cost 1.25x the input for a read that never comes."""
    monkeypatch.setattr(
        llm_providers, "active_config", lambda: ("anthropic", "k", "claude-haiku-4-5-20251001")
    )
    monkeypatch.setattr(copilot_digest, "_check_daily_cap", lambda: True)
    monkeypatch.setattr(copilot_digest, "_PROSE_CACHE", {})
    monkeypatch.setattr(insight_why, "_CACHE", {})
    bodies = _fake_provider(monkeypatch, lambda _body: _message("OK", _USAGE))

    await caller(db_session)

    assert len(bodies) == 1
    assert "cache_control" not in bodies[0]
