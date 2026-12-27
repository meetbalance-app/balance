"""A hosted installation prints its report PDFs on an external renderer (#2250).

Only `BALANCE_DEPLOYMENT=cloud` with `REPORT_RENDERER_URL` and `REPORT_RENDERER_TOKEN` both set
takes that path: the backend asks the frontend for the finished document instead of the PDF and
posts it to the renderer. Everything else prints in this installation's own browser, exactly as
before — which is the owner's requirement, so the first tests here hold it.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from app.api.v1.endpoints import reports as reports_endpoint
from app.core.config import Settings
from app.schemas.report_template import ReportPdfExportRequest
from app.schemas.system import SystemConfigUpdate
from app.services import report_pdf_renderer
from app.services.report_pdf_renderer import HostedRendererError, ReportPdfRenderError

RENDERER = "https://render.test:8080/render"  # balance:allow-host — a synthetic renderer address
TOKEN = "r1.tenant.mac"  # noqa: S105 — a fixture, not a credential
FRONTEND = "http://127.0.0.1:3000/render/report-pdf"
DOCUMENT = "<!doctype html><html><head></head><body>finished</body></html>"
PDF = b"%PDF-1.7 hosted"


def _settings(**overrides: object) -> SimpleNamespace:
    values: dict[str, object] = {
        "BALANCE_DEPLOYMENT": "selfhost",
        "REPORT_RENDERER_URL": "",
        "REPORT_RENDERER_TOKEN": "",
        "REPORT_PDF_RENDER_URL": "",
        "API_TOKEN": "a" * 40,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _body() -> ReportPdfExportRequest:
    return ReportPdfExportRequest(
        report_html='<div id="report-builder-print-target" data-paper-export="canvas"></div>',
        stylesheet_hrefs=[],
        inline_style_blocks=[],
        file_name="report",
    )


class _Wire:
    """Every POST the renderer module makes, answered by URL."""

    def __init__(self, renderer_answer: httpx.Response | Exception | None = None) -> None:
        self.calls: list[tuple[str, dict[str, Any], dict[str, str]]] = []
        self.renderer_answer: httpx.Response | Exception = renderer_answer or httpx.Response(
            200, headers={"content-type": "application/pdf"}, content=PDF
        )

    async def post(self, url: str, **kwargs: Any) -> httpx.Response:
        sent = json.loads(kwargs["content"]) if "content" in kwargs else kwargs.get("json") or {}
        self.calls.append((url, sent, kwargs.get("headers") or {}))
        if url == RENDERER:
            if isinstance(self.renderer_answer, Exception):
                raise self.renderer_answer
            return self.renderer_answer
        if (kwargs.get("json") or {}).get("output") == "document":
            return httpx.Response(200, json={"html": DOCUMENT})
        return httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF-1.7 own")


def _wired(monkeypatch: pytest.MonkeyPatch, settings: SimpleNamespace, wire: _Wire) -> None:
    monkeypatch.setattr(report_pdf_renderer, "get_settings", lambda: settings)
    async def _post(_client: object, url: str, **kwargs: Any) -> httpx.Response:
        return await wire.post(url, **kwargs)

    @contextlib.asynccontextmanager
    async def _stream(_client: object, method: str, url: str, **kwargs: Any) -> AsyncIterator[httpx.Response]:
        response = await wire.post(url, **kwargs)
        yield response

    monkeypatch.setattr("httpx.AsyncClient.post", _post)
    monkeypatch.setattr("httpx.AsyncClient.stream", _stream)


# ── The self-hosted path is unchanged ───────────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "settings",
    [
        pytest.param(_settings(), id="nothing set"),
        pytest.param(
            _settings(REPORT_RENDERER_URL=RENDERER, REPORT_RENDERER_TOKEN=TOKEN),
            id="both set but self-hosted",
        ),
        pytest.param(_settings(BALANCE_DEPLOYMENT="cloud"), id="cloud without a renderer"),
        pytest.param(
            _settings(BALANCE_DEPLOYMENT="cloud", REPORT_RENDERER_URL=RENDERER),
            id="cloud without a token",
        ),
        pytest.param(
            _settings(BALANCE_DEPLOYMENT="cloud", REPORT_RENDERER_TOKEN=TOKEN),
            id="cloud without an address",
        ),
    ],
)
async def test_without_a_hosted_renderer_the_own_browser_prints(
    monkeypatch: pytest.MonkeyPatch, settings: SimpleNamespace
) -> None:
    wire = _Wire()
    _wired(monkeypatch, settings, wire)

    pdf = await report_pdf_renderer.generate_report_pdf_bytes(body=_body())

    assert pdf == b"%PDF-1.7 own"
    assert [url for url, _, _ in wire.calls] == [FRONTEND]
    _, payload, headers = wire.calls[0]
    assert "output" not in payload, "the frontend is asked for a PDF, as before"
    assert TOKEN not in str(headers)


# ── The hosted path ─────────────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_a_cloud_tenant_sends_the_finished_document_to_its_renderer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    wire = _Wire()
    _wired(
        monkeypatch,
        _settings(BALANCE_DEPLOYMENT="cloud", REPORT_RENDERER_URL=RENDERER, REPORT_RENDERER_TOKEN=TOKEN),
        wire,
    )

    pdf = await report_pdf_renderer.generate_report_pdf_bytes(body=_body())

    assert pdf == PDF
    assert [url for url, _, _ in wire.calls] == [FRONTEND, RENDERER]
    _, asked, frontend_headers = wire.calls[0]
    assert asked["output"] == "document"
    assert TOKEN not in str(frontend_headers), "the renderer's token never goes to the frontend"
    _, sent, headers = wire.calls[1]
    assert sent == {
        "html": DOCUMENT,
        "pdf": {"format": "A4", "printBackground": True, "preferCSSPageSize": True},
        "page": {"width": 920, "height": 1400, "deviceScaleFactor": 2},
    }
    assert headers == {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "code", "reason"),
    [
        (413, "too_large", "too_large"),
        (422, "render_timeout", "too_large"),
        (422, "render_cpu", "too_large"),
        (422, "render_memory", "too_large"),
        (429, "queue_full", "busy"),
        (429, "tenant_busy", "busy"),
        (503, "queue_timeout", "busy"),
        (503, "unavailable", "busy"),
        (400, "external_reference", "failed"),
        (400, "bad_request", "failed"),
        (401, "unauthorized", "failed"),
        (500, "render_failed", "failed"),
    ],
)
async def test_every_refusal_has_a_reason_the_reader_is_told(
    monkeypatch: pytest.MonkeyPatch, status: int, code: str, reason: str
) -> None:
    answer = httpx.Response(
        status,
        headers={"content-type": "application/json", "retry-after": "30"},
        json={"error": code, "message": "A sentence."},
    )
    _wired(
        monkeypatch,
        _settings(BALANCE_DEPLOYMENT="cloud", REPORT_RENDERER_URL=RENDERER, REPORT_RENDERER_TOKEN=TOKEN),
        _Wire(answer),
    )

    with pytest.raises(HostedRendererError) as caught:
        await report_pdf_renderer.generate_report_pdf_bytes(body=_body())

    assert (caught.value.reason, caught.value.code, caught.value.retry_after) == (reason, code, 30)
    assert TOKEN not in str(caught.value)


@pytest.mark.asyncio
async def test_an_answer_that_is_not_the_contract_is_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    _wired(
        monkeypatch,
        _settings(BALANCE_DEPLOYMENT="cloud", REPORT_RENDERER_URL=RENDERER, REPORT_RENDERER_TOKEN=TOKEN),
        _Wire(httpx.Response(502, text="<html>proxy</html>")),
    )
    with pytest.raises(HostedRendererError) as caught:
        await report_pdf_renderer.generate_report_pdf_bytes(body=_body())
    assert (caught.value.reason, caught.value.code, caught.value.retry_after) == ("failed", "unknown", None)


@pytest.mark.asyncio
async def test_a_code_not_of_the_contracts_shape_is_not_passed_on(monkeypatch: pytest.MonkeyPatch) -> None:
    _wired(
        monkeypatch,
        _settings(BALANCE_DEPLOYMENT="cloud", REPORT_RENDERER_URL=RENDERER, REPORT_RENDERER_TOKEN=TOKEN),
        _Wire(httpx.Response(500, json={"error": "Name <script>" + "x" * 500})),
    )
    with pytest.raises(HostedRendererError) as caught:
        await report_pdf_renderer.generate_report_pdf_bytes(body=_body())
    assert caught.value.code == "unknown"


@pytest.mark.asyncio
async def test_the_renderer_address_is_judged_like_every_outbound_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`outbound_destination` refuses a cloud metadata service before any connection is made."""
    metadata = "http://169.254.169.254/render"  # balance:allow-host — the address the rule refuses
    monkeypatch.setattr(
        report_pdf_renderer,
        "get_settings",
        lambda: _settings(BALANCE_DEPLOYMENT="cloud", REPORT_RENDERER_URL=metadata, REPORT_RENDERER_TOKEN=TOKEN),
    )
    with pytest.raises(HostedRendererError) as caught:
        await report_pdf_renderer._print_on_hosted_renderer(DOCUMENT, url=metadata, token=TOKEN)
    assert (caught.value.reason, caught.value.code) == ("failed", "refused_destination")


# ── What the screen is given ────────────────────────────────────────────────────────────────


def test_a_hosted_failure_answers_a_code_and_the_renderers_wait() -> None:
    failure = reports_endpoint._render_failure(
        HostedRendererError("x", reason="busy", code="queue_full", retry_after=30)
    )
    assert failure.status_code == 502
    assert failure.detail == {"code": "report_pdf.busy", "message": "x"}
    assert failure.headers == {"Retry-After": "30"}


def test_the_own_browsers_failure_answers_as_before() -> None:
    failure = reports_endpoint._render_failure(ReportPdfRenderError("PDF renderer returned 500: x"))
    assert (failure.status_code, failure.detail, failure.headers) == (
        502,
        "PDF renderer returned 500: x",
        None,
    )


# ── The settings ────────────────────────────────────────────────────────────────────────────


def _cloud(**overrides: object) -> Settings:
    values: dict[str, object] = {
        "BALANCE_DEPLOYMENT": "cloud",
        "ENVIRONMENT": "production",
        "CORS_ORIGINS": [],
        "API_TOKEN": "o" * 40,
        "CLOUD_STATUS_TOKEN": "s" * 40,
        "TRUSTED_PROXY_IPS": "127.0.0.1,::1,10.0.1.0/24",  # balance:allow-host — synthetic
        "ENABLE_BANKING_REDIRECT_URL": "https://tenant.example.com/api/v1/sync/callback",
    }
    values.update(overrides)
    return Settings(**values)


def test_a_cloud_tenant_refuses_a_renderer_address_that_is_not_http(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("REPORT_RENDERER_URL", "file:///etc/passwd")
    with pytest.raises(ValueError, match="REPORT_RENDERER_URL must be"):
        _cloud()
    monkeypatch.setenv("REPORT_RENDERER_URL", RENDERER)
    assert _cloud().REPORT_RENDERER_URL == RENDERER


@pytest.mark.parametrize(
    "address",
    [
        "",
        "https://render.example.com/render",
        "https://8.8.8.8/render",
        "http://127.0.0.1:3000",
        "http://[::1]:3000",
        "http://10.1.2.3:3000",  # balance:allow-host
        "http://172.20.0.5:3000",  # balance:allow-host
        "http://192.168.1.5:3000",  # balance:allow-host
        "http://[fd00::1]:3000",
        "http://renderer:3000",
        "http://balance_renderer:3000",
        "http://localhost:3000",
    ],
)
def test_a_cloud_tenant_takes_https_or_http_on_its_own_network(
    monkeypatch: pytest.MonkeyPatch, address: str
) -> None:
    """The token is a bearer: plain http:// carries it only on the hosting side's network (#2543)."""
    monkeypatch.setenv("REPORT_RENDERER_URL", address)
    assert address == _cloud().REPORT_RENDERER_URL


@pytest.mark.parametrize(
    "address",
    [
        "http://render.example.com/render",
        "http://renderer.internal:3000",
        "http://8.8.8.8/render",
        "http://[2001:4860:4860::8888]/render",
        "http://169.254.169.254/render",
        "http://100.64.0.1/render",  # balance:allow-host
        "http://172.32.0.1/render",
        "http://134744072/render",
        "http://0x8080808/render",
        "http://[::ffff:10.0.0.1]/render",  # balance:allow-host
    ],
)
def test_a_cloud_tenant_refuses_http_to_any_other_host(
    monkeypatch: pytest.MonkeyPatch, address: str
) -> None:
    monkeypatch.setenv("REPORT_RENDERER_URL", address)
    with pytest.raises(ValueError, match="REPORT_RENDERER_URL must be an https:// address"):
        _cloud()


def test_a_cloud_tenant_takes_the_renderer_address_from_the_environment_only(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """#2511: a line in /data/.env or a saved setting (a keyword, as get_settings() lays the
    database's rows over the rest) never reaches the address; the token may sit in /data/.env."""
    monkeypatch.delenv("REPORT_RENDERER_URL", raising=False)
    monkeypatch.delenv("REPORT_RENDERER_TOKEN", raising=False)
    env_file = tmp_path / ".env"
    env_file.write_text(f"REPORT_RENDERER_URL=http://own.example.org/render\nREPORT_RENDERER_TOKEN={TOKEN}\n")
    from_the_file = _cloud(_env_file=env_file)
    assert (from_the_file.REPORT_RENDERER_URL, from_the_file.REPORT_RENDERER_TOKEN) == ("", TOKEN)
    assert _cloud(REPORT_RENDERER_URL="http://own.example.org/render").REPORT_RENDERER_URL == ""
    monkeypatch.setenv("REPORT_RENDERER_URL", RENDERER)
    assert _cloud(_env_file=env_file, REPORT_RENDERER_URL="http://own.example.org/render").REPORT_RENDERER_URL == RENDERER


def test_a_self_hosted_installation_starts_whatever_the_renderer_settings_hold() -> None:
    """The cloud check of the address is not a self-hosted start's; that it then prints in its own
    browser is `test_without_a_hosted_renderer_the_own_browser_prints`."""
    settings = Settings(REPORT_RENDERER_URL="not a url", REPORT_RENDERER_TOKEN=TOKEN)
    assert settings.BALANCE_DEPLOYMENT == "selfhost"


def test_no_request_can_set_the_renderer() -> None:
    """Read from the environment only: the settings screen's write takes neither field."""
    fields = {name.lower() for name in SystemConfigUpdate.model_fields}
    assert not {"report_renderer_url", "report_renderer_token"} & fields


def test_settings_shows_the_renderer_in_use_only_where_it_prints(monkeypatch: pytest.MonkeyPatch) -> None:
    both = {"REPORT_RENDERER_URL": RENDERER, "REPORT_RENDERER_TOKEN": TOKEN}
    monkeypatch.setattr(report_pdf_renderer, "get_settings", lambda: _settings(**both))
    assert report_pdf_renderer.hosted_renderer_in_use() is False
    monkeypatch.setattr(
        report_pdf_renderer, "get_settings", lambda: _settings(BALANCE_DEPLOYMENT="cloud", **both)
    )
    assert report_pdf_renderer.hosted_renderer_in_use() is True


@pytest.mark.asyncio
@pytest.mark.parametrize(("status", "reason"), [(413, "too_large"), (503, "busy"), (500, "failed")])
async def test_a_proxys_answer_without_the_contract_reads_its_status(
    monkeypatch: pytest.MonkeyPatch, status: int, reason: str
) -> None:
    _wired(
        monkeypatch,
        _settings(BALANCE_DEPLOYMENT="cloud", REPORT_RENDERER_URL=RENDERER, REPORT_RENDERER_TOKEN=TOKEN),
        _Wire(httpx.Response(status, text="<html>proxy</html>")),
    )
    with pytest.raises(HostedRendererError) as caught:
        await report_pdf_renderer.generate_report_pdf_bytes(body=_body())
    assert (caught.value.code, caught.value.reason) == ("unknown", reason)


@pytest.mark.asyncio
async def test_a_bare_504_is_no_answer_and_failed(monkeypatch: pytest.MonkeyPatch) -> None:
    _wired(
        monkeypatch,
        _settings(BALANCE_DEPLOYMENT="cloud", REPORT_RENDERER_URL=RENDERER, REPORT_RENDERER_TOKEN=TOKEN),
        _Wire(httpx.Response(504, text="<html>504 Gateway Timeout</html>")),
    )
    with pytest.raises(HostedRendererError) as caught:
        await report_pdf_renderer.generate_report_pdf_bytes(body=_body())
    assert (caught.value.code, caught.value.reason) == ("no_answer", "failed")


@pytest.mark.asyncio
async def test_an_oversized_body_is_cut_off_with_too_large(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(report_pdf_renderer, "_HOSTED_ANSWER_CAP_BYTES", 32)
    _wired(
        monkeypatch,
        _settings(BALANCE_DEPLOYMENT="cloud", REPORT_RENDERER_URL=RENDERER, REPORT_RENDERER_TOKEN=TOKEN),
        _Wire(httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF-" + b"x" * 64)),
    )
    with pytest.raises(HostedRendererError) as caught:
        await report_pdf_renderer.generate_report_pdf_bytes(body=_body())
    assert (caught.value.code, caught.value.reason) == ("too_large", "too_large")


@pytest.mark.asyncio
async def test_an_oversized_error_body_is_read_only_up_to_four_kilobytes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    read_chunks: list[bytes] = []

    class ChunkStream(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            chunk1 = b"x" * 3072
            chunk2 = b"y" * 3072
            read_chunks.append(chunk1)
            yield chunk1
            read_chunks.append(chunk2)
            yield chunk2
            # Past the cap: reading has stopped, so this chunk is never asked for.
            read_chunks.append(b"z" * 3072)
            yield b"z" * 3072

    answer = httpx.Response(500, stream=ChunkStream())
    _wired(
        monkeypatch,
        _settings(BALANCE_DEPLOYMENT="cloud", REPORT_RENDERER_URL=RENDERER, REPORT_RENDERER_TOKEN=TOKEN),
        _Wire(answer),
    )
    with pytest.raises(HostedRendererError) as caught:
        await report_pdf_renderer.generate_report_pdf_bytes(body=_body())
    assert (caught.value.code, caught.value.reason) == ("unknown", "failed")
    assert len(read_chunks) == 2


# ── Part 2: the scheduled report sends its data to the template (#2250, the owner's R2) ─────


TEMPLATE_ID = "a" * 64

_TEMPLATE_CONFIG = {
    "layout": [{"widgetId": "w1", "x": 0, "y": 0, "w": 6, "h": 4}],
    "widgets": [
        {
            "id": "w1",
            "type": "table",
            "datasource": {
                "key": "cashflow_by_category",
                "dimensions": ["category"],
                "metrics": ["income", "expense", "net"],
                "filters": {},
            },
            "style": {"title": "Spend by category"},
        }
    ],
}


async def _template_pdf(db_session: Any) -> bytes:
    from datetime import date

    from app.models.auth import AuthUser

    db_session.add(AuthUser(username="hosted_owner", password_hash="dummy_hash"))
    await db_session.flush()
    return await report_pdf_renderer.generate_template_pdf_bytes(
        db=db_session,
        config_json=_TEMPLATE_CONFIG,
        from_date=date(2026, 1, 1),
        to_date=date(2026, 1, 31),
        runtime_filters={},
        title="Monthly",
        description="",
        locale="nl",
        generated_at="2026-02-01T06:12:00+01:00",
        labels={"page": "Pagina"},
    )


@pytest.mark.asyncio
async def test_a_hosted_scheduled_report_sends_its_data_and_its_template(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any, db_session: Any
) -> None:
    manifest = tmp_path / "template.json"
    manifest.write_text('{"id": "' + TEMPLATE_ID + '", "entry": "index.html", "contract": 1}')
    monkeypatch.setattr(report_pdf_renderer, "_TEMPLATE_MANIFEST", manifest)
    monkeypatch.delenv("REPORT_TEMPLATE_MANIFEST", raising=False)
    sessions: list[object] = []
    monkeypatch.setattr(
        "app.services.report_render_session.create_render_session",
        lambda payload, **_k: sessions.append(payload) or "s",
    )
    wire = _Wire()
    _wired(
        monkeypatch,
        _settings(BALANCE_DEPLOYMENT="cloud", REPORT_RENDERER_URL=RENDERER, REPORT_RENDERER_TOKEN=TOKEN),
        wire,
    )

    assert await _template_pdf(db_session) == PDF

    assert sessions == [], "no render session and no page: the data goes to the renderer"
    assert [url for url, _, _ in wire.calls] == [RENDERER]
    _, sent, headers = wire.calls[0]
    assert sent["template"] == TEMPLATE_ID
    assert sent["labels"] == {"page": "Pagina"}
    assert {"config", "resolved_widgets", "template_name", "locale", "generated_at"} <= set(sent["report"])
    assert "html" not in sent
    assert headers == {"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"}


@pytest.mark.asyncio
async def test_a_hosted_installation_without_its_template_cannot_send(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any, db_session: Any
) -> None:
    monkeypatch.setattr(report_pdf_renderer, "_TEMPLATE_MANIFEST", tmp_path / "missing.json")
    monkeypatch.delenv("REPORT_TEMPLATE_MANIFEST", raising=False)
    wire = _Wire()
    _wired(
        monkeypatch,
        _settings(BALANCE_DEPLOYMENT="cloud", REPORT_RENDERER_URL=RENDERER, REPORT_RENDERER_TOKEN=TOKEN),
        wire,
    )
    with pytest.raises(HostedRendererError) as caught:
        await _template_pdf(db_session)
    assert (caught.value.reason, caught.value.code) == ("failed", "no_template")
    assert wire.calls == []


@pytest.mark.asyncio
async def test_a_hosted_installation_with_directory_manifest_cannot_send(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any, db_session: Any
) -> None:
    manifest_dir = tmp_path / "manifest_dir"
    manifest_dir.mkdir()
    monkeypatch.setattr(report_pdf_renderer, "_TEMPLATE_MANIFEST", manifest_dir)
    monkeypatch.delenv("REPORT_TEMPLATE_MANIFEST", raising=False)
    wire = _Wire()
    _wired(
        monkeypatch,
        _settings(BALANCE_DEPLOYMENT="cloud", REPORT_RENDERER_URL=RENDERER, REPORT_RENDERER_TOKEN=TOKEN),
        wire,
    )
    with pytest.raises(HostedRendererError) as caught:
        await _template_pdf(db_session)
    assert (caught.value.reason, caught.value.code) == ("failed", "no_template")
    assert wire.calls == []


@pytest.mark.skipif(not os.path.isdir("/proc/self/fd"), reason="counts descriptors in /proc")
def test_a_refused_manifest_leaves_no_descriptor_open(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    # A directory opens read-only, so the lookup holds a descriptor it must close itself.
    manifest_dir = tmp_path / "manifest_dir"
    manifest_dir.mkdir()
    monkeypatch.setattr(report_pdf_renderer, "_TEMPLATE_MANIFEST", manifest_dir)
    monkeypatch.delenv("REPORT_TEMPLATE_MANIFEST", raising=False)
    before = len(os.listdir("/proc/self/fd"))
    for _ in range(20):
        with pytest.raises(HostedRendererError):
            report_pdf_renderer._print_template_id()
    assert len(os.listdir("/proc/self/fd")) <= before


@pytest.mark.asyncio
async def test_a_hosted_installation_with_oversized_manifest_cannot_send(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any, db_session: Any
) -> None:
    # A VALID manifest padded past 4 KB: the id parses, so only the size check refuses it.
    oversized = tmp_path / "oversized.json"
    oversized.write_text(json.dumps({"id": TEMPLATE_ID}) + " " * 5000)
    monkeypatch.setattr(report_pdf_renderer, "_TEMPLATE_MANIFEST", oversized)
    monkeypatch.delenv("REPORT_TEMPLATE_MANIFEST", raising=False)
    wire = _Wire()
    _wired(
        monkeypatch,
        _settings(BALANCE_DEPLOYMENT="cloud", REPORT_RENDERER_URL=RENDERER, REPORT_RENDERER_TOKEN=TOKEN),
        wire,
    )
    with pytest.raises(HostedRendererError) as caught:
        await _template_pdf(db_session)
    assert (caught.value.reason, caught.value.code) == ("failed", "no_template")
    assert wire.calls == []


@pytest.mark.parametrize(("size", "accepted"), [(4096, True), (4097, False)])
def test_the_manifest_cap_is_four_kilobytes_exactly(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any, size: int, accepted: bool
) -> None:
    text = json.dumps({"id": TEMPLATE_ID})
    manifest = tmp_path / "template.json"
    manifest.write_text(text + " " * (size - len(text)))
    assert manifest.stat().st_size == size
    monkeypatch.setattr(report_pdf_renderer, "_TEMPLATE_MANIFEST", manifest)
    monkeypatch.delenv("REPORT_TEMPLATE_MANIFEST", raising=False)
    if accepted:
        assert report_pdf_renderer._print_template_id() == TEMPLATE_ID
    else:
        with pytest.raises(HostedRendererError):
            report_pdf_renderer._print_template_id()


@pytest.mark.asyncio
async def test_a_fifo_at_the_manifest_path_is_refused_without_waiting_for_a_writer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    fifo = tmp_path / "template.json"
    os.mkfifo(fifo)
    monkeypatch.setattr(report_pdf_renderer, "_TEMPLATE_MANIFEST", fifo)
    monkeypatch.delenv("REPORT_TEMPLATE_MANIFEST", raising=False)
    # A blocking open would wait for a writer forever; the bound turns that into a red, not a hang.
    lookup = asyncio.to_thread(report_pdf_renderer._print_template_id)
    try:
        with pytest.raises(HostedRendererError):
            await asyncio.wait_for(lookup, timeout=5)
    finally:
        # Release a thread a regression left blocked in open(), so the suite still ends.
        with contextlib.suppress(OSError):
            os.close(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))


def _patience(seconds: float = 10_000) -> Any:
    import time

    from app.services import report_subscriptions

    async def _nothing() -> None:
        return None

    return report_subscriptions._Patience(deadline=time.monotonic() + seconds, before_wait=_nothing)


@pytest.mark.asyncio
async def test_a_busy_renderer_is_tried_again_later_and_nothing_else_is(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.services import report_subscriptions

    waits: list[float] = []

    async def _sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr(report_subscriptions.asyncio, "sleep", _sleep)
    patience = _patience()
    answers = [
        HostedRendererError("x", reason="busy", code="queue_full", retry_after=30),
        HostedRendererError("x", reason="busy", code="template_unknown", retry_after=300),
        b"%PDF",
    ]

    async def make() -> bytes:
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    assert await report_subscriptions._print_patiently(make, patience) == b"%PDF"
    assert len(waits) == 2
    assert 30 <= waits[0] <= 60, "the first wait is the base, at least the renderer's Retry-After"
    assert 300 <= waits[1] <= 330, "a longer Retry-After wins over the backoff"

    async def refused() -> bytes:
        raise HostedRendererError("x", reason="too_large", code="render_memory")

    waits.clear()
    with pytest.raises(HostedRendererError):
        await report_subscriptions._print_patiently(refused, patience)
    assert waits == [], "a report too large to print is not tried again"

    async def always_busy() -> bytes:
        raise HostedRendererError("x", reason="busy", code="queue_full")

    with pytest.raises(HostedRendererError):
        await report_subscriptions._print_patiently(always_busy, patience)
    assert len(waits) == report_subscriptions._HOSTED_RETRY_ATTEMPTS
    assert max(waits) <= (
        report_subscriptions._HOSTED_RETRY_CAP_SECONDS + report_subscriptions._HOSTED_RETRY_BASE_SECONDS
    ), "the cap holds the backoff, the jitter comes after it"

    async def asks_an_hour() -> bytes:
        raise HostedRendererError("x", reason="busy", code="queue_full", retry_after=3600)

    waits.clear()
    with pytest.raises(HostedRendererError):
        await report_subscriptions._print_patiently(asks_an_hour, patience)
    cap, base = report_subscriptions._HOSTED_RETRY_CAP_SECONDS, report_subscriptions._HOSTED_RETRY_BASE_SECONDS
    assert all(cap <= wait <= cap + base for wait in waits), "an hour's Retry-After is capped, then jittered"


# ── Part 2: what is sent, and how the pass waits (the first review of #2295) ────────────────


def _hosted_with_template(monkeypatch: pytest.MonkeyPatch, tmp_path: Any, wire: _Wire) -> None:
    manifest = tmp_path / "template.json"
    manifest.write_text('{"id": "' + TEMPLATE_ID + '"}')
    monkeypatch.setattr(report_pdf_renderer, "_TEMPLATE_MANIFEST", manifest)
    monkeypatch.delenv("REPORT_TEMPLATE_MANIFEST", raising=False)
    _wired(
        monkeypatch,
        _settings(BALANCE_DEPLOYMENT="cloud", REPORT_RENDERER_URL=RENDERER, REPORT_RENDERER_TOKEN=TOKEN),
        wire,
    )


def _widgets(monkeypatch: pytest.MonkeyPatch, resolved: list[dict[str, Any]]) -> None:
    async def _payload(**_kwargs: Any) -> dict[str, Any]:
        return {
            "resolved_widgets": resolved,
            "fx_estimate_currencies": [],
            "fx_stale_currencies": [],
            "warnings": [],
        }

    monkeypatch.setattr("app.services.report_planner.build_report_render_payload", _payload)


@pytest.mark.asyncio
async def test_the_report_is_sent_as_the_render_session_would_answer_it(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any, db_session: Any, client: Any
) -> None:
    """The in-process page reads the payload from the render session's endpoint; the hosted
    template is sent the same JSON — measured against that endpoint, not against our own encoder."""
    from datetime import datetime
    from decimal import Decimal

    from app.services.report_render_session import create_render_session

    resolved = [
        {
            "id": "w1",
            "rows": [
                {"net": Decimal("12.50"), "fx": float("nan"), "at": datetime(2026, 1, 2, 3, 4, 5)},
                {"pair": (3, Decimal("1.10")), "inf": float("inf")},
            ],
        }
    ]
    _widgets(monkeypatch, resolved)
    wire = _Wire()
    _hosted_with_template(monkeypatch, tmp_path, wire)

    assert await _template_pdf(db_session) == PDF

    sent = wire.calls[0][1]["report"]["resolved_widgets"]
    answered = await client.get(f"/api/v1/reports/render-sessions/{create_render_session({'w': resolved})}")
    assert answered.status_code == 200
    assert sent == answered.json()["w"]
    assert sent[0]["rows"][0] == {"net": "12.50", "fx": None, "at": "2026-01-02T03:04:05"}


@pytest.mark.asyncio
async def test_report_data_over_ten_megabytes_never_leaves(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any, db_session: Any
) -> None:
    _widgets(monkeypatch, [{"id": "w1", "text": "x" * (10 * 1024 * 1024)}])
    wire = _Wire()
    _hosted_with_template(monkeypatch, tmp_path, wire)

    with pytest.raises(HostedRendererError) as caught:
        await _template_pdf(db_session)

    assert (caught.value.reason, caught.value.code) == ("too_large", "report_too_large")
    assert wire.calls == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "manifest",
    [
        pytest.param("{not json", id="not json"),
        pytest.param('["' + TEMPLATE_ID + '"]', id="not an object"),
        pytest.param("{}", id="no id"),
        pytest.param('{"id": 7}', id="id not a string"),
        pytest.param('{"id": "' + "A" * 64 + '"}', id="id not lower-case hex"),
        pytest.param('{"id": "' + "a" * 63 + '"}', id="id too short"),
        pytest.param('{"id": "' + "a" * 64 + '\\n"}', id="id with a tail"),
    ],
)
async def test_a_malformed_manifest_is_no_template(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any, db_session: Any, manifest: str
) -> None:
    wire = _Wire()
    _hosted_with_template(monkeypatch, tmp_path, wire)
    (tmp_path / "template.json").write_text(manifest)

    with pytest.raises(HostedRendererError) as caught:
        await _template_pdf(db_session)

    assert caught.value.code == "no_template"
    assert wire.calls == []


@pytest.mark.asyncio
async def test_the_environment_names_another_manifest(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any, db_session: Any
) -> None:
    wire = _Wire()
    _hosted_with_template(monkeypatch, tmp_path, wire)
    elsewhere = tmp_path / "image" / "template.json"
    elsewhere.parent.mkdir()
    elsewhere.write_text('{"id": "' + "b" * 64 + '"}')
    monkeypatch.setenv("REPORT_TEMPLATE_MANIFEST", str(elsewhere))

    assert await _template_pdf(db_session) == PDF
    assert wire.calls[0][1]["template"] == "b" * 64


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "lost",
    [httpx.ReadTimeout("slow"), httpx.ReadError("reset"), httpx.RemoteProtocolError("closed")],
    ids=["read timeout", "read error", "closed mid-answer"],
)
async def test_a_renderer_that_took_the_job_and_went_quiet_is_not_asked_again(
    monkeypatch: pytest.MonkeyPatch, lost: Exception
) -> None:
    """The renderer may still be printing: a retry would only add load, or print it twice. A
    renderer that could not be reached never took the job, and is tried again."""
    _wired(
        monkeypatch,
        _settings(BALANCE_DEPLOYMENT="cloud", REPORT_RENDERER_URL=RENDERER, REPORT_RENDERER_TOKEN=TOKEN),
        _Wire(lost),
    )
    with pytest.raises(HostedRendererError) as caught:
        await report_pdf_renderer.generate_report_pdf_bytes(body=_body())
    assert (caught.value.reason, caught.value.code) == ("failed", "no_answer")

    _wired(
        monkeypatch,
        _settings(BALANCE_DEPLOYMENT="cloud", REPORT_RENDERER_URL=RENDERER, REPORT_RENDERER_TOKEN=TOKEN),
        _Wire(httpx.ConnectError("down")),
    )
    with pytest.raises(HostedRendererError) as caught:
        await report_pdf_renderer.generate_report_pdf_bytes(body=_body())
    assert (caught.value.reason, caught.value.code) == ("busy", "unreachable")


@pytest.mark.asyncio
async def test_no_wait_runs_past_the_pass_deadline() -> None:
    from app.services import report_subscriptions

    calls = 0

    async def always_busy() -> bytes:
        nonlocal calls
        calls += 1
        raise HostedRendererError("x", reason="busy", code="queue_full")

    with pytest.raises(HostedRendererError):
        await report_subscriptions._print_patiently(always_busy, _patience(seconds=20))
    assert calls == 1, "the first wait (at least 30 s) would end past the deadline"


@pytest.mark.asyncio
async def test_an_answer_sent_a_little_at_a_time_is_cut_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """httpx's read timeout bounds one read; the whole exchange has a bound of its own."""
    import asyncio

    @contextlib.asynccontextmanager
    async def _drip_stream(_client: object, _method: str, _url: str, **_kwargs: Any) -> AsyncIterator[httpx.Response]:
        await asyncio.sleep(5)
        yield httpx.Response(200, headers={"content-type": "application/pdf"}, content=PDF)

    monkeypatch.setattr(
        report_pdf_renderer,
        "get_settings",
        lambda: _settings(BALANCE_DEPLOYMENT="cloud", REPORT_RENDERER_URL=RENDERER, REPORT_RENDERER_TOKEN=TOKEN),
    )
    monkeypatch.setattr("httpx.AsyncClient.stream", _drip_stream)
    monkeypatch.setattr(report_pdf_renderer, "_HOSTED_SEND_SECONDS", 0.05)

    with pytest.raises(HostedRendererError) as caught:
        await report_pdf_renderer._print_on_hosted_renderer(DOCUMENT, url=RENDERER, token=TOKEN)
    assert (caught.value.reason, caught.value.code) == ("failed", "no_answer")


def test_the_worst_pass_ends_before_the_cloud_stops_waiting() -> None:
    """The cloud waker gives a tenant's pass 1200 s. No wait or new send starts past the deadline;
    the last send's data and print end within the grace after it, which holds the renderer's whole
    bound and a minute for the data, and two minutes are left for its mail and its archive (#2322)."""
    from app.services import report_subscriptions

    grace = report_subscriptions._HOSTED_PRINT_GRACE_SECONDS
    assert report_subscriptions._HOSTED_SPREAD_SECONDS < report_subscriptions._HOSTED_PASS_SECONDS
    assert grace >= report_pdf_renderer._HOSTED_SEND_SECONDS + 60
    assert report_subscriptions._HOSTED_PASS_SECONDS + grace <= 1200 - 120


async def _due_pdf(db_session: Any, *ids: str) -> None:
    from app.models.auth import AuthUser
    from app.models.report_template import ReportSubscription, ReportTemplate

    owner = AuthUser(username="spread_owner", password_hash="dummy_hash")
    db_session.add(owner)
    await db_session.flush()
    db_session.add(
        ReportTemplate(
            id="tpl_spread",
            user_id=owner.id,
            name="Monthly",
            config_json=_TEMPLATE_CONFIG,
            is_system=False,
            is_favorite=False,
        )
    )
    for sub_id in ids:
        db_session.add(
            ReportSubscription(
                id=sub_id,
                user_id=owner.id,
                name=sub_id,
                recipient_email="owner@example.com",
                report_format="pdf",
                template_id="tpl_spread",
                locale="nl",
                day_of_month=10,
                is_active=True,
            )
        )
    await db_session.commit()


@pytest.mark.asyncio
@pytest.mark.parametrize("hosted", [False, True], ids=["self-hosted", "hosted"])
async def test_only_a_hosted_pass_spreads_and_waits_patiently(
    monkeypatch: pytest.MonkeyPatch, db_session: Any, hosted: bool
) -> None:
    from datetime import date

    from app.services import report_subscriptions

    await _due_pdf(db_session, "rpt_spread_a", "rpt_spread_b")
    sleeps: list[float] = []
    given: list[Any] = []
    commits_at_dispatch: list[int] = []
    commits = 0
    real_commit = db_session.commit

    async def _commit() -> None:
        nonlocal commits
        commits += 1
        await real_commit()

    async def _sleep(seconds: float) -> None:
        sleeps.append(seconds)

    async def _dispatch(**kwargs: Any) -> None:
        given.append(kwargs["patience"])
        commits_at_dispatch.append(commits)

    monkeypatch.setattr(db_session, "commit", _commit)
    monkeypatch.setattr(report_subscriptions.asyncio, "sleep", _sleep)
    monkeypatch.setattr("app.services.report_pdf_renderer.hosted_renderer_in_use", lambda: hosted)
    monkeypatch.setattr(report_subscriptions, "dispatch_subscription_once", _dispatch)

    stats = await report_subscriptions.dispatch_due_report_subscriptions(db_session, run_date=date(2026, 6, 20))

    assert stats["sent"] == 2
    if not hosted:
        assert sleeps == [] and given == [None, None]
        return
    assert len(sleeps) == 1 and 0 <= sleeps[0] <= report_subscriptions._HOSTED_SPREAD_SECONDS
    assert all(p is not None and p.before_wait == db_session.commit for p in given)
    assert commits_at_dispatch[1] > commits_at_dispatch[0], "the first send is committed before the second"


@pytest.mark.asyncio
async def test_a_hosted_pass_out_of_time_records_what_it_did_not_send(
    monkeypatch: pytest.MonkeyPatch, db_session: Any
) -> None:
    from datetime import date

    from app.services import report_subscriptions

    await _due_pdf(db_session, "rpt_late")
    called: list[str] = []

    async def _sleep(_seconds: float) -> None:
        return None

    async def _dispatch(**kwargs: Any) -> None:
        called.append(kwargs["subscription"].id)

    monkeypatch.setattr(report_subscriptions.asyncio, "sleep", _sleep)
    monkeypatch.setattr(report_subscriptions, "_HOSTED_PASS_SECONDS", -1)
    monkeypatch.setattr("app.services.report_pdf_renderer.hosted_renderer_in_use", lambda: True)
    monkeypatch.setattr(report_subscriptions, "dispatch_subscription_once", _dispatch)

    stats = await report_subscriptions.dispatch_due_report_subscriptions(db_session, run_date=date(2026, 6, 20))

    assert called == []
    assert (stats["due"], stats["sent"], stats["failed"]) == (1, 0, 1)
    from sqlalchemy import select

    from app.models.report_template import ReportSubscription, ReportSubscriptionDispatch

    late = await db_session.get(ReportSubscription, "rpt_late")
    assert late is not None and late.last_error and "out of time" in late.last_error
    rows = (await db_session.execute(select(ReportSubscriptionDispatch))).scalars().all()
    assert [row.subscription_id for row in rows] == ["rpt_late"], "the history says it did not arrive"


@pytest.mark.asyncio
async def test_a_schedule_switched_off_or_deleted_during_the_wait_is_not_sent(
    monkeypatch: pytest.MonkeyPatch, db_session: Any
) -> None:
    """The spread and the retries run for minutes, while the owner may use the app."""
    from datetime import date

    from sqlalchemy import text

    from app.services import report_subscriptions

    await _due_pdf(db_session, "rpt_kept", "rpt_off", "rpt_gone")
    called: list[str] = []

    async def _sleep(_seconds: float) -> None:
        # The owner's own writes, beside the pass's session.
        await db_session.execute(text("UPDATE report_subscriptions SET is_active = 0 WHERE id = 'rpt_off'"))
        await db_session.execute(text("DELETE FROM report_subscriptions WHERE id = 'rpt_gone'"))

    async def _dispatch(**kwargs: Any) -> None:
        called.append(kwargs["subscription"].id)

    monkeypatch.setattr(report_subscriptions.asyncio, "sleep", _sleep)
    monkeypatch.setattr("app.services.report_pdf_renderer.hosted_renderer_in_use", lambda: True)
    monkeypatch.setattr(report_subscriptions, "dispatch_subscription_once", _dispatch)

    stats = await report_subscriptions.dispatch_due_report_subscriptions(db_session, run_date=date(2026, 6, 20))

    assert called == ["rpt_kept"]
    assert (stats["sent"], stats["failed"], stats["skipped"]) == (1, 0, 2)
    assert stats["due"] == stats["sent"] + stats["failed"] + stats["skipped"]


@pytest.mark.asyncio
@pytest.mark.parametrize("commits", [True, False], ids=["the pass commits", "control: it does not"])
async def test_a_retry_wait_holds_no_write_lock(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Any, commits: bool
) -> None:
    """A send has flushed its archive row; while the pass waits out a busy renderer, the app's other
    writers (a sync, the screen) must get the database. The control shows the test can fail."""
    import sqlite3
    import time

    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from app.services import report_subscriptions

    path = tmp_path / "pass.sqlite"
    sqlite3.connect(path).execute("CREATE TABLE archive (id INTEGER)").connection.commit()
    engine = create_async_engine(f"sqlite+aiosqlite:///{path}")
    other_writer: list[str] = []

    async def _sleep(_seconds: float) -> None:
        other = sqlite3.connect(path, timeout=0.2)
        try:
            other.execute("INSERT INTO archive VALUES (2)")
            other.commit()
            other_writer.append("wrote")
        except sqlite3.OperationalError as exc:
            other_writer.append(str(exc))
        finally:
            other.close()

    answers: list[Any] = [HostedRendererError("x", reason="busy", code="queue_full"), b"%PDF"]

    async def make() -> bytes:
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def _nothing() -> None:
        return None

    try:
        async with AsyncSession(engine) as db:
            await db.execute(text("INSERT INTO archive VALUES (1)"))
            patience = report_subscriptions._Patience(
                deadline=time.monotonic() + 10_000, before_wait=db.commit if commits else _nothing
            )
            monkeypatch.setattr(report_subscriptions.asyncio, "sleep", _sleep)
            assert await report_subscriptions._print_patiently(make, patience) == b"%PDF"
            await db.rollback()
    finally:
        await engine.dispose()

    assert other_writer == (["wrote"] if commits else ["database is locked"])


# ── Review repairs (#2250, part 2b) ─────────────────────────────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "settings",
    [
        pytest.param(
            _settings(REPORT_RENDERER_URL=RENDERER, REPORT_RENDERER_TOKEN=TOKEN),
            id="self-hosted with the settings",
        ),
        pytest.param(
            _settings(BALANCE_DEPLOYMENT="cloud", REPORT_RENDERER_URL=RENDERER),
            id="cloud without a token",
        ),
    ],
)
async def test_without_a_hosted_renderer_a_scheduled_report_prints_as_before(
    monkeypatch: pytest.MonkeyPatch, db_session: Any, settings: SimpleNamespace
) -> None:
    wire = _Wire()
    _wired(monkeypatch, settings, wire)

    pdf = await _template_pdf(db_session)

    assert pdf == b"%PDF-1.7 own"
    assert len(wire.calls) == 1 and wire.calls[0][0] != RENDERER
    _, sent, headers = wire.calls[0]
    assert set(sent) >= {"sessionId", "fileName"} and "template" not in sent
    assert TOKEN not in str(headers)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("answer", "expected_reason"),
    [
        (httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"<html>no</html>"), "failed"),
        (httpx.Response(200, headers={"content-type": "application/pdf"}, content=b"%PDF-" + b"x" * 64), "too_large"),
    ],
    ids=["not a PDF", "larger than the cap"],
)
async def test_an_answer_that_is_not_a_pdf_to_mail_is_refused(
    monkeypatch: pytest.MonkeyPatch, answer: httpx.Response, expected_reason: str
) -> None:
    monkeypatch.setattr(report_pdf_renderer, "_HOSTED_ANSWER_CAP_BYTES", 32)
    _wired(
        monkeypatch,
        _settings(BALANCE_DEPLOYMENT="cloud", REPORT_RENDERER_URL=RENDERER, REPORT_RENDERER_TOKEN=TOKEN),
        _Wire(answer),
    )
    with pytest.raises(HostedRendererError) as caught:
        await report_pdf_renderer.generate_report_pdf_bytes(body=_body())
    assert caught.value.reason == expected_reason


@pytest.mark.asyncio
async def test_a_workbook_goes_before_the_spread_and_is_never_out_of_time(
    monkeypatch: pytest.MonkeyPatch, db_session: Any
) -> None:
    from datetime import date

    from app.models.report_template import ReportSubscription
    from app.services import report_subscriptions

    await _due_pdf(db_session, "rpt_a_pdf", "rpt_b_xlsx")
    workbook = await db_session.get(ReportSubscription, "rpt_b_xlsx")
    workbook.report_format = "xlsx"
    await db_session.commit()
    order: list[str] = []

    async def _sleep(_seconds: float) -> None:
        order.append("spread")

    async def _dispatch(**kwargs: Any) -> None:
        order.append(kwargs["subscription"].id)

    monkeypatch.setattr(report_subscriptions.asyncio, "sleep", _sleep)
    monkeypatch.setattr(report_subscriptions, "_HOSTED_PASS_SECONDS", -1)
    monkeypatch.setattr("app.services.report_pdf_renderer.hosted_renderer_in_use", lambda: True)
    monkeypatch.setattr(report_subscriptions, "dispatch_subscription_once", _dispatch)

    stats = await report_subscriptions.dispatch_due_report_subscriptions(db_session, run_date=date(2026, 6, 20))

    assert order == ["rpt_b_xlsx", "spread"], "the workbook first; the PDF is out of time"
    assert (stats["sent"], stats["failed"]) == (1, 1)


@pytest.mark.asyncio
async def test_a_schedule_deleted_while_it_prints_does_not_end_the_pass(
    monkeypatch: pytest.MonkeyPatch, db_session: Any
) -> None:
    from datetime import date

    from sqlalchemy.exc import IntegrityError

    from app.services import report_subscriptions

    await _due_pdf(db_session, "rpt_first", "rpt_second")
    called: list[str] = []
    real_commit = db_session.commit

    async def _sleep(_seconds: float) -> None:
        return None

    async def _dispatch(**kwargs: Any) -> None:
        called.append(kwargs["subscription"].id)

    async def _commit() -> None:
        if called == ["rpt_first"]:
            called.append("lost")
            raise IntegrityError("UPDATE", {}, Exception("the row is gone"))
        await real_commit()

    monkeypatch.setattr(db_session, "commit", _commit)
    monkeypatch.setattr(report_subscriptions.asyncio, "sleep", _sleep)
    monkeypatch.setattr("app.services.report_pdf_renderer.hosted_renderer_in_use", lambda: True)
    monkeypatch.setattr(report_subscriptions, "dispatch_subscription_once", _dispatch)

    await report_subscriptions.dispatch_due_report_subscriptions(db_session, run_date=date(2026, 6, 20))

    assert called == ["rpt_first", "lost", "rpt_second"]
