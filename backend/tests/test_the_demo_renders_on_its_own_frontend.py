"""The demo exports its PDFs through its own frontend (#1360).

A template export parks its payload in the backend process that asked for it, and the render page
fetches it back from the backend ITS frontend proxies to. The demo subprocess inherited the
operator's renderer (`:3000`, whose render page asks `:8000`), so a demo export could never find
its own session. Both hops are set where the demo is spawned. The backend's is read from the
environment `main.demo_subprocess_env` builds for the subprocess; the frontend's is measured on the
source of `server.mjs` and of the helper it builds that environment with (`lib/demo-env.mjs`), the
way `test_sync_demo_gating.py` measures the bank jobs, because that spawn is reachable only through
the running server.

Both ends of a render also carry one machine token (#1636): the export posts to the demo frontend
with API_TOKEN, and the render page reads its payload back with it. The demo holds an HMAC of the
operator's token rather than the token, and `server.mjs` hands the demo frontend the same one.
"""
from __future__ import annotations

import hashlib
import hmac
import pathlib
import re

import app.main as main
from app.core.config import get_settings

_SERVER_MJS = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "server.mjs"
_DEMO_ENV_MJS = pathlib.Path(__file__).resolve().parents[2] / "frontend" / "lib" / "demo-env.mjs"


def _demo_frontend_env() -> str:
    """The demo frontend's own values: `server.mjs` spawns it with what `demoFrontendEnv` returns."""
    assert "demoFrontendEnv(process.env, demoToken)" in _SERVER_MJS.read_text(encoding="utf-8")
    source = _DEMO_ENV_MJS.read_text(encoding="utf-8")
    block = source[source.index("  return {\n    ...kept,"):]
    return block[: block.index("};")]


def _demo_frontend_port() -> str:
    port = re.search(r'DASHBOARD_PORT: "(\d+)"', _demo_frontend_env())
    assert port, "server.mjs no longer names the demo frontend's port"
    return port.group(1)


def test_the_demo_backend_sends_its_renders_to_the_demo_frontend(tmp_path: pathlib.Path) -> None:
    env = main.demo_subprocess_env(
        get_settings(),
        demo_db_url="sqlite+aiosqlite:///balance_demo.db",
        demo_dir=tmp_path / "demo",
        environ={},
    )
    port = _demo_frontend_port()
    assert env["REPORT_PDF_RENDER_URL"] == f"http://127.0.0.1:{port}/render/report-pdf"


def test_the_demo_frontend_opens_its_render_page_on_itself() -> None:
    port = _demo_frontend_port()
    assert f'RENDER_SELF_ORIGIN: "http://127.0.0.1:{port}"' in _demo_frontend_env()


def test_both_ends_of_a_demo_render_hold_one_token_and_neither_is_the_operators() -> None:
    """The backend's half is `main.demo_api_token`, the frontend's is `server.mjs`, read on its
    source: the same HMAC-SHA256, the same label, the operator's token trimmed first on both sides.
    """
    source = _SERVER_MJS.read_text(encoding="utf-8")
    assert 'const operatorToken = (process.env.API_TOKEN ?? "").trim();' in source
    assert (
        'createHmac("sha256", operatorToken).update("balance-demo-api-token").digest("hex")'
        in source
    )
    assert "API_TOKEN: demoToken," in _demo_frontend_env()

    operator = "operator-machine-token-4b7e1a9d3c6f0b2e8a5d7c1f"
    derived = main.demo_api_token(operator)
    expected = hmac.new(operator.encode("utf-8"), b"balance-demo-api-token", hashlib.sha256)
    assert derived == expected.hexdigest()
    assert derived != operator
    assert len(derived) >= 32  # the floor a production start holds API_TOKEN to
    assert main.demo_api_token(f"  {operator}\n") == derived
    # A development box without a token: the demo has none either, and its frontend lets a render
    # through outside production, as the operator's does.
    assert main.demo_api_token("") == ""


def test_the_american_demo_backend_names_its_household_in_every_render(tmp_path: pathlib.Path) -> None:
    """The demo has one frontend and two backends since #1822. A template render parks its payload
    in the backend that asked, and the render page reads it back from the backend its household
    names: the American backend's renders say `?household=us`, on both routes it posts to, and the
    Dutch backend's stay as they were (above)."""
    from app.services import report_pdf_renderer

    env = main.demo_subprocess_env(
        get_settings(),
        demo_db_url="sqlite+aiosqlite:///balance_demo_us.db",
        demo_dir=tmp_path / "demo-us",
        environ={},
        household="us",
    )
    port = _demo_frontend_port()
    assert env["REPORT_PDF_RENDER_URL"] == f"http://127.0.0.1:{port}/render/report-pdf?household=us"

    settings = get_settings()
    original = settings.REPORT_PDF_RENDER_URL
    try:
        settings.REPORT_PDF_RENDER_URL = env["REPORT_PDF_RENDER_URL"]
        assert report_pdf_renderer._resolve_template_render_url() == (
            f"http://127.0.0.1:{port}/render/report-template?household=us"
        )
        settings.REPORT_PDF_RENDER_URL = f"http://127.0.0.1:{port}/render/report-pdf"
        assert report_pdf_renderer._resolve_template_render_url() == (
            f"http://127.0.0.1:{port}/render/report-template"
        )
    finally:
        settings.REPORT_PDF_RENDER_URL = original


def test_the_demo_frontend_knows_the_american_backend_on_its_port() -> None:
    """The demo frontend's American backend is the port `main.DEMO_BACKENDS` starts it on."""
    ports = {household: port for household, port, _directory in main.DEMO_BACKENDS}
    frontend = _demo_frontend_env()
    assert f'BACKEND_URL: "http://localhost:{ports["nl"]}"' in frontend
    assert f'BACKEND_URL_US: "http://localhost:{ports["us"]}"' in frontend
