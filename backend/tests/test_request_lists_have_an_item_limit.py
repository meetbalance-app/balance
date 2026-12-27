"""The PDF export's style lists and the copilot's messages have an item limit (#2113, item 7).

`stylesheet_hrefs` and `inline_style_blocks` were read item by item and only then cut to 32 and 40,
and `messages` had no limit at all, so only the 16 MB body limit bounded how many items a request
made the server build and walk. Each list now refuses a count far past what it uses with 422. The
style lists stop at 256 and are still cut to 32 and 40: the report builder sends every stylesheet
and style block of its page, and a refusal at the cut would turn a page with more into a failed
export. The cloud copilot reads at most the last 16 messages, and 64 leaves room for a client that
sends its whole conversation.
"""
from __future__ import annotations

import pytest
from httpx import AsyncClient
from pydantic import ValidationError

from app.schemas.assistant import AssistantChatRequest
from app.schemas.report_template import ReportPdfExportRequest

pytestmark = pytest.mark.asyncio

_HTML = "<div id='report-builder-print-target'>report</div>"


def _export(**lists: list[str]) -> dict:
    return {"report_html": _HTML, "file_name": "balance-report", **lists}


@pytest.mark.parametrize(
    ("field", "item"),
    [("stylesheet_hrefs", "https://balance.example.com/a.css"), ("inline_style_blocks", "p{}")],
)
async def test_a_thousand_style_items_are_refused(client: AsyncClient, field: str, item: str) -> None:
    resp = await client.post("/api/v1/reports/export", json=_export(**{field: [item] * 1000}))
    assert resp.status_code == 422, resp.text
    assert field in resp.text


async def test_ten_thousand_messages_are_refused(client: AsyncClient) -> None:
    messages = [{"role": "user", "content": "hi"}] * 10_000
    resp = await client.post("/api/v1/assistant/chat", json={"messages": messages})
    assert resp.status_code == 422, resp.text
    assert "messages" in resp.text


@pytest.mark.parametrize(("field", "used"), [("stylesheet_hrefs", 32), ("inline_style_blocks", 40)])
async def test_the_style_lists_take_a_full_page_and_use_what_the_export_renders(
    field: str, used: int
) -> None:
    item = "https://balance.example.com/a.css" if field == "stylesheet_hrefs" else "p{}"
    taken = ReportPdfExportRequest.model_validate(_export(**{field: [item] * 256}))
    assert len(getattr(taken, field)) == used
    with pytest.raises(ValidationError):
        ReportPdfExportRequest.model_validate(_export(**{field: [item] * 257}))


async def test_the_messages_take_a_whole_conversation() -> None:
    message = {"role": "user", "content": "hi"}
    assert len(AssistantChatRequest.model_validate({"messages": [message] * 64}).messages) == 64
    with pytest.raises(ValidationError):
        AssistantChatRequest.model_validate({"messages": [message] * 65})
