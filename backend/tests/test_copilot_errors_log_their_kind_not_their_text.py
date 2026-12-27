"""A copilot provider's error is logged by its kind and status, never its text (#2105, item 3).

The connection test, the agent loop, its forced final call and the streamed answer each logged
``str(exc)``: a provider's error text can echo what was sent to it, and only the redaction filter's
known patterns stood between that text and the journal. So did the two other calls to the same
providers, the question parser and the digest's prose. A failed web push already logs only the
kind and the status (#2021); the six copilot lines do the same now, and so, since #2154, does the
Insights page's explanation (the category proposals' line is pinned in `test_model_proposals.py`).
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.services import assistant_agent, copilot_digest, insight_why, llm_providers

#: What a provider's error text might echo back from the request it refused.
_ECHO = "jansen-bakkerij-marker"


class _ProviderRefused(Exception):
    """A provider error in the shape the HTTP clients raise: a message and the response."""

    def __init__(self) -> None:
        super().__init__(f"400 Bad Request: messages[0].content='{_ECHO}' is not allowed")
        self.response = SimpleNamespace(status_code=400)


async def _refuse(*_args: Any, **_kwargs: Any) -> str:
    raise _ProviderRefused()


def _warnings(caplog: pytest.LogCaptureFixture, logger: str = "app.services.assistant_agent") -> list[str]:
    return [r.getMessage() for r in caplog.records if r.name == logger and r.levelno == logging.WARNING]


def _assert_kind_not_text(
    caplog: pytest.LogCaptureFixture,
    opening: str,
    kind: str = "_ProviderRefused",
    logger: str = "app.services.assistant_agent",
) -> None:
    lines = [line for line in _warnings(caplog, logger) if line.startswith(opening)]
    assert lines, _warnings(caplog, logger)
    assert all(kind in line and "status 400" in line for line in lines), lines
    assert _ECHO not in caplog.text


@pytest.mark.asyncio
async def test_the_connection_test_logs_the_kind(monkeypatch, caplog) -> None:
    monkeypatch.setattr(llm_providers, "active_config", lambda: ("openai", "k", "m"))
    monkeypatch.setattr(llm_providers, "chat_completion", _refuse)

    with caplog.at_level(logging.WARNING, logger="app.services.assistant_agent"):
        ok, _message = await assistant_agent.test_connection()

    assert ok is False
    _assert_kind_not_text(caplog, "Assistant test failed (openai)")


@pytest.mark.asyncio
async def test_the_forced_final_call_logs_the_kind(monkeypatch, caplog) -> None:
    monkeypatch.setattr(llm_providers, "chat_completion", _refuse)

    with caplog.at_level(logging.WARNING, logger="app.services.assistant_agent"):
        result = await assistant_agent._force_final(
            [], system="s", provider="openai", api_key="k", model="m"
        )

    assert result is None
    _assert_kind_not_text(caplog, "Assistant forced-final call failed (openai)")


@pytest.mark.asyncio
async def test_the_agent_loop_logs_the_kind(db_session: AsyncSession, monkeypatch, caplog) -> None:
    monkeypatch.setattr(llm_providers, "chat_completion", _refuse)

    with caplog.at_level(logging.WARNING, logger="app.services.assistant_agent"):
        result = await assistant_agent._tool_loop(
            db_session, [], system="s", provider="openai", api_key="k", model="m",
            share_transactions=False, today=assistant_agent.today_local(),
        )

    assert result.provider_error is not None
    _assert_kind_not_text(caplog, "Assistant agent call failed (openai)")


@pytest.mark.asyncio
async def test_the_streamed_answer_logs_the_kind(db_session: AsyncSession, monkeypatch, caplog) -> None:
    async def _prepare(*_args: Any, **_kwargs: Any) -> tuple[list, str, bool, dict]:
        return [], "s", False, {}

    async def _loop(*_args: Any, **_kwargs: Any) -> Any:
        return assistant_agent._LoopResult(reply="The draft.", final_reached=True)

    async def _stream(*_args: Any, **_kwargs: Any) -> AsyncIterator[str]:
        raise _ProviderRefused()
        yield ""  # an async generator, as the provider's stream is

    monkeypatch.setattr(llm_providers, "active_config", lambda: ("openai", "k", "m"))
    monkeypatch.setattr(assistant_agent, "_prepare", _prepare)
    monkeypatch.setattr(assistant_agent, "_tool_loop", _loop)
    monkeypatch.setattr(assistant_agent, "_final_stream_system", lambda *_a, **_k: "s")
    monkeypatch.setattr(llm_providers, "stream_completion", _stream)

    with caplog.at_level(logging.WARNING, logger="app.services.assistant_agent"):
        events = [e async for e in assistant_agent.run_agent_stream(db_session, [], "en")]

    assert events[-1] == {"type": "done", "source": "llm"}
    _assert_kind_not_text(caplog, "Assistant streaming failed (openai)")


@pytest.mark.asyncio
async def test_the_question_parser_logs_the_kind(db_session: AsyncSession, monkeypatch, caplog) -> None:
    async def _refused(*_args: Any, **_kwargs: Any) -> str:
        raise httpx.HTTPStatusError(
            f"Client error '400 Bad Request': {_ECHO}",
            request=httpx.Request("POST", "https://provider.invalid/v1/messages"),
            response=httpx.Response(400),
        )

    monkeypatch.setattr(llm_providers, "active_config", lambda: ("openai", "k", "m"))
    monkeypatch.setattr(llm_providers, "_call_provider", _refused)

    with caplog.at_level(logging.WARNING, logger="app.services.llm_providers"):
        query = await llm_providers.parse_question_llm(
            db_session, "what did I spend?", today=assistant_agent.today_local()
        )

    assert query is None
    _assert_kind_not_text(
        caplog, "Assistant LLM call failed (openai)", "HTTPStatusError", "app.services.llm_providers"
    )


@pytest.mark.asyncio
async def test_the_digest_prose_logs_the_kind(monkeypatch, caplog) -> None:
    monkeypatch.setattr(llm_providers, "active_config", lambda: ("ollama", "http://192.0.2.10:11434", "m"))
    monkeypatch.setattr(llm_providers, "chat_completion", _refuse)
    facts = {"from": "2026-09-28", "to": "2026-10-04", "net": None, "expenses": None, "alert_count": 0}

    with caplog.at_level(logging.WARNING, logger="app.services.copilot_digest"):
        prose = await copilot_digest._prose(facts, "en")

    assert prose is None
    _assert_kind_not_text(
        caplog, "Copilot digest LLM call failed (ollama)", logger="app.services.copilot_digest"
    )


@pytest.mark.asyncio
async def test_the_insights_explanation_logs_the_kind(monkeypatch, caplog) -> None:
    """The Insights page's explanation still logged the whole exception (#2154, item 5)."""
    monkeypatch.setattr(llm_providers, "active_config", lambda: ("ollama", "http://192.0.2.10:11434", "m"))
    monkeypatch.setattr(llm_providers, "chat_completion", _refuse)
    monkeypatch.setattr(insight_why, "_CACHE", {})

    with caplog.at_level(logging.WARNING, logger="app.services.insight_why"):
        text = await insight_why.explanation({"finding": "probe"}, "en")

    assert text is None
    _assert_kind_not_text(
        caplog, "Insights explanation LLM call failed (ollama)", logger="app.services.insight_why"
    )
