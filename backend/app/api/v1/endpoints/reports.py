"""A10 report template render endpoints backed by the planner."""
from __future__ import annotations

import time
import uuid
from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import delete, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.demo import block_in_demo, limit_files_in_demo
from app.api.deps import get_db, require_api_token
from app.core.money import Money, minor_exponent
from app.core.redaction import redact_sensitive_text
from app.core.sql_functions import unicode_fold
from app.core.timezone import now_utc, today_local
from app.models.account import Account
from app.models.auth import AuthUser
from app.models.category import Category
from app.models.report_template import (
    ReportArchive,
    ReportRun,
    ReportSubscription,
    ReportSubscriptionDispatch,
    ReportSubscriptionRecipient,
    ReportTemplate,
    ReportTemplateVersion,
)
from app.models.transaction import Transaction
from app.schemas.report_template import (
    ReportArchiveListResponse,
    ReportArchiveRead,
    ReportArchiveShareRequest,
    ReportDrilldownRequest,
    ReportDrilldownResponse,
    ReportDrilldownRow,
    ReportPdfExportRequest,
    ReportPreviewRequest,
    ReportRenderRequest,
    ReportRenderResponse,
    ReportResolvedWidget,
    ReportShareRequest,
    ReportShareResponse,
    ReportSubscriptionCreate,
    ReportSubscriptionDispatchRead,
    ReportSubscriptionDispatchResponse,
    ReportSubscriptionRead,
    ReportSubscriptionUpdate,
    ReportTemplateCreate,
    ReportTemplateLeaseClaim,
    ReportTemplateLeaseRead,
    ReportTemplateRead,
    ReportTemplateUpdate,
    ReportTemplateVersionRead,
    ReportXlsxExportRequest,
)
from app.services import exact_figures, fx, report_lease
from app.services import report_subscriptions as report_subscription_service
from app.services.hosted_mail_limit import MailLimitReached
from app.services.hosted_mail_limit import check as check_mail_limit
from app.services.report_archives import (
    archive_report_pdf,
    build_archive_download_filename,
    delete_archive_file,
    load_archive_pdf_bytes,
    slug_download_name,
)
from app.services.report_mailer import send_report_email
from app.services.report_pdf_renderer import (
    HostedRendererError,
    ReportPdfRenderError,
    generate_report_pdf_bytes,
)
from app.services.report_planner import (
    ReportPlannerValidationError,
    _clean_merchant_label,
    board_envelope_of,
    build_report_render_payload,
)
from app.services.report_render_session import consume_render_session
from app.services.report_scope import (
    ReportFilter,
    report_filter_label,
    require_scope,
    scope_for_datasource,
)
from app.services.report_templates import (
    ReportTemplateValidationError,
    validate_template_config,
    widget_titles,
)
from app.services.report_versions import version_label, version_size

router = APIRouter()

_DRILLDOWN_DATASOURCE_ALIASES: dict[str, str] = {
    "top_merchants_by_volume": "top_merchants",
}

_SUPPORTED_DRILLDOWN_DATASOURCES = {
    "cashflow_by_category",
    "cashflow_by_account",
    "top_merchants",
    "top_categories_by_spend",
    "income_vs_expense_trend",
    "budget_vs_actual_envelope",
    "transaction_volume_trend",
}

_EXPENSE_FOCUSED_DRILLDOWN_DATASOURCES = {
    "top_merchants",
    "top_categories_by_spend",
    "budget_vs_actual_envelope",
}



def _as_bool(value: Any, *, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"1", "true", "yes", "on"}:
            return True
        if lowered in {"0", "false", "no", "off"}:
            return False
    if isinstance(value, (int, float)):
        return bool(value)
    return default


def _booking_money(minor: int | None, amount: object, currency: str) -> Money:
    """A booking's amount on its own currency's grid, as the drilldown sends it (#1849): its
    whole-minor-unit twin (#1847), where `round(x, 2)` cut a dinar's third decimal. A row without
    its twin has its float column read once onto that grid. A code that names no currency is read
    at a hundredth (ISO's XXX), as the triggers wrote its twin (`schemas.currency.refuse_off_grid`)."""
    code = currency.upper() if currency.isascii() else currency
    try:
        minor_exponent(code)
    except ValueError:
        code = "XXX"
    figure = exact_figures.stored(minor, amount, code)
    # nan-ok: `Transaction.amount` is NOT NULL and a REAL column holds no NaN, so a figure is read.
    assert figure is not None
    return figure


def _normalized_drilldown_key(raw_key: str) -> str:
    return _DRILLDOWN_DATASOURCE_ALIASES.get(raw_key, raw_key)


def _safe_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _parse_row_date(value: Any) -> date | None:
    raw = _safe_str(value)
    if raw is None:
        return None

    try:
        return date.fromisoformat(raw[:10])
    except ValueError:
        return None


def _safe_download_filename(value: str) -> str:
    """The download's name, slugged the way the shelf slugs it.

    ONE EXPORT, ONE NAME. This lowercased and joined on hyphens while the archive kept the case and
    joined on underscores, so the same report left the building as `balance-household-cashflow-...`
    and was filed as `Balance_Household_cashflow_...`. Two spellings of one string is one string
    fewer than it looks: a reader matching the file on their disk against the row in the vault has
    to know both. `build_archive_download_filename` is the other caller of the same slug.
    """
    return slug_download_name(value, fallback="balance-report", limit=120)


async def _get_archive_for_user(
    *,
    db: AsyncSession,
    archive_id: str,
    user_id: int,
) -> ReportArchive:
    archive = await db.scalar(
        select(ReportArchive).where(
            ReportArchive.id == archive_id,
            ReportArchive.user_id == user_id,
        )
    )
    if archive is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Archive not found")
    return archive


async def _get_subscription_for_user(
    *,
    db: AsyncSession,
    subscription_id: str,
    user_id: int,
) -> ReportSubscription:
    subscription = await db.scalar(
        select(ReportSubscription).where(
            ReportSubscription.id == subscription_id,
            ReportSubscription.user_id == user_id,
        )
    )
    if subscription is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Report subscription not found")
    return subscription


async def _resolve_effective_user_id(
    *,
    db: AsyncSession,
    request: Request,
    required: bool,
) -> int | None:
    state_user_id = getattr(request.state, "user_id", None)
    if isinstance(state_user_id, int):
        return state_user_id

    user_id = await db.scalar(select(AuthUser.id).order_by(AuthUser.id).limit(1))
    if user_id is not None:
        return int(user_id)

    if required:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )
    return None


def _ensure_template_access(*, template: ReportTemplate, user_id: int | None) -> None:
    if template.is_system:
        return
    if user_id is None or template.user_id != user_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")


async def _append_version_snapshot(
    *,
    db: AsyncSession,
    template_id: str,
    config_json: dict[str, Any],
    created_by_user_id: int | None,
) -> None:
    current_max = await db.scalar(
        select(func.max(ReportTemplateVersion.version_no)).where(
            ReportTemplateVersion.template_id == template_id
        )
    )
    next_version = int(current_max or 0) + 1

    db.add(
        ReportTemplateVersion(
            id=f"rptv_{uuid.uuid4().hex[:16]}",
            template_id=template_id,
            version_no=next_version,
            config_json=config_json,
            created_by_user_id=created_by_user_id,
        )
    )
    # WRITTEN AT ONCE: the session does not autoflush, so a second snapshot in the same request (a
    # restore keeps the state it leaves and the state it brings back) read the same maximum, took
    # the same number, and the unique constraint refused the restore, every time.
    await db.flush()


def _to_render_response(template_id: str, output: dict[str, Any]) -> ReportRenderResponse:
    return ReportRenderResponse(
        template_id=template_id,
        resolved_widgets=[
            ReportResolvedWidget(
                **widget,
                # Stamped HERE, a few lines from the set the drilldown endpoint refuses with, so
                # the two cannot drift: there is nothing left to drift from.
                drilldown_supported=(
                    _normalized_drilldown_key(str(widget["datasource_key"]))
                    in _SUPPORTED_DRILLDOWN_DATASOURCES
                ),
            )
            for widget in output["resolved_widgets"]
        ],
        warnings=list(output["warnings"]),
        generated_at=now_utc(),
        fx_estimate_currencies=list(output["fx_estimate_currencies"]),
        # An archived run that predates the field names no stale rate (#2008).
        fx_stale_currencies=list(output.get("fx_stale_currencies", [])),
    )


@router.get(
    "/templates",
    response_model=list[ReportTemplateRead],
    summary="List report templates",
    description="Returns system templates plus templates owned by the authenticated user.",
)
async def list_templates(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> list[ReportTemplate]:
    """List report templates: built-in system templates plus those owned by the authenticated user."""
    user_id = await _resolve_effective_user_id(db=db, request=request, required=False)

    stmt = select(ReportTemplate)
    if user_id is None:
        stmt = stmt.where(ReportTemplate.is_system.is_(True))
    else:
        stmt = stmt.where(
            or_(
                ReportTemplate.is_system.is_(True),
                ReportTemplate.user_id == user_id,
            )
        )

    result = await db.execute(
        stmt.order_by(
            desc(ReportTemplate.is_favorite),
            desc(ReportTemplate.updated_at),
            ReportTemplate.name.asc(),
        )
    )
    return list(result.scalars().all())


@router.post(
    "/templates",
    response_model=ReportTemplateRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create report template",
)
async def create_template(
    body: ReportTemplateCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> ReportTemplate:
    """Create a user-owned report template after validating its widget configuration."""
    user_id = await _resolve_effective_user_id(db=db, request=request, required=True)
    assert user_id is not None

    try:
        normalized_config = validate_template_config(body.config_json)
    except ReportTemplateValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    template = ReportTemplate(
        id=f"rpt_tpl_{uuid.uuid4().hex[:16]}",
        user_id=user_id,
        name=body.name,
        description=body.description,
        category=body.category,
        config_json=normalized_config,
        is_favorite=body.is_favorite,
        is_system=False,
    )
    db.add(template)
    await _append_version_snapshot(
        db=db,
        template_id=template.id,
        config_json=normalized_config,
        created_by_user_id=user_id,
    )

    await db.commit()
    await db.refresh(template)
    return template


@router.get(
    "/templates/{template_id}",
    response_model=ReportTemplateRead,
    summary="Get report template",
    responses={404: {"description": "Template not found"}},
)
async def get_template(
    template_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> ReportTemplate:
    """Fetch a single report template the authenticated user is allowed to access."""
    template = await db.get(ReportTemplate, template_id)
    if template is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")

    user_id = await _resolve_effective_user_id(db=db, request=request, required=False)
    _ensure_template_access(template=template, user_id=user_id)
    return template


@router.patch(
    "/templates/{template_id}",
    response_model=ReportTemplateRead,
    summary="Update report template",
    responses={404: {"description": "Template not found"}, 422: {"description": "Invalid payload"}},
)
async def update_template(
    template_id: str,
    body: ReportTemplateUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> ReportTemplate:
    """Update a user-owned report template, snapshotting a new version when its config changes."""
    template = await db.get(ReportTemplate, template_id)
    if template is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")

    user_id = await _resolve_effective_user_id(db=db, request=request, required=True)
    _ensure_template_access(template=template, user_id=user_id)
    if template.is_system:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="System templates are read-only")

    changes = body.model_dump(exclude_unset=True)
    next_config = template.config_json
    config_changed = False

    if "config_json" in changes:
        try:
            next_config = validate_template_config(changes["config_json"])
        except ReportTemplateValidationError as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc
        config_changed = next_config != template.config_json

    if "name" in changes:
        template.name = changes["name"]
    if "description" in changes:
        template.description = changes["description"]
    if "category" in changes:
        template.category = changes["category"]
    if "is_favorite" in changes:
        template.is_favorite = bool(changes["is_favorite"])
    if "config_json" in changes:
        template.config_json = next_config

    # A VERSION IS A RESTING POINT, NOT A KEYSTROKE (her BOUWERSCHERM.md §19). Saving is automatic,
    # so the client closes a version explicitly — see the endpoint below — after ninety seconds of
    # quiet, on leaving, or on a takeover, and the snapshot holds the composition the session ENDED
    # on rather than the first thing that was typed.
    _ = config_changed

    await db.commit()
    await db.refresh(template)
    return template


@router.delete(
    "/templates/{template_id}",
    response_model=dict[str, bool],
    summary="Delete report template",
    responses={404: {"description": "Template not found"}},
)
async def delete_template(
    template_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, bool]:
    """Delete a user-owned report template; built-in system templates cannot be deleted."""
    template = await db.get(ReportTemplate, template_id)
    if template is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")

    user_id = await _resolve_effective_user_id(db=db, request=request, required=True)
    _ensure_template_access(template=template, user_id=user_id)
    if template.is_system:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="System templates cannot be deleted")

    # HER SECTION 24: "Het rapport verwijderen stopt de zending." The foreign key is SET NULL,
    # and a schedule with no template is the legacy annual report — so without this line, deleting
    # a report turned its monthly send into a different document arriving in the same inbox.
    for schedule in (
        await db.execute(
            select(ReportSubscription).where(ReportSubscription.template_id == template_id)
        )
    ).scalars():
        await db.delete(schedule)
    await db.delete(template)
    await db.commit()
    return {"deleted": True}


@router.get(
    "/templates/{template_id}/versions",
    response_model=list[ReportTemplateVersionRead],
    summary="List template versions",
    responses={404: {"description": "Template not found"}},
)
async def list_template_versions(
    template_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> list[ReportTemplateVersionRead]:
    """The version history, newest first, with what her section 16 draws on every line.

    THE SIZE AND THE LABEL ARE DERIVED, not stored. A version already holds the whole config it
    snapshotted, so the page and block counts are a count and the label is a comparison with the
    version before it. Recording either would need a migration AND would create a sentence that
    can outlive the config it describes.

    THE LABEL IS A KEY, not a sentence: this list is read in twenty-two languages.
    """
    template = await db.get(ReportTemplate, template_id)
    if template is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")

    user_id = await _resolve_effective_user_id(db=db, request=request, required=False)
    _ensure_template_access(template=template, user_id=user_id)

    result = await db.execute(
        select(ReportTemplateVersion)
        .where(ReportTemplateVersion.template_id == template_id)
        .order_by(desc(ReportTemplateVersion.version_no))
    )
    rows = list(result.scalars().all())

    # ONE INITIAL PER LINE, not a column of names (her section 16): "in een huishouden zijn het er
    # twee of drie, en de vraag is 'was dit ik of de ander'".
    author_ids = {row.created_by_user_id for row in rows if row.created_by_user_id is not None}
    initials: dict[int, str] = {}
    if author_ids:
        authors = await db.execute(
            select(AuthUser.id, AuthUser.username).where(AuthUser.id.in_(sorted(author_ids)))
        )
        for author_id, username in authors.all():
            name = str(username or "").strip()
            if name:
                initials[int(author_id)] = name[0].upper()

    out: list[ReportTemplateVersionRead] = []
    for index, row in enumerate(rows):
        # `rows` is newest first, so the version BEFORE this one is the next item along.
        older = rows[index + 1] if index + 1 < len(rows) else None
        pages, blocks = version_size(row.config_json)
        label = version_label(older.config_json if older else None, row.config_json)
        out.append(
            ReportTemplateVersionRead(
                id=row.id,
                template_id=row.template_id,
                version_no=row.version_no,
                created_at=row.created_at,
                created_by_user_id=row.created_by_user_id,
                pages=pages,
                blocks=blocks,
                change_key=label[0] if label else None,
                change_count=label[1] if label else 0,
                author_initial=(
                    initials.get(row.created_by_user_id)
                    if row.created_by_user_id is not None
                    else None
                ),
            )
        )
    return out


@router.post(
    "/templates/{template_id}/versions/{version_no}/restore",
    response_model=ReportTemplateRead,
    summary="Put a saved version back as the current report",
    responses={
        403: {"description": "System templates are read-only"},
        404: {"description": "Template or version not found"},
    },
)
async def restore_template_version(
    template_id: str,
    version_no: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> ReportTemplate:
    # HER SENTENCE, in a comment rather than in the docstring below. The English-only gate blanks
    # quoted spans before it looks for Dutch, and a docstring hands it three opening quotes — so
    # the pairing runs one quote out of step and reports the citation instead of the prose.
    #
    #   > "Terugzetten gooit niets weg: het maakt een NIEUWE versie met de inhoud van de oude."
    """Put a saved version back, without throwing anything away.

    The current config is snapshotted first and the restored one lands on top of it, so the version
    row stays complete and looking back costs nothing — which is the whole reason a reader dares to.
    """
    template = await db.get(ReportTemplate, template_id)
    if template is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")

    user_id = await _resolve_effective_user_id(db=db, request=request, required=True)
    _ensure_template_access(template=template, user_id=user_id)
    if template.is_system:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="System templates are read-only"
        )

    version = await db.scalar(
        select(ReportTemplateVersion).where(
            ReportTemplateVersion.template_id == template_id,
            ReportTemplateVersion.version_no == version_no,
        )
    )
    if version is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Version not found")

    # The state being left behind gets its own resting point BEFORE anything moves, so a restore
    # is itself undoable from the same list it was started in.
    await _append_version_snapshot(
        db=db,
        template_id=template.id,
        config_json=template.config_json,
        created_by_user_id=user_id,
    )
    template.config_json = version.config_json
    await _append_version_snapshot(
        db=db,
        template_id=template.id,
        config_json=version.config_json,
        created_by_user_id=user_id,
    )
    await db.commit()
    await db.refresh(template)
    return template


@router.post(
    "/templates/{template_id}/lease",
    response_model=ReportTemplateLeaseRead,
    summary="Claim, refresh or take over the editing lease on a report",
    responses={404: {"description": "Template not found"}},
)
async def claim_template_lease(
    template_id: str,
    body: ReportTemplateLeaseClaim,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> ReportTemplateLeaseRead:
    """The soft lock (her section 19): one editor, everybody else watching, takeover in one button.

    IT COSTS NOTHING TO LOSE, and that is the whole reason a lock this soft is safe here: the report
    saves itself, so there is never unsaved work to strand. A takeover therefore always succeeds and
    is never a question.
    """
    template = await db.get(ReportTemplate, template_id)
    if template is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")

    user_id = await _resolve_effective_user_id(db=db, request=request, required=True)
    _ensure_template_access(template=template, user_id=user_id)

    if body.release:
        report_lease.release(template_id, body.holder)
        return ReportTemplateLeaseRead(holder=None, is_you=False, held_for_seconds=0.0)

    lease = report_lease.claim(template_id, body.holder, takeover=body.takeover)
    return ReportTemplateLeaseRead(
        holder=lease.holder,
        is_you=lease.holder == body.holder,
        # nan-ok: elapsed seconds from two monotonic clock readings, not money
        held_for_seconds=round(max(0.0, time.monotonic() - lease.since), 1),
    )


@router.post(
    "/templates/{template_id}/versions",
    response_model=ReportTemplateVersionRead,
    status_code=status.HTTP_201_CREATED,
    summary="Close a version of a report template",
    responses={
        403: {"description": "System templates are read-only"},
        404: {"description": "Template not found"},
    },
)
async def create_template_version(
    template_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> ReportTemplateVersion:
    """Snapshot the template's CURRENT config as a new version.

    Takes no body on purpose: the config is already saved (autosave writes it on every change), so
    a payload here could only disagree with what is stored. The caller decides WHEN a session
    closed; the server decides what was in it.
    """
    template = await db.get(ReportTemplate, template_id)
    if template is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")

    user_id = await _resolve_effective_user_id(db=db, request=request, required=True)
    _ensure_template_access(template=template, user_id=user_id)
    if template.is_system:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="System templates are read-only"
        )

    latest = await db.scalar(
        select(ReportTemplateVersion)
        .where(ReportTemplateVersion.template_id == template_id)
        .order_by(desc(ReportTemplateVersion.version_no))
        .limit(1)
    )
    # NOTHING CHANGED SINCE THE LAST RESTING POINT — return it rather than stacking identical
    # snapshots. Two sessions that only scrolled would otherwise read as two edits in the list.
    if latest is not None and latest.config_json == template.config_json:
        return latest

    await _append_version_snapshot(
        db=db,
        template_id=template.id,
        config_json=template.config_json,
        created_by_user_id=user_id,
    )
    await db.commit()

    created = await db.scalar(
        select(ReportTemplateVersion)
        .where(ReportTemplateVersion.template_id == template_id)
        .order_by(desc(ReportTemplateVersion.version_no))
        .limit(1)
    )
    assert created is not None  # noqa: S101 — just committed above, in this transaction.
    return created


@router.post(
    "/preview",
    response_model=ReportRenderResponse,
    summary="Preview report template draft",
    description="Validates in-memory config_json and returns computed widget datasets without requiring a persisted template id.",
    responses={422: {"description": "Invalid template config or planner request"}},
)
async def preview_template(
    body: ReportPreviewRequest,
    db: AsyncSession = Depends(get_db),
) -> ReportRenderResponse:
    """Preview a draft template by computing its widget datasets from in-memory config, without persisting it."""
    try:
        normalized_config = validate_template_config(body.config_json)
    except ReportTemplateValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    try:
        output = await build_report_render_payload(
            db=db,
            config_json=normalized_config,
            from_date=body.from_date,
            to_date=body.to_date,
            runtime_filters=body.runtime_filters,
        )
    except ReportPlannerValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    return _to_render_response("draft_preview", output)


def _mail_limit_refusal(exc: MailLimitReached) -> HTTPException:
    """The 429 of a share past the hosted mail limit (#2334), coded for the reader's language."""
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail={"code": f"mail_limit.{exc.reason}", "message": str(exc)},
    )


def _render_failure(exc: ReportPdfRenderError) -> HTTPException:
    """The 502 a failed print answers. In this installation's own browser: the renderer's
    diagnostic, as always. On the hosted renderer (#2250): a coded detail the screen turns into a
    sentence in the reader's language — `report_pdf.too_large`, `report_pdf.busy` (with the
    renderer's `Retry-After`) or `report_pdf.failed`."""
    if isinstance(exc, HostedRendererError):
        return HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"code": f"report_pdf.{exc.reason}", "message": str(exc)},
            headers={"Retry-After": str(exc.retry_after)} if exc.retry_after is not None else None,
        )
    return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc))


@router.post(
    "/export",
    summary="Generate and download report PDF",
    description="Generates a PDF via the Playwright export pipeline and archives the snapshot.",
    responses={502: {"description": "PDF rendering failed"}},
    dependencies=[Depends(limit_files_in_demo)],
)
async def export_report_pdf(
    body: ReportPdfExportRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Render a report to PDF, archive the snapshot, and return the file as a download."""
    user_id = await _resolve_effective_user_id(db=db, request=request, required=True)
    assert user_id is not None

    try:
        pdf_bytes = await generate_report_pdf_bytes(body=body)
    except ReportPdfRenderError as exc:
        raise _render_failure(exc) from exc

    archive = await archive_report_pdf(
        db=db,
        user_id=user_id,
        requested_file_name=body.file_name,
        pdf_bytes=pdf_bytes,
        period_from=body.period_from,
        period_to=body.period_to,
        template_id=await _owned_template_id(db, user_id=user_id, template_id=body.template_id),
        title=body.report_title,
    )
    await db.commit()

    download_name = f"{_safe_download_filename(body.file_name)}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{download_name}"',
            "Cache-Control": "no-store",
            "X-Report-Archive-Id": archive.id,
        },
    )


_XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@router.post(
    "/export.xlsx",
    summary="Generate and download report Excel workbook",
    description=(
        "Resolves the template config for the requested period and returns a styled "
        "multi-sheet Excel workbook (one sheet per widget) as a download. Unlike the "
        "PDF export this is computed entirely server-side from the widget datasets."
    ),
    responses={422: {"description": "Invalid template config or planner request"}},
)
async def export_report_xlsx(
    body: ReportXlsxExportRequest,
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Resolve a report template's datasets and return them as a styled Excel workbook."""
    try:
        normalized_config = validate_template_config(body.config_json)
    except ReportTemplateValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    try:
        output = await build_report_render_payload(
            db=db,
            config_json=normalized_config,
            from_date=body.from_date,
            to_date=body.to_date,
            runtime_filters=body.runtime_filters,
        )
    except ReportPlannerValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    # Imported here, not at the top: the workbook writer brings openpyxl, about 5 MiB and 0.1 s that
    # every start of the backend paid for an export most starts never make.
    from app.services.report_workbook import build_builder_xlsx

    # Widget titles live in style.title, which validate_template_config strips,
    # so read them from the original (pre-normalisation) config for sheet names.
    xlsx_bytes = build_builder_xlsx(
        resolved_widgets=output["resolved_widgets"],
        title_map=widget_titles(body.config_json),
        report_title=body.report_title or body.file_name,
        # The FALLBACK period; the reader's own spelling travels in `labels` and the workbook
        # prefers it — one place decides what that cell says, and it is where the cell is written.
        period_label=f"{body.from_date.isoformat()} – {body.to_date.isoformat()}",
        # §23: the filter travels onto the tab. Read off the NORMALISED config, which is the same
        # object the planner filtered by — so the label and the figures cannot disagree.
        filter_label=await report_filter_label(
            db, ReportFilter.from_config(normalized_config.get("filters"))
        ),
        labels=body.labels,
        notes=[note.model_dump() for note in body.notes],
        base_currency=await fx.get_base_currency(db),
        fx_estimate_currencies=output["fx_estimate_currencies"],
        fx_stale_currencies=output["fx_stale_currencies"],
    )

    download_name = f"{_safe_download_filename(body.file_name)}.xlsx"
    return Response(
        content=xlsx_bytes,
        media_type=_XLSX_MEDIA_TYPE,
        headers={
            "Content-Disposition": f'attachment; filename="{download_name}"',
            "Cache-Control": "no-store",
        },
    )


@router.get(
    "/render-sessions/{session_id}",
    include_in_schema=False,
    dependencies=[Depends(require_api_token)],
)
async def get_report_render_session(session_id: str) -> dict[str, Any]:
    """Internal (loopback-only): return + consume a headless render payload by its single-use id.

    Used by the /render/report-template page so the bundled Chromium can fetch the
    server-computed report payload without a user session. Excluded from the public API
    schema; gated by the machine API_TOKEN. The entry is deleted on first read (single-use)."""
    payload = consume_render_session(session_id)
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Render session not found or expired",
        )
    return payload


@router.post(
    "/share",
    response_model=ReportShareResponse,
    summary="Share report PDF by email",
    description="Generates a PDF via Playwright, archives it, and emails it as an attachment.",
    responses={
        429: {"description": "The hosted mail limit is reached"},
        502: {"description": "PDF rendering or email delivery failed"},
    },
    dependencies=[Depends(block_in_demo)],
)
async def share_report_pdf(
    body: ReportShareRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> ReportShareResponse:
    """Render a report to PDF, archive it, and email it as an attachment to the recipient."""
    user_id = await _resolve_effective_user_id(db=db, request=request, required=True)
    assert user_id is not None

    # Refused before the render when the mail could not go out anyway (#2334).
    try:
        await check_mail_limit(body.recipient_email)
    except MailLimitReached as exc:
        raise _mail_limit_refusal(exc) from exc

    try:
        pdf_bytes = await generate_report_pdf_bytes(body=body)
    except ReportPdfRenderError as exc:
        raise _render_failure(exc) from exc

    archive = await archive_report_pdf(
        db=db,
        user_id=user_id,
        requested_file_name=body.file_name,
        pdf_bytes=pdf_bytes,
        period_from=body.period_from,
        period_to=body.period_to,
        template_id=await _owned_template_id(db, user_id=user_id, template_id=body.template_id),
        title=body.report_title,
    )
    await db.commit()
    await db.refresh(archive)

    try:
        delivery = await send_report_email(
            recipient_email=body.recipient_email,
            report_name=body.file_name,
            generated_at=archive.created_at,
            custom_message=body.message,
            subject_override=body.subject,
            attachment_name=archive.filename,
            pdf_bytes=pdf_bytes,
        )
    except MailLimitReached as exc:
        raise _mail_limit_refusal(exc) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Report archived, but email delivery failed: {redact_sensitive_text(str(exc), max_length=200)}",
        ) from exc

    return ReportShareResponse(
        sent=True,
        recipient_email=body.recipient_email,
        archive_id=archive.id,
        filename=archive.filename,
        provider=delivery.provider,
        mocked_delivery=delivery.mocked,
        created_at=archive.created_at,
    )


_RHYTHMS = frozenset({"previous_month", "previous_quarter", "previous_year"})


async def _owned_template_id(
    db: AsyncSession, *, user_id: int, template_id: str | None
) -> str | None:
    """The report a print names, if it is one the reader may name: their own or one of Balance's.

    A print row carries a foreign key to it, so a name that points at nothing — a preset never
    saved, a report deleted between the click and the render, an id from another install — is
    dropped rather than allowed to fail the INSERT after the PDF has already been rendered.
    """
    if not template_id:
        return None
    template = await db.get(ReportTemplate, template_id)
    if template is None:
        return None
    if template.is_system or template.user_id == user_id:
        return template.id
    return None


@router.get(
    "/archive",
    response_model=ReportArchiveListResponse,
    summary="List archived report PDFs",
    description="Returns paginated archived reports for the authenticated user, newest first.",
)
async def list_report_archives(
    request: Request,
    db: AsyncSession = Depends(get_db),
    page: int = Query(default=1, ge=1),
    # UP TO 500 IN ONE ANSWER, because the register sorts on four columns across the prints AND
    # the fourteen Balance templates the client holds — an order that can only be made where both
    # kinds are, and a household archives tens of prints, not thousands.
    page_size: int = Query(default=20, ge=1, le=500),
    q: str | None = Query(default=None, max_length=120, description="Search in the print's name."),
) -> ReportArchiveListResponse:
    """List archived report PDFs for the authenticated user, paginated and newest first."""
    user_id = await _resolve_effective_user_id(db=db, request=request, required=True)
    assert user_id is not None

    where = [ReportArchive.user_id == user_id]
    needle = unicode_fold((q or "").strip())
    if needle:
        where.append(func.unicode_lower(func.coalesce(ReportArchive.title, "")).contains(needle, autoescape=True))

    total = int(await db.scalar(select(func.count(ReportArchive.id)).where(*where)) or 0)
    offset = (page - 1) * page_size

    rows = (
        await db.execute(
            select(ReportArchive)
            .where(*where)
            .order_by(desc(ReportArchive.created_at), desc(ReportArchive.id))
            .offset(offset)
            .limit(page_size)
        )
    ).scalars().all()

    # THE REPORT BEHIND THE PRINT (her section 16): its name today, its description as the line
    # under the name, and the rhythm of an active schedule on it as the one muted word behind
    # the name. Two queries for the page, not two per row.
    template_ids = {row.template_id for row in rows if row.template_id}
    templates: dict[str, ReportTemplate] = {}
    schedules: dict[str, str] = {}
    if template_ids:
        for known in (
            await db.execute(select(ReportTemplate).where(ReportTemplate.id.in_(template_ids)))
        ).scalars():
            templates[known.id] = known
        for subscription in (
            await db.execute(
                select(ReportSubscription).where(
                    ReportSubscription.user_id == user_id,
                    ReportSubscription.is_active.is_(True),
                    ReportSubscription.template_id.in_(template_ids),
                )
            )
        ).scalars():
            if subscription.template_id:
                schedules[subscription.template_id] = subscription.period_strategy

    items: list[ReportArchiveRead] = []
    for row in rows:
        template = templates.get(row.template_id or "")
        rhythm = schedules.get(row.template_id or "")
        items.append(
            ReportArchiveRead.model_validate(row).model_copy(
                update={
                    "template_name": template.name if template else None,
                    "description": template.description if template else None,
                    "schedule": rhythm if rhythm in _RHYTHMS else None,
                }
            )
        )

    pages = (total + page_size - 1) // page_size if total > 0 else 0
    return ReportArchiveListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        pages=pages,
    )


@router.get(
    "/archive/{archive_id}/download",
    summary="Download archived report PDF",
    description=(
        "Downloads a previously archived report PDF owned by the authenticated user. With "
        "`inline=true` the PDF is served to be shown rather than saved — the register's `Open`."
    ),
)
async def download_report_archive(
    archive_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    inline: bool = Query(
        default=False,
        description="Serve the PDF inline (shown in the tab) instead of as an attachment.",
    ),
) -> Response:
    """Download a previously archived report PDF owned by the authenticated user."""
    user_id = await _resolve_effective_user_id(db=db, request=request, required=True)
    assert user_id is not None

    archive = await _get_archive_for_user(db=db, archive_id=archive_id, user_id=user_id)
    try:
        pdf_bytes = load_archive_pdf_bytes(archive=archive)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    download_name = build_archive_download_filename(archive=archive)
    # HER `OPENEN` (section 16) opens the print; a link the browser can show in a tab is the whole
    # difference between opening and saving, and it takes no script on the other side.
    disposition = "inline" if inline else "attachment"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'{disposition}; filename="{download_name}"',
            "Cache-Control": "no-store",
        },
    )


@router.post(
    "/archive/{archive_id}/share",
    response_model=ReportShareResponse,
    summary="Share archived report PDF",
    description="Emails an already archived report PDF as an attachment.",
    responses={
        404: {"description": "Archive not found"},
        429: {"description": "The hosted mail limit is reached"},
        502: {"description": "Email delivery failed"},
    },
    dependencies=[Depends(block_in_demo)],
)
async def share_archived_report_pdf(
    archive_id: str,
    body: ReportArchiveShareRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> ReportShareResponse:
    """Email an already archived report PDF as an attachment to the recipient."""
    user_id = await _resolve_effective_user_id(db=db, request=request, required=True)
    assert user_id is not None

    archive = await _get_archive_for_user(db=db, archive_id=archive_id, user_id=user_id)
    try:
        pdf_bytes = load_archive_pdf_bytes(archive=archive)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    try:
        delivery = await send_report_email(
            recipient_email=body.recipient_email,
            report_name="Balance Report",
            generated_at=archive.created_at,
            custom_message=body.message,
            subject_override=body.subject,
            attachment_name=build_archive_download_filename(archive=archive),
            pdf_bytes=pdf_bytes,
        )
    except MailLimitReached as exc:
        raise _mail_limit_refusal(exc) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Archive email delivery failed: {redact_sensitive_text(str(exc), max_length=200)}",
        ) from exc

    return ReportShareResponse(
        sent=True,
        recipient_email=body.recipient_email,
        archive_id=archive.id,
        filename=archive.filename,
        provider=delivery.provider,
        mocked_delivery=delivery.mocked,
        created_at=archive.created_at,
    )


@router.delete(
    "/archive/{archive_id}",
    response_model=dict[str, bool],
    summary="Delete archived report PDF",
    description="Deletes both archive metadata and the stored PDF file for the authenticated user.",
    responses={404: {"description": "Archive not found"}},
)
async def delete_report_archive(
    archive_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, bool]:
    """Delete an archived report's metadata row and its stored PDF file."""
    user_id = await _resolve_effective_user_id(db=db, request=request, required=True)
    assert user_id is not None

    archive = await _get_archive_for_user(db=db, archive_id=archive_id, user_id=user_id)
    delete_archive_file(archive=archive)
    await db.delete(archive)
    await db.commit()
    return {"deleted": True}


@router.get(
    "/subscriptions",
    response_model=list[ReportSubscriptionRead],
    summary="List report subscriptions",
    description="Returns report delivery subscriptions for the authenticated user.",
)
async def list_report_subscriptions(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> list[ReportSubscriptionRead]:
    """List the authenticated user's scheduled report delivery subscriptions."""
    user_id = await _resolve_effective_user_id(db=db, request=request, required=True)
    assert user_id is not None

    rows = (
        await db.execute(
            select(ReportSubscription)
            .where(ReportSubscription.user_id == user_id)
            .order_by(desc(ReportSubscription.updated_at), desc(ReportSubscription.id))
        )
    ).scalars().all()
    return [await _subscription_read(db, row) for row in rows]


async def _subscription_read(db: AsyncSession, subscription: ReportSubscription) -> ReportSubscriptionRead:
    """The read model with what her dialog's `staat aan` state shows (section 24): the next send
    and its window, and how many went out. Computed here, because a row knows its day and its
    last window but not the calendar."""
    sent_count = await db.scalar(
        select(func.count(ReportSubscriptionDispatch.id)).where(
            ReportSubscriptionDispatch.subscription_id == subscription.id,
            ReportSubscriptionDispatch.status == "sent",
        )
    )
    upcoming = report_subscription_service.next_run(subscription, today_local())
    # Column by column rather than `model_validate(subscription)`: `from_attributes` would read the
    # `recipients` relationship off the row, which on a row handed in straight after its own commit
    # is a lazy load — and a lazy load in an async session is a MissingGreenlet, not a list.
    return ReportSubscriptionRead(
        id=subscription.id,
        user_id=subscription.user_id,
        name=subscription.name,
        recipient_email=subscription.recipient_email,
        report_format=subscription.report_format,
        template_id=subscription.template_id,
        period_strategy=subscription.period_strategy,
        locale=subscription.locale,
        day_of_month=subscription.day_of_month,
        is_active=subscription.is_active,
        last_sent_at=subscription.last_sent_at,
        last_sent_period=subscription.last_sent_period,
        last_error=subscription.last_error,
        created_at=subscription.created_at,
        updated_at=subscription.updated_at,
        recipients=await report_subscription_service.subscription_recipients(db, subscription),
        sent_count=int(sent_count or 0),
        next_run_date=upcoming[0] if upcoming else None,
        next_period_from=upcoming[1] if upcoming else None,
        next_period_to=upcoming[2] if upcoming else None,
    )


async def _replace_recipients(
    db: AsyncSession, subscription: ReportSubscription, addresses: list[str]
) -> None:
    """The whole list, replaced — her chips: each removable, and the input adds one.

    Deleted by query and flushed BEFORE the new rows go in, not swapped on the relationship: the
    unit of work inserts before it deletes, so an address that stays on the list met its own
    unique constraint on the way in and the PATCH came back as a 409."""
    await db.execute(
        delete(ReportSubscriptionRecipient).where(
            ReportSubscriptionRecipient.subscription_id == subscription.id
        )
    )
    await db.flush()
    # THE ORDER IS THE READER'S. One flush stamps every row with the same clock, so the list
    # came back in id order — random — and the chips reshuffled on every save. A microsecond per
    # position keeps the order the dialog showed.
    stamp = now_utc()
    db.add_all(
        ReportSubscriptionRecipient(
            id=f"rpt_rcpt_{uuid.uuid4().hex[:16]}",
            subscription_id=subscription.id,
            email=address,
            created_at=stamp + timedelta(microseconds=index),
        )
        for index, address in enumerate(addresses)
    )
    subscription.recipient_email = addresses[0]


async def _ensure_subscription_template(
    *, db: AsyncSession, template_id: str, user_id: int
) -> None:
    """Validate that a subscription's template_id points at a template the user can use."""
    template = await db.scalar(
        select(ReportTemplate.id).where(
            ReportTemplate.id == template_id,
            or_(
                ReportTemplate.is_system.is_(True),
                ReportTemplate.user_id == user_id,
            ),
        )
    )
    if template is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="template_id does not reference an accessible report template",
        )


@router.post(
    "/subscriptions",
    response_model=ReportSubscriptionRead,
    status_code=status.HTTP_201_CREATED,
    summary="Create report subscription",
    dependencies=[Depends(block_in_demo)],
)
async def create_report_subscription(
    body: ReportSubscriptionCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> ReportSubscriptionRead:
    """Create a recurring report subscription that emails a report on a chosen day of the month."""
    user_id = await _resolve_effective_user_id(db=db, request=request, required=True)
    assert user_id is not None

    if body.template_id:
        await _ensure_subscription_template(db=db, template_id=body.template_id, user_id=user_id)
        # ONE SCHEDULE PER REPORT -- her section 24: "Twee ritmes betekent twee rapporten -- en dan
        # is er ook iets om ze in het archief uit elkaar te houden." Two schedules on one report
        # produce two mails carrying the same title and the same attachment name, and nothing in
        # the inbox or the archive tells them apart.
        existing = await db.execute(
            select(ReportSubscription).where(
                ReportSubscription.user_id == user_id,
                ReportSubscription.template_id == body.template_id,
            )
        )
        if existing.scalars().first() is not None:
            raise HTTPException(
                status_code=409,
                detail="This report already has a schedule. Change it, or save the report as a new one.",
            )

    subscription = ReportSubscription(
        id=f"rpt_sub_{uuid.uuid4().hex[:16]}",
        user_id=user_id,
        name=body.name,
        recipient_email=body.recipient_email or "",
        report_format=body.report_format,
        template_id=body.template_id,
        period_strategy=body.period_strategy,
        locale=body.locale,
        day_of_month=body.day_of_month,
        is_active=body.is_active,
    )
    db.add(subscription)
    await db.flush()
    await _replace_recipients(db, subscription, body.recipients or [])
    await db.commit()
    await db.refresh(subscription)
    return await _subscription_read(db, subscription)


@router.patch(
    "/subscriptions/{subscription_id}",
    response_model=ReportSubscriptionRead,
    summary="Update report subscription",
    dependencies=[Depends(block_in_demo)],
)
async def update_report_subscription(
    subscription_id: str,
    body: ReportSubscriptionUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> ReportSubscriptionRead:
    """Update the provided fields of an existing report subscription."""
    user_id = await _resolve_effective_user_id(db=db, request=request, required=True)
    assert user_id is not None

    subscription = await _get_subscription_for_user(
        db=db,
        subscription_id=subscription_id,
        user_id=user_id,
    )

    changes = body.model_dump(exclude_unset=True)
    recipients = changes.pop("recipients", None)
    for key, value in changes.items():
        setattr(subscription, key, value)
    if recipients:
        await _replace_recipients(db, subscription, list(recipients))

    if subscription.template_id is not None:
        await _ensure_subscription_template(
            db=db, template_id=subscription.template_id, user_id=user_id
        )

    await db.commit()
    await db.refresh(subscription)
    return await _subscription_read(db, subscription)


@router.get(
    "/subscriptions/{subscription_id}/dispatches",
    response_model=list[ReportSubscriptionDispatchRead],
    summary="List the sends of a report subscription",
    description=(
        "One row per send, newest first, with the archived PDF the recipients got and its page "
        "count; a failed send is a row too, with its reason."
    ),
    responses={404: {"description": "Subscription not found"}},
)
async def list_report_subscription_dispatches(
    subscription_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> list[ReportSubscriptionDispatchRead]:
    """Her history lines (section 24): `1 aug · juli 2026 · 3 pagina's · Bekijken`."""
    user_id = await _resolve_effective_user_id(db=db, request=request, required=True)
    assert user_id is not None
    subscription = await _get_subscription_for_user(
        db=db, subscription_id=subscription_id, user_id=user_id
    )
    rows = (
        await db.execute(
            select(ReportSubscriptionDispatch, ReportArchive.pages)
            .outerjoin(ReportArchive, ReportArchive.id == ReportSubscriptionDispatch.archive_id)
            .where(ReportSubscriptionDispatch.subscription_id == subscription.id)
            .order_by(desc(ReportSubscriptionDispatch.sent_at), desc(ReportSubscriptionDispatch.id))
        )
    ).all()
    return [
        ReportSubscriptionDispatchRead(
            id=dispatch.id,
            sent_at=dispatch.sent_at,
            period_from=dispatch.period_from,
            period_to=dispatch.period_to,
            archive_id=dispatch.archive_id,
            pages=pages,
            recipients=[part for part in dispatch.recipients.split(", ") if part],
            status=dispatch.status,
            error=dispatch.error,
        )
        for dispatch, pages in rows
    ]


@router.delete(
    "/subscriptions/{subscription_id}",
    response_model=dict[str, bool],
    summary="Delete report subscription",
)
async def delete_report_subscription(
    subscription_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, bool]:
    """Delete a report subscription owned by the authenticated user."""
    user_id = await _resolve_effective_user_id(db=db, request=request, required=True)
    assert user_id is not None

    subscription = await _get_subscription_for_user(
        db=db,
        subscription_id=subscription_id,
        user_id=user_id,
    )
    await db.delete(subscription)
    await db.commit()
    return {"deleted": True}


@router.post(
    "/subscriptions/{subscription_id}/test",
    response_model=ReportSubscriptionDispatchResponse,
    summary="Send a test report subscription delivery",
    responses={502: {"description": "Report generation or email delivery failed"}},
    dependencies=[Depends(block_in_demo)],
)
async def test_report_subscription_delivery(
    subscription_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> ReportSubscriptionDispatchResponse:
    """Generate and send a one-off test delivery for a subscription without marking it as sent."""
    user_id = await _resolve_effective_user_id(db=db, request=request, required=True)
    assert user_id is not None

    subscription = await _get_subscription_for_user(
        db=db,
        subscription_id=subscription_id,
        user_id=user_id,
    )

    try:
        result = await report_subscription_service.dispatch_subscription_once(
            db=db,
            subscription=subscription,
            run_date=today_local(),
            mark_sent=False,
        )
        await db.commit()
    except Exception as exc:  # noqa: BLE001
        # Redacted like the reply below (#1616): the API returns it with the schedule.
        subscription.last_error = redact_sensitive_text(str(exc), max_length=1000)
        if not isinstance(exc, report_subscription_service.ReportDispatchFailed):
            await report_subscription_service.record_failed_dispatch(
                db, subscription, run_date=today_local(), error=str(exc)
            )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Test report delivery failed: {redact_sensitive_text(str(exc), max_length=200)}",
        ) from exc

    return ReportSubscriptionDispatchResponse(
        sent=True,
        recipient_email=subscription.recipient_email,
        recipients=list(result.delivered_to),
        archive_id=result.archive_id,
        filename=result.filename,
        provider=result.provider,
        mocked_delivery=result.mocked_delivery,
        generated_at=result.generated_at,
    )


@router.post(
    "/templates/{template_id}/render",
    response_model=ReportRenderResponse,
    summary="Render report template",
    description="Validates template config_json and returns computed widget datasets.",
    responses={404: {"description": "Template not found"}, 422: {"description": "Invalid template config or planner request"}},
)
async def render_template(
    template_id: str,
    body: ReportRenderRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> ReportRenderResponse:
    """Render a persisted report template, recording a report run and returning the computed widgets."""
    template = await db.get(ReportTemplate, template_id)
    if template is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")

    user_id = await _resolve_effective_user_id(db=db, request=request, required=False)
    _ensure_template_access(template=template, user_id=user_id)

    try:
        normalized_config = validate_template_config(template.config_json)
    except ReportTemplateValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    try:
        output = await build_report_render_payload(
            db=db,
            config_json=normalized_config,
            from_date=body.from_date,
            to_date=body.to_date,
            runtime_filters=body.runtime_filters,
        )
    except ReportPlannerValidationError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(exc)) from exc

    run = ReportRun(
        id=f"rrun_{uuid.uuid4().hex[:16]}",
        template_id=template.id,
        params_json=body.model_dump(mode="json"),
        output_json=output,
    )
    db.add(run)
    await db.commit()
    await db.refresh(run)

    response = _to_render_response(template.id, output)
    response.generated_at = run.generated_at
    return response


@router.post(
    "/drilldown",
    response_model=ReportDrilldownResponse,
    summary="Drill down to matching transactions",
    description="Returns transaction rows that explain a clicked chart/table datapoint in the report preview.",
    responses={422: {"description": "Unsupported datasource or invalid drilldown filter"}},
)
async def drilldown_template_data(
    body: ReportDrilldownRequest,
    db: AsyncSession = Depends(get_db),
) -> ReportDrilldownResponse:
    """Return the transaction rows behind a clicked report datapoint for the given datasource and selection."""
    datasource_key = _normalized_drilldown_key(body.datasource_key)
    if datasource_key not in _SUPPORTED_DRILLDOWN_DATASOURCES:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Datasource '{body.datasource_key}' does not support transaction drilldown.",
        )

    merged_filters: dict[str, Any] = dict(body.datasource_filters)
    merged_filters.update(body.runtime_filters)

    # THE SAME SCOPE THE WIDGET WAS COUNTED UNDER, from the same map and the same normalised key, so
    # a bar opens the rows it counted. `_SUPPORTED_DRILLDOWN_DATASOURCES` is exactly the keys that
    # carry a scope, so `require_scope` here can only fire on a build-time mistake.
    scoped = require_scope(
        await scope_for_datasource(
            db,
            datasource_key,
            include_internal_transfers=not _as_bool(
                merged_filters.get("exclude_internal"), default=True
            ),
            # The report's own filter (#2825, RPT-8): a report without an account or a category
            # opened a bar on the rows the filter left out of it.
            report_filter=ReportFilter.from_config(body.report_filter),
        ),
        datasource_key,
    )

    where_clauses: list[Any] = [
        Transaction.booking_date >= body.from_date,
        Transaction.booking_date <= body.to_date,
        *scoped.conditions,
    ]

    if datasource_key in _EXPENSE_FOCUSED_DRILLDOWN_DATASOURCES:
        where_clauses.append(Transaction.amount < 0)

    selected = body.selected_row

    month_value = _safe_str(selected.get("month"))
    if month_value is not None:
        where_clauses.append(func.strftime("%Y-%m", Transaction.booking_date) == month_value)

    selected_date = _parse_row_date(selected.get("date"))
    if selected_date is not None:
        where_clauses.append(Transaction.booking_date == selected_date)

    # A WEEK BAR IS ITS SEVEN DAYS (#2825, RPT-1): the planner keys it on the Monday of its ISO week
    # (`_week_of`), and without this the bar opened every booking of the report's window.
    selected_week = _parse_row_date(selected.get("week"))
    if selected_week is not None:
        where_clauses.append(
            Transaction.booking_date.between(selected_week, selected_week + timedelta(days=6))
        )

    category_id = _safe_str(selected.get("category_id"))
    if category_id is not None and datasource_key == "budget_vs_actual_envelope":
        # AN ENVELOPE ROW IS ITS BRANCH (#1578): the block folds a budgeted category's
        # subcategories into its envelope, so the rows under it are the branch's, by the board's
        # own fold. A split is listed under the category it is filed under, as in every block.
        envelope_of = await board_envelope_of(db, left_out=set())
        branch = [cid for cid, envelope in envelope_of.items() if envelope == category_id]
        where_clauses.append(Transaction.category_id.in_(branch or [category_id]))
    elif category_id is not None:
        # THE BAR'S OWN KEY (#2867): the report folds a row without a category, or with one deleted
        # since, into `cat_uncategorized` (`coalesce(Category.id, ...)`), so the drilldown reads the
        # same fold; matched on the stored column, the Uncategorized bar opened none of the rows it
        # counted. Spelled so that any other id still matches the indexed column itself.
        if category_id == "cat_uncategorized":
            where_clauses.append(or_(Category.id.is_(None), Transaction.category_id == category_id))
        else:
            where_clauses.append(Transaction.category_id == category_id)
        # A bar grouped by name too is the (name, id) pair: the rows filed under the category of
        # that id carry its stored name, the rows without one "Uncategorized", two bars of one id.
        category_name = _safe_str(selected.get("category"))
        if category_name is not None:
            where_clauses.append(func.coalesce(Category.name, "Uncategorized") == category_name)
    else:
        category_name = _safe_str(selected.get("category"))
        if category_name is not None:
            where_clauses.append(func.coalesce(Category.name, "Uncategorized") == category_name)

    account_id = _safe_str(selected.get("account_id"))
    if account_id is not None:
        where_clauses.append(Transaction.account_id == account_id)
    else:
        account_name = _safe_str(selected.get("account"))
        if account_name is not None:
            where_clauses.append(func.coalesce(Account.name, "Unknown account") == account_name)

    merchant_value = _safe_str(selected.get("merchant"))
    counterparty_value = _safe_str(selected.get("counterparty_name"))
    # A MERCHANT BAR IS ITS CLEANED NAME (#2825, RPT-5): the block groups each booking under
    # `_clean_merchant_label` of the bank's text (a card terminal's tail, a `kenmerk:`, a Rabo
    # channel dropped), so the bar is matched the same way, in Python as the block groups, over the
    # rows the other keys leave (below); the raw text found none of a cleaned bar's bookings.
    if merchant_value is None and counterparty_value is not None:
        where_clauses.append(
            func.coalesce(
                func.nullif(func.trim(Transaction.counterparty_name), ""),
                "Unknown",
            )
            == counterparty_value
        )

    base_query = (
        select(
            Transaction.id.label("id"),
            Transaction.booking_date.label("booking_date"),
            Transaction.amount.label("amount"),
            Transaction.amount_minor.label("amount_minor"),
            Transaction.currency.label("currency"),
            Transaction.account_id.label("account_id"),
            Account.name.label("account_name"),
            Transaction.category_id.label("category_id"),
            Category.name.label("category_name"),
            Transaction.counterparty_name.label("counterparty_name"),
            Transaction.description.label("description"),
            Transaction.is_internal_transfer.label("is_internal_transfer"),
        )
        .select_from(Transaction)
        .join(Account, Account.id == Transaction.account_id, isouter=True)
        .join(Category, Category.id == Transaction.category_id, isouter=True)
        .where(*where_clauses)
    )

    count_query = (
        select(func.count(Transaction.id))
        .select_from(Transaction)
        .join(Account, Account.id == Transaction.account_id, isouter=True)
        .join(Category, Category.id == Transaction.category_id, isouter=True)
        .where(*where_clauses)
    )

    ordered = base_query.order_by(desc(Transaction.booking_date), desc(Transaction.id))
    if merchant_value is not None:
        # Counted and cut in Python, so a bar of any size is answered: an id list in SQL ran past
        # SQLite's bound-parameter limit on a large window.
        matched = [
            row
            for row in (await db.execute(ordered)).all()
            if _clean_merchant_label(row.counterparty_name) == merchant_value
        ]
        total_rows = len(matched)
        rows = matched[: body.limit]
    else:
        total_rows = int((await db.execute(count_query)).scalar_one() or 0)
        rows = list((await db.execute(ordered.limit(body.limit))).all())

    response_rows = [
        ReportDrilldownRow(
            id=row.id,
            booking_date=row.booking_date,
            amount=_booking_money(row.amount_minor, row.amount, row.currency),
            currency=row.currency,
            account_id=row.account_id,
            account_name=row.account_name,
            category_id=row.category_id,
            category_name=row.category_name,
            counterparty_name=row.counterparty_name,
            description=row.description,
            is_internal_transfer=bool(row.is_internal_transfer),
        )
        for row in rows
    ]

    return ReportDrilldownResponse(
        datasource_key=body.datasource_key,
        total_rows=total_rows,
        rows=response_rows,
    )
