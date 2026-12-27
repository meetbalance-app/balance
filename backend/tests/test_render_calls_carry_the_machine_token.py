"""The backend proves itself to the frontend's `/render/*` routes with the machine token (#1351)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services import report_pdf_renderer


def test_the_render_headers_carry_the_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(report_pdf_renderer, "get_settings", lambda: SimpleNamespace(API_TOKEN="t" * 40))
    assert report_pdf_renderer._render_headers() == {"Authorization": "Bearer " + "t" * 40}


def test_no_token_sends_no_header(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(report_pdf_renderer, "get_settings", lambda: SimpleNamespace(API_TOKEN=""))
    assert report_pdf_renderer._render_headers() == {}
