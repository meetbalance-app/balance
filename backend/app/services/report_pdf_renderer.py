from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import stat
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx
from pydantic import TypeAdapter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import jsonsafe, region
from app.core.config import get_settings
from app.core.timezone import local_tz
from app.schemas.report_template import ReportPdfExportRequest
from app.services import outbound_destination

logger = logging.getLogger(__name__)


class ReportPdfRenderError(RuntimeError):
    """Raised when Playwright PDF rendering fails."""


class HostedRendererError(ReportPdfRenderError):
    """The hosted renderer did not print the report (#2250).

    `reason` is what the reader is told, in their own language: ``too_large`` (the report does not
    fit the renderer's budget, so a smaller one will print), ``busy`` (try again in a minute) or
    ``failed``. `code` is the renderer's own word for it, for the log; `retry_after` its
    ``Retry-After`` in seconds, when it gave one.
    """

    def __init__(self, message: str, *, reason: str, code: str, retry_after: int | None = None) -> None:
        super().__init__(message)
        self.reason = reason
        self.code = code
        self.retry_after = retry_after


#: The renderer's error codes, by what the reader is told. Anything else is ``failed``.
_TOO_LARGE = frozenset({"too_large", "render_timeout", "render_cpu", "render_memory"})
# `template_unknown`: the renderer does not hold this installation's print template yet — a rollout
# the renderer has not caught up with, which a later attempt outlives.
_BUSY = frozenset({"queue_full", "tenant_busy", "queue_timeout", "unavailable", "template_unknown"})
#: The most report data a scheduled send posts (#2250, part 2); the renderer's own cap is 25 MB.
_REPORT_CAP_BYTES = 10 * 1024 * 1024
#: Where the print template this installation was built with names itself (`npm run
#: build:print-template` in the frontend): its id is what the renderer holds templates by. The
#: environment's `REPORT_TEMPLATE_MANIFEST` names another place, for an image that keeps the built
#: template outside the source tree.
_TEMPLATE_MANIFEST = Path(__file__).resolve().parents[3] / "frontend" / "print-template" / "template.json"
_TEMPLATE_ID = re.compile(r"[0-9a-f]{64}")
#: The largest manifest read; the real one is about 110 bytes (id, entry, contract).
_TEMPLATE_MANIFEST_CAP_BYTES = 4096
#: The page and print settings the in-process path prints with (`newPdfPage` and
#: `finishReportPdf` in the frontend's `lib/report-pdf-finish.ts`), so both make the same file.
_HOSTED_PDF = {"format": "A4", "printBackground": True, "preferCSSPageSize": True}
#: The whole exchange with the renderer, however its answer arrives: httpx's `read` bounds one read,
#: not a body sent a little at a time, and the scheduled pass budgets for this (#2250).
_HOSTED_SEND_SECONDS = 180.0
#: The largest PDF this installation mails from the renderer; a bigger answer, or one that does
#: not start as a PDF, is refused instead of mailed (#2250). The answer is read as a stream and
#: reading stops above the cap, so a larger one never sits in memory whole (#2524).
_HOSTED_ANSWER_CAP_BYTES = 50 * 1024 * 1024
#: How much of an error answer is read: enough for the renderer's JSON error word (#2524).
_ERROR_CAP_BYTES = 4096
#: How the render session's endpoint answers its payload (`-> dict[str, Any]`, which FastAPI
#: serialises through pydantic's JSON mode): the hosted path encodes the report the same way.
_REPORT_JSON: TypeAdapter[dict[str, Any]] = TypeAdapter(dict[str, Any])
_HOSTED_PAGE = {"width": 920, "height": 1400, "deviceScaleFactor": 2}


def _hosted_renderer() -> tuple[str, str] | None:
    """The hosted renderer's address and token, or None: print in this installation's browser.

    ONLY A CLOUD TENANT WITH BOTH SET (#2250). A self-hosted installation prints exactly as it
    always did, whatever its `.env` says; so does a tenant the hosting side gave no token yet.
    """
    settings = get_settings()
    url = settings.REPORT_RENDERER_URL.strip()
    token = settings.REPORT_RENDERER_TOKEN.strip()
    if settings.BALANCE_DEPLOYMENT != "cloud" or not url or not token or not _is_http_url(url):
        return None
    return url, token


def _print_template_id() -> str:
    """The id of the print template this installation was built with, which the renderer draws a
    scheduled report with. A hosted installation without one cannot send a scheduled PDF: the build
    that made it left the template out, which the operator has to see."""
    path = Path(os.environ.get("REPORT_TEMPLATE_MANIFEST") or _TEMPLATE_MANIFEST)
    try:
        # One open, then the checks on what it opened: a regular file of at most 4 KB. Non-blocking,
        # so a FIFO at the path cannot hang the scheduled pass; the read stops past 4 KB, so a file
        # swapped or grown after the check is never read whole.
        # The descriptor is closed here on every path (a directory, too, opens read-only).
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        try:
            raw: bytes | None = None
            if stat.S_ISREG(os.fstat(fd).st_mode):
                chunks: list[bytes] = []
                left = _TEMPLATE_MANIFEST_CAP_BYTES + 1
                while left > 0 and (chunk := os.read(fd, left)):
                    chunks.append(chunk)
                    left -= len(chunk)
                raw = b"".join(chunks)
        finally:
            os.close(fd)
        if raw is None or len(raw) > _TEMPLATE_MANIFEST_CAP_BYTES:
            template_id = None
        else:
            manifest = json.loads(raw.decode("utf-8"))
            template_id = manifest.get("id") if isinstance(manifest, dict) else None
    except (OSError, ValueError):
        template_id = None
    if not isinstance(template_id, str) or not _TEMPLATE_ID.fullmatch(template_id):
        logger.error("No print template id at %s: scheduled PDFs cannot be printed", path)
        raise HostedRendererError(
            "This installation carries no print template", reason="failed", code="no_template"
        )
    return template_id


def hosted_renderer_in_use() -> bool:
    """Whether reports print on the hosted renderer (Settings → External services)."""
    return _hosted_renderer() is not None


def _retry_after(response: httpx.Response) -> int | None:
    try:
        return max(0, int(response.headers.get("retry-after", "")))
    except ValueError:
        return None


async def _print_on_hosted_renderer(html: str, *, url: str, token: str) -> bytes:
    """Post one finished, self-contained document to the hosted renderer and return its PDF."""
    return await _send_to_hosted_renderer({"html": html}, url=url, token=token)


async def _send_to_hosted_renderer(
    job: dict[str, Any], *, url: str, token: str, cap_bytes: int | None = None
) -> bytes:
    """Post one job to the hosted renderer — a finished document (`html`) or a report's data for
    its print template (`template`, `report`) — and return the PDF.

    The body is serialised here, once: what `cap_bytes` measures is what is sent. A job must hold
    JSON's own types and finite numbers only (`allow_nan=False` refuses anything else).

    The address is judged like every other place this backend sends to (`outbound_destination`):
    never a cloud metadata service, never this installation's own ports. It is the hosting side's
    address (`hosting_side`: the environment's, on the tenant's own network), so the cloud rule that
    holds a tenant's own destinations to the public internet (#2244) leaves it. The token goes only in
    the header; the log carries the renderer's code and the size, never the document.
    """
    body = json.dumps(
        {**job, "pdf": _HOSTED_PDF, "page": _HOSTED_PAGE},
        ensure_ascii=False,
        allow_nan=False,
        separators=(",", ":"),
    ).encode("utf-8")
    if cap_bytes is not None and len(body) > cap_bytes:
        logger.warning("Report too large for the hosted renderer (%d bytes)", len(body))
        raise HostedRendererError(
            "The report's data is larger than a print takes", reason="too_large", code="report_too_large"
        )
    timeout = httpx.Timeout(connect=10.0, read=120.0, write=60.0, pool=10.0)
    try:
        async with httpx.AsyncClient(
            timeout=timeout, transport=outbound_destination.judged_transport(hosting_side=True), follow_redirects=False
        ) as client:
            async with asyncio.timeout(_HOSTED_SEND_SECONDS):
                async with client.stream(
                    "POST",
                    url,
                    content=body,
                    headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                ) as response:
                    content_type = response.headers.get("content-type", "").lower()
                    max_read = _HOSTED_ANSWER_CAP_BYTES if response.status_code == 200 else _ERROR_CAP_BYTES
                    body_chunks: list[bytes] = []
                    total_bytes = 0
                    oversized = False

                    async for chunk in response.aiter_bytes():
                        total_bytes += len(chunk)
                        if total_bytes > max_read:
                            allowed = max_read - (total_bytes - len(chunk))
                            if allowed > 0:
                                body_chunks.append(chunk[:allowed])
                            oversized = True
                            break
                        body_chunks.append(chunk)

                    if oversized and response.status_code == 200:
                        logger.warning("Hosted renderer answer exceeded size cap (%d bytes)", total_bytes)
                        raise HostedRendererError(
                            "The report renderer answered too large",
                            reason="too_large",
                            code="too_large",
                        )

                    raw_body = b"".join(body_chunks)
    except outbound_destination.RefusedDestination as exc:
        logger.warning("Hosted renderer refused by the outbound rules: %s", exc)
        raise HostedRendererError(
            "The report renderer's address is not allowed", reason="failed", code="refused_destination"
        ) from exc
    except (httpx.ReadTimeout, httpx.ReadError, httpx.RemoteProtocolError, TimeoutError) as exc:
        # The renderer took the job and gave no answer: it may still be printing it, so a second
        # attempt would only add to its load, or print it twice. Not tried again.
        logger.error("Hosted renderer gave no answer: %s", type(exc).__name__)
        raise HostedRendererError(
            "The report renderer gave no answer", reason="failed", code="no_answer"
        ) from exc
    except httpx.HTTPError as exc:
        # An error, not a warning: a name that never resolves is a setup fault the reader is told
        # to wait out, so the operator has to see it.
        logger.error("Hosted renderer unreachable: %s", type(exc).__name__)
        raise HostedRendererError(
            "The report renderer could not be reached", reason="busy", code="unreachable"
        ) from exc

    if (
        response.status_code == 200
        and "application/pdf" in content_type
        and raw_body.startswith(b"%PDF-")
    ):
        logger.info("Printed report PDF on the hosted renderer (%d bytes)", len(raw_body))
        return raw_body

    code = "unknown"
    try:
        answer = json.loads(raw_body.decode("utf-8"))
        given = answer.get("error") if isinstance(answer, dict) else None
        # Only a word of the contract's shape reaches the log and the screen's detail.
        if isinstance(given, str) and re.fullmatch(r"[a-z_]{1,40}", given):
            code = given
    except (ValueError, UnicodeDecodeError):
        pass
    if code in _TOO_LARGE or (code == "unknown" and response.status_code in {413, 422}):
        reason = "too_large"
    elif code in _BUSY or (code == "unknown" and response.status_code in {429, 503}):
        # A proxy in front of the renderer answers these without the renderer's JSON.
        reason = "busy"
    elif code == "unknown" and response.status_code == 504:
        code = "no_answer"
        reason = "failed"
    else:
        reason = "failed"
    logger.warning("Hosted renderer refused the report: %s %s", response.status_code, code)
    raise HostedRendererError(
        f"The report renderer answered {response.status_code} {code}",
        reason=reason,
        code=code,
        retry_after=_retry_after(response),
    )


def _is_http_url(value: str) -> bool:
    try:
        parsed = urlparse(value)
    except Exception:  # noqa: BLE001 — a value that cannot be parsed is not an http URL
        return False
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _render_headers() -> dict[str, str]:
    """The machine token the frontend's `/render/*` routes ask for (#1351).

    Those routes run inside the frontend and accept only a caller that carries `API_TOKEN`, which
    this backend holds and a browser never does.
    """
    token = get_settings().API_TOKEN.strip()
    return {"Authorization": f"Bearer {token}"} if token else {}


def _resolve_render_url() -> str:
    """The frontend Playwright renderer URL. Use the configured value, else the loopback
    frontend on this host. NEVER derive it from request headers (Host/Origin/X-Forwarded-*) —
    that let a request forge the renderer target (SSRF)."""
    configured = get_settings().REPORT_PDF_RENDER_URL.strip()
    if configured and _is_http_url(configured):
        return configured
    # NOTE: this lives OUTSIDE /api/* on purpose — the frontend proxies /api/* to the
    # backend, so an /api/... renderer path would be forwarded straight back here (404).
    return "http://127.0.0.1:3000/render/report-pdf"


def _to_frontend_payload(body: ReportPdfExportRequest) -> dict[str, object]:
    return {
        "reportHtml": body.report_html,
        "stylesheetHrefs": body.stylesheet_hrefs,
        "inlineStyleBlocks": body.inline_style_blocks,
        "fileName": body.file_name,
        "exportProfile": body.export_profile,
    }


async def generate_report_pdf_bytes(*, body: ReportPdfExportRequest) -> bytes:
    """Generate PDF bytes by delegating to the frontend Playwright route.

    On a cloud tenant with a hosted renderer (#2250) the same route composes the finished
    document instead of printing it, and the hosted renderer prints that.
    """
    render_url = _resolve_render_url()
    payload = _to_frontend_payload(body)
    hosted = _hosted_renderer()
    if hosted is not None:
        document = await _fetch_finished_document(render_url, payload)
        return await _print_on_hosted_renderer(document, url=hosted[0], token=hosted[1])

    timeout = httpx.Timeout(connect=10.0, read=90.0, write=30.0, pool=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            response = await client.post(render_url, json=payload, headers=_render_headers())
        except httpx.HTTPError as exc:  # pragma: no cover - exercised as integration concern
            raise ReportPdfRenderError(f"Could not reach PDF renderer at {render_url}") from exc

    if response.status_code != 200:
        detail = response.text.strip()
        if len(detail) > 240:
            detail = f"{detail[:237]}..."
        raise ReportPdfRenderError(
            f"PDF renderer returned {response.status_code}: {detail or 'unknown error'}"
        )

    content_type = response.headers.get("content-type", "")
    if "application/pdf" not in content_type.lower():
        raise ReportPdfRenderError("PDF renderer returned a non-PDF response")

    pdf_bytes = response.content
    if not pdf_bytes:
        raise ReportPdfRenderError("PDF renderer returned an empty document")

    logger.info("Generated report PDF via %s (%d bytes)", render_url, len(pdf_bytes))
    return pdf_bytes


async def _fetch_finished_document(render_url: str, payload: dict[str, object]) -> str:
    """The document the frontend would print, finished — fonts, styles and the page rule inside
    it — without launching a browser (`"output": "document"`, #2250)."""
    timeout = httpx.Timeout(connect=10.0, read=60.0, write=30.0, pool=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            response = await client.post(
                render_url, json={**payload, "output": "document"}, headers=_render_headers()
            )
        except httpx.HTTPError as exc:  # pragma: no cover - integration concern
            raise ReportPdfRenderError(f"Could not reach PDF renderer at {render_url}") from exc
    document: object = None
    if response.status_code == 200:
        try:
            answer = response.json()
        except ValueError:
            answer = None
        document = answer.get("html") if isinstance(answer, dict) else None
    if not isinstance(document, str) or not document:
        detail = response.text.strip()
        if len(detail) > 240:
            detail = f"{detail[:237]}..."
        raise ReportPdfRenderError(
            f"PDF renderer returned {response.status_code}: {detail or 'no document'}"
        )
    return document


def _resolve_template_render_url() -> str:
    """The headless template render route — same origin as the on-demand renderer, and the same
    query: the American demo backend names its household there (#1822), and the one demo frontend
    fetches the render payload from the backend that household names."""
    parsed = urlparse(_resolve_render_url())
    query = f"?{parsed.query}" if parsed.query else ""
    return f"{parsed.scheme}://{parsed.netloc}/render/report-template{query}"


async def fetch_period_label(*, from_date: date, to_date: date, locale: str) -> str | None:
    """The window the way the sheet's head writes it (`1–31 augustus 2026`), in `locale`."""
    words = await fetch_period_words(from_date=from_date, to_date=to_date, locale=locale)
    return words.get("label") if words else None


def _as_local(moment: datetime) -> datetime:
    """A naive value is UTC (the convention of `now_utc()`); an aware one is what it says."""
    aware = moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)
    return aware.astimezone(local_tz())


async def fetch_period_words(
    *,
    from_date: date,
    to_date: date,
    locale: str,
    generated_at: datetime | None = None,
    rhythm: str | None = None,
) -> dict[str, str] | None:
    """The window the way the sheet's head writes it (`label`), and — when a moment and a rhythm
    are given — the mail's one line (`bodyLine`, her section 24: "Je maandelijkse rapport uit
    Balance. Cijfers bijgewerkt op 1 september 06:12."), both in `locale`.

    Every translation in this app lives in the client, so the one sentence the backend composes
    about a report — the scheduled send's subject — asks the frontend for its window rather than
    keeping a month table of its own. `None` when the frontend cannot be reached or answers
    something else: the caller falls back to the ISO window rather than hold a delivery back
    over a label. Measured 13 September (status readers, section 24 row 90): the subject carried
    `2026-08-01 - 2026-08-31`, which R13 forbids in front of a reader.
    """
    parsed = urlparse(_resolve_render_url())
    url = f"{parsed.scheme}://{parsed.netloc}/render/period-label"
    timeout = httpx.Timeout(connect=5.0, read=10.0, write=5.0, pool=5.0)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                url,
                headers=_render_headers(),
                json={
                    "from": from_date.isoformat(),
                    "to": to_date.isoformat(),
                    "locale": locale,
                    # THE MOMENT AS AN INSTANT, AND THE READER'S CLOCK BESIDE IT. The dispatcher
                    # keeps `generated_at` the way every audit column does — naive UTC — so the
                    # value carries its offset and the zone travels by name: the route sets the
                    # line in the reader's clock whatever clock the process runs on.
                    **({"generatedAt": _as_local(generated_at).isoformat()} if generated_at else {}),
                    **({"timeZone": local_tz().key} if generated_at else {}),
                    # The installation's country writes the dates, the language the words (#1799).
                    "country": region.installation_country(),
                    "countryChosen": region.country_chosen(),
                    **({"rhythm": rhythm} if rhythm else {}),
                },
            )
    except httpx.HTTPError:
        logger.warning("Period label unavailable: could not reach %s", url)
        return None
    if response.status_code != 200:
        logger.warning("Period label unavailable: %s returned %s", url, response.status_code)
        return None
    try:
        payload = response.json()
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    words = {
        key: value
        for key, value in payload.items()
        if key in ("label", "bodyLine") and isinstance(value, str) and value.strip()
    }
    return words if "label" in words else None


async def fetch_workbook_words(
    *,
    widgets: Sequence[Mapping[str, Any]],
    titles: Mapping[str, str],
    locale: str,
) -> dict[str, dict[str, str]] | None:
    """The workbook's own words (`labels`) and its sheet names (`titles`), in `locale` (#1790).

    The export sends the reader's words with the request (#1782); a scheduled workbook has no
    reader at a keyboard, so the dispatcher asks the frontend for the same words, which the same
    function writes (`workbook-labels.ts`). Only the NAMES in a block's rows travel: a cell that is
    not text goes as null, which is all the words need (a column's key, a name's spelling, how many
    rows the slice holds) and keeps a withheld NaN off the wire. `None` when the frontend cannot be
    reached or answers something else: the workbook then keeps its English, as the period label
    keeps its ISO window, rather than hold a delivery back over its words.
    """
    parsed = urlparse(_resolve_render_url())
    url = f"{parsed.scheme}://{parsed.netloc}/render/workbook-labels"
    timeout = httpx.Timeout(connect=5.0, read=10.0, write=5.0, pool=5.0)
    blocks = [
        {
            "widget_id": str(widget.get("widget_id", "")),
            "widget_type": str(widget.get("widget_type", "")),
            "total_rows": widget.get("total_rows") if isinstance(widget.get("total_rows"), int) else None,
            "dataset": [
                {str(key): value if isinstance(value, str) else None for key, value in row.items()}
                for row in widget.get("dataset") or []
                if isinstance(row, Mapping)
            ],
        }
        for widget in widgets
    ]
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                url,
                headers=_render_headers(),
                json={"locale": locale, "titles": dict(titles), "widgets": blocks},
            )
    except httpx.HTTPError:
        logger.warning("Workbook words unavailable: could not reach %s", url)
        return None
    if response.status_code != 200:
        logger.warning("Workbook words unavailable: %s returned %s", url, response.status_code)
        return None
    try:
        payload = response.json()
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    words: dict[str, dict[str, str]] = {}
    for part in ("labels", "titles"):
        given = payload.get(part)
        words[part] = {
            key: value
            for key, value in (given.items() if isinstance(given, dict) else ())
            if isinstance(key, str) and isinstance(value, str) and value.strip()
        }
    return words


async def generate_template_pdf_bytes(
    *,
    db: AsyncSession,
    config_json: dict[str, Any],
    from_date: date,
    to_date: date,
    runtime_filters: dict[str, Any],
    title: str,
    description: str,
    locale: str,
    generated_at: str,
    file_name: str = "balance-report",
    labels: dict[str, str] | None = None,
) -> bytes:
    """Render a saved report template to the SAME builder PDF as the on-demand export, but
    headless / server-side (no user browser session). Computes the render payload here, stashes
    it under a single-use render-session id, and drives the frontend /render/report-template
    route to page.goto a render page that mounts the shared ReportPrintDocument and prints it."""
    # Local imports keep this service free of a module-level dependency on the planner.
    from app.models.account import Account
    from app.models.category import Category
    from app.services import fx
    from app.services.report_planner import build_report_render_payload
    from app.services.report_render_session import create_render_session
    from app.services.report_scope import ReportFilter
    from app.services.report_templates import validate_template_config

    normalized_config = validate_template_config(config_json)
    # THE FILTER LINE TRAVELS AS NAMES (her section 23: one line on page 1, one word in every
    # footer). The render page may fetch nothing but its own document, so the names it would
    # otherwise look up go with the payload — in config order, an id nobody can resolve dropped,
    # which is the studio's own rule. `filtered` reads the ids, not the names: a deleted account
    # still narrowed every figure.
    report_filter = ReportFilter.from_config(config_json.get("filters"))
    excluded_names: list[str] = []
    if report_filter.is_active:
        account_names = {
            str(row.id): str(row.name)
            for row in (
                await db.execute(
                    select(Account.id, Account.name).where(
                        Account.id.in_(report_filter.exclude_account_ids)
                    )
                )
            ).all()
        }
        category_names = {
            str(row.id): str(row.name)
            for row in (
                await db.execute(
                    select(Category.id, Category.name).where(
                        Category.id.in_(report_filter.exclude_category_ids)
                    )
                )
            ).all()
        }
        excluded_names = [
            account_names[i] for i in report_filter.exclude_account_ids if i in account_names
        ] + [category_names[i] for i in report_filter.exclude_category_ids if i in category_names]
    output = await build_report_render_payload(
        db=db,
        config_json=normalized_config,
        from_date=from_date,
        to_date=to_date,
        runtime_filters=runtime_filters,
    )

    # The ORIGINAL config_json (not the normalised one) carries style.title, which the report
    # document renders as widget headers + scrapes into the cover/TOC.
    payload: dict[str, Any] = {
        "config": config_json,
        "resolved_widgets": output["resolved_widgets"],
        "template_name": title,
        "template_description": description,
        "from_date": from_date.isoformat(),
        "to_date": to_date.isoformat(),
        "generated_at": generated_at,
        # The zone the page dates the report in (#1800): the browser that prints it runs in the
        # server's, as the period-label route does (`fetch_period_words` sends the same name).
        "time_zone": local_tz().key,
        # And the country whose notation it is written in, the language's words aside (#1799).
        "country": region.installation_country(),
        "country_chosen": region.country_chosen(),
        # And the base its money is in (#1928); the page knows each currency's decimals.
        "base_currency": await fx.get_base_currency(db),
        "locale": locale,
        # The caveats travel with the numbers they qualify: a currency without a rate, and one
        # whose rate is out of date (#2008).
        "fx_estimate_currencies": output["fx_estimate_currencies"],
        "fx_stale_currencies": output["fx_stale_currencies"],
        # And so does the planner's reason for a block it refused (#788 rule 65): on the canvas
        # that sentence takes the chart's place, and the mailed PDF says it there too.
        "warnings": list(output["warnings"]),
        "filtered": report_filter.is_active,
        "excluded_names": excluded_names,
    }
    hosted = _hosted_renderer()
    if hosted is not None:
        # A HOSTED INSTALLATION SENDS THE DATA, NOT A PAGE (#2250, part 2; the owner's R2): the
        # renderer draws it with the print template this installation was built with, and runs no
        # script of ours. The data is what the render session below would hold.
        # Encoded as the render session's endpoint answers it (pydantic's JSON mode, then
        # `jsonsafe.finite`), so the template reads the same JSON either way: a Decimal a string, a
        # moment ISO 8601, a missing rate's NaN a null.
        job: dict[str, Any] = {
            "template": _print_template_id(),
            "report": jsonsafe.finite(_REPORT_JSON.dump_python(payload, mode="json")),
            "labels": dict(labels or {}),
        }
        return await _send_to_hosted_renderer(
            job, url=hosted[0], token=hosted[1], cap_bytes=_REPORT_CAP_BYTES
        )

    session_id = create_render_session(payload)

    render_url = _resolve_template_render_url()
    request_body: dict[str, Any] = {"sessionId": session_id, "fileName": file_name}
    if labels:
        request_body["labels"] = labels

    timeout = httpx.Timeout(connect=10.0, read=90.0, write=30.0, pool=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            response = await client.post(render_url, json=request_body, headers=_render_headers())
        except httpx.HTTPError as exc:  # pragma: no cover - integration concern
            raise ReportPdfRenderError(f"Could not reach PDF renderer at {render_url}") from exc

    if response.status_code != 200:
        detail = response.text.strip()
        if len(detail) > 240:
            detail = f"{detail[:237]}..."
        raise ReportPdfRenderError(
            f"PDF renderer returned {response.status_code}: {detail or 'unknown error'}"
        )

    content_type = response.headers.get("content-type", "")
    if "application/pdf" not in content_type.lower():
        raise ReportPdfRenderError("PDF renderer returned a non-PDF response")

    pdf_bytes = response.content
    if not pdf_bytes:
        raise ReportPdfRenderError("PDF renderer returned an empty document")

    logger.info("Generated template PDF via %s (%d bytes)", render_url, len(pdf_bytes))
    return pdf_bytes
