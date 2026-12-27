"""Receipt attachments with local OCR pipeline (A8).

Files are stored in a local vault under ``data/attachments/{user_id}`` — inside the only directory
the hardened service is allowed to write. Receipts uploaded before that move still live under
``storage/attachments/{user_id}`` and are still served from there; ``services.local_files`` copies
them across once, at startup.
OCR and matching run asynchronously in FastAPI background tasks.
"""
from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.demo import limit_files_in_demo
from app.api.deps import get_db
from app.api.upload_content import receipt_type
from app.core.config import ATTACHMENTS_DIR, BASE_DIR, LEGACY_ATTACHMENTS_DIR
from app.core.timezone import now_utc
from app.models.auth import AuthUser
from app.models.transaction import Transaction
from app.models.transaction_attachment import AttachmentOcrStatus, TransactionAttachment
from app.schemas.attachment import AttachmentLinkRequest, AttachmentRead
from app.services.activity_log import record as record_activity
from app.services.receipt_ocr import process_attachment_ocr

router = APIRouter()

_MAX_BYTES = 10 * 1024 * 1024  # 10 MB per bijlage.
_ALLOWED_CONTENT_TYPES = {  # and the suffix a file of the type is stored under (#2119)
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/heic": ".heic",
    "image/heif": ".heif",
    "application/pdf": ".pdf",
}


def _to_read(att: TransactionAttachment) -> AttachmentRead:
    """The row, plus whether the file it names is still there: `_readable_stored_file`, which both
    download routes answer, so the label on the screen and the response to the click agree."""
    status_value = att.ocr_status.value if isinstance(att.ocr_status, AttachmentOcrStatus) else str(att.ocr_status)
    return AttachmentRead(
        id=att.id,
        user_id=att.user_id,
        transaction_id=att.transaction_id,
        filename=att.filename,
        storage_path=att.storage_path,
        content_type=att.content_type,
        file_size=att.file_size,
        ocr_status=status_value,
        extracted_amount=att.extracted_amount,
        extracted_date=att.extracted_date,
        ocr_amount_candidates=att.ocr_amount_candidates or [],
        created_at=att.created_at,
        file_missing=_readable_stored_file(att.storage_path) is None,
    )


def _absolute_storage_path(storage_path: str) -> Path:
    candidate = Path(storage_path)
    if not candidate.is_absolute():
        candidate = BASE_DIR / candidate
    return candidate


def _relative_storage_path(path: Path) -> str:
    """The path a row stores: relative to `backend/` when the file is under it, else absolute (#1736).

    Every reader resolves a relative path against `BASE_DIR` and takes an absolute one as it is, so
    a data folder elsewhere (`BALANCE_DATA_DIR`) needs no second convention.
    """
    resolved = path.resolve()
    try:
        return resolved.relative_to(BASE_DIR.resolve()).as_posix()
    except ValueError:
        return resolved.as_posix()


def _readable_stored_file(storage_path: str) -> Path | None:
    """The file this row names, if it is a real file inside a directory we own. Else None.

    TWO ROOTS, AND BOTH ARE CURRENT. Receipts written before the move live under
    `storage/attachments/` until the one-shot relocation gets to them: containment against the new
    root alone would answer "File not found" about a file the process is looking straight at.
    Still strict containment (`root in parents`, after `resolve()`): a stored path that escapes
    both trees is refused.
    """
    resolved = _absolute_storage_path(storage_path).resolve()
    roots = (ATTACHMENTS_DIR.resolve(), LEGACY_ATTACHMENTS_DIR.resolve())
    if not any(root in resolved.parents for root in roots):
        return None
    return resolved if resolved.is_file() else None


async def _resolve_effective_user_id(db: AsyncSession, request: Request, *, required: bool = False) -> int | None:
    state_user_id = getattr(request.state, "user_id", None)
    if isinstance(state_user_id, int):
        return state_user_id

    fallback = await db.scalar(select(AuthUser.id).order_by(AuthUser.id).limit(1))
    if fallback is not None:
        return int(fallback)

    if required:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
        )
    return None


async def _get_attachment_for_user(
    *,
    db: AsyncSession,
    user_id: int | None,
    attachment_id: int,
) -> TransactionAttachment:
    query = select(TransactionAttachment).where(TransactionAttachment.id == attachment_id)
    if user_id is None:
        query = query.where(TransactionAttachment.user_id.is_(None))
    else:
        query = query.where(TransactionAttachment.user_id == user_id)

    attachment = await db.scalar(query)
    if attachment is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Attachment not found",
        )
    return attachment


async def _validate_transaction_id(db: AsyncSession, transaction_id: str) -> None:
    txn = await db.get(Transaction, transaction_id)
    if txn is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transaction not found",
        )


async def _store_attachment(
    *,
    db: AsyncSession,
    background_tasks: BackgroundTasks,
    user_id: int | None,
    file: UploadFile,
    transaction_id: str | None,
) -> TransactionAttachment:
    if transaction_id is not None:
        await _validate_transaction_id(db, transaction_id)

    # No type, or octet-stream (most browsers' for a HEIC photo), leaves it to the bytes (#2119).
    content_type = file.content_type or "application/octet-stream"
    if content_type not in _ALLOWED_CONTENT_TYPES and content_type != "application/octet-stream":
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only images (png/jpeg/webp/heic/heif) and pdf are allowed.",
        )

    data = await file.read(_MAX_BYTES + 1)
    if len(data) > _MAX_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"File too large (max {_MAX_BYTES // (1024 * 1024)} MB).",
        )
    content_type = receipt_type(data, file.filename, content_type)

    user_folder = str(user_id) if user_id is not None else "_legacy"
    user_dir = ATTACHMENTS_DIR / user_folder
    user_dir.mkdir(parents=True, exist_ok=True)

    # The OCR picks its PDF path by the suffix too: an image whose name read as `.pdf` failed there.
    stored_name = f"{uuid.uuid4().hex}{_ALLOWED_CONTENT_TYPES.get(content_type, '')}"
    abs_path = user_dir / stored_name
    storage_path = _relative_storage_path(abs_path)
    abs_path.write_bytes(data)

    try:
        attachment = TransactionAttachment(
            user_id=user_id,
            transaction_id=transaction_id,
            filename=(file.filename or stored_name)[:255],
            storage_path=storage_path,
            content_type=content_type,
            file_size=len(data),
            ocr_status=AttachmentOcrStatus.processing,
        )
        db.add(attachment)
        # The activity log (19 September 2026): the file's name and size, never what it says.
        record_activity(
            db,
            kind="receipt",
            event="receipt.uploaded",
            detail={"filename": attachment.filename, "kilobytes": max(1, len(data) // 1024)},
        )
        await db.commit()
    except Exception:
        # The row did not land, so its file does not stay either (#1736): nothing would point at it.
        abs_path.unlink(missing_ok=True)
        raise
    await db.refresh(attachment)

    background_tasks.add_task(process_attachment_ocr, attachment.id)
    return attachment


@router.get(
    "/attachments/inbox",
    response_model=list[AttachmentRead],
    summary="List unmatched receipt inbox",
    description=(
        "Returns attachments where transaction_id is null for the current user. "
        "Use `status` to filter processing/failed/manual-match queues."
    ),
)
async def list_unmatched_receipts(
    request: Request,
    status_filter: AttachmentOcrStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
    db: AsyncSession = Depends(get_db),
) -> list[AttachmentRead]:
    """List the current user's unmatched receipts (no linked transaction), optionally filtered by OCR status."""
    user_id = await _resolve_effective_user_id(db, request)

    query = select(TransactionAttachment).where(TransactionAttachment.transaction_id.is_(None))
    if user_id is None:
        query = query.where(TransactionAttachment.user_id.is_(None))
    else:
        query = query.where(TransactionAttachment.user_id == user_id)

    query = query.order_by(TransactionAttachment.created_at.desc(), TransactionAttachment.id.desc()).limit(limit)

    if status_filter is not None:
        query = query.where(TransactionAttachment.ocr_status == status_filter)

    rows = (await db.execute(query)).scalars().all()
    return [_to_read(row) for row in rows]


@router.post(
    "/attachments",
    response_model=AttachmentRead,
    status_code=status.HTTP_201_CREATED,
    summary="Upload receipt attachment",
    description=(
        "Uploads a file to local vault storage and starts OCR/matching in the "
        "background. Optional `transaction_id` links immediately; otherwise it "
        "lands in the unmatched receipts inbox."
    ),
    responses={404: {"description": "Transaction not found"}, 413: {"description": "File too large"}, 415: {"description": "Unsupported file type"}},
    dependencies=[Depends(limit_files_in_demo)],
)
async def upload_attachment(
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    transaction_id: str | None = Form(default=None),
    db: AsyncSession = Depends(get_db),
) -> AttachmentRead:
    """Upload a receipt to vault storage and queue OCR; links it to a transaction when one is given."""
    user_id = await _resolve_effective_user_id(db, request)
    attachment = await _store_attachment(
        db=db,
        background_tasks=background_tasks,
        user_id=user_id,
        file=file,
        transaction_id=transaction_id,
    )
    return _to_read(attachment)


@router.post(
    "/attachments/{attachment_id}/link",
    response_model=AttachmentRead,
    summary="Link receipt to transaction",
)
async def link_attachment(
    attachment_id: int,
    body: AttachmentLinkRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> AttachmentRead:
    """Link an inbox receipt to a transaction and mark it as matched."""
    user_id = await _resolve_effective_user_id(db, request)
    attachment = await _get_attachment_for_user(db=db, user_id=user_id, attachment_id=attachment_id)
    await _validate_transaction_id(db, body.transaction_id)

    attachment.transaction_id = body.transaction_id
    attachment.ocr_status = AttachmentOcrStatus.matched

    record_activity(
        db, kind="receipt", event="receipt.linked", detail={"filename": attachment.filename}
    )
    await db.commit()
    await db.refresh(attachment)
    return _to_read(attachment)


@router.post(
    "/attachments/{attachment_id}/unlink",
    response_model=AttachmentRead,
    summary="Unlink receipt from transaction",
)
async def unlink_attachment(
    attachment_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> AttachmentRead:
    """Unlink a receipt from its transaction and return it to the unmatched inbox."""
    user_id = await _resolve_effective_user_id(db, request)
    attachment = await _get_attachment_for_user(db=db, user_id=user_id, attachment_id=attachment_id)

    attachment.transaction_id = None
    attachment.ocr_status = AttachmentOcrStatus.unmatched
    attachment.unlinked_at = now_utc()

    await db.commit()
    await db.refresh(attachment)
    return _to_read(attachment)


@router.post(
    "/attachments/{attachment_id}/rerun-ocr",
    response_model=AttachmentRead,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Re-run OCR for attachment",
)
async def rerun_attachment_ocr(
    attachment_id: int,
    request: Request,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
) -> AttachmentRead:
    """Re-run OCR on an unmatched attachment, clearing previous extractions and re-queueing processing."""
    user_id = await _resolve_effective_user_id(db, request)
    attachment = await _get_attachment_for_user(db=db, user_id=user_id, attachment_id=attachment_id)

    if attachment.transaction_id is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Attachment is already linked. Unlink it before rerunning OCR.",
        )

    if attachment.ocr_status == AttachmentOcrStatus.processing:
        return _to_read(attachment)

    attachment.ocr_status = AttachmentOcrStatus.processing
    attachment.extracted_amount = None
    attachment.extracted_date = None
    attachment.ocr_amount_candidates = None
    await db.commit()
    await db.refresh(attachment)

    background_tasks.add_task(process_attachment_ocr, attachment.id)
    return _to_read(attachment)


@router.get(
    "/attachments/{attachment_id}/file",
    response_class=FileResponse,
    summary="Stream attachment file",
)
async def stream_attachment_file(
    attachment_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    """Stream the stored file for an attachment owned by the authenticated user."""
    user_id = await _resolve_effective_user_id(db, request)
    attachment = await _get_attachment_for_user(db=db, user_id=user_id, attachment_id=attachment_id)

    resolved = _readable_stored_file(attachment.storage_path)
    if resolved is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File not found",
        )

    return FileResponse(
        path=resolved,
        media_type=attachment.content_type,
        filename=attachment.filename,
    )


@router.delete(
    "/attachments/{attachment_id}",
    response_model=dict[str, bool],
    summary="Delete attachment",
)
async def delete_attachment_by_id(
    attachment_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, bool]:
    """Delete an attachment by id (and its stored file) for the authenticated user."""
    user_id = await _resolve_effective_user_id(db, request)
    attachment = await _get_attachment_for_user(db=db, user_id=user_id, attachment_id=attachment_id)

    record_activity(
        db, kind="receipt", event="receipt.deleted", detail={"filename": attachment.filename}
    )
    await db.delete(attachment)
    await db.commit()
    return {"deleted": True}


@router.get(
    "/{transaction_id}/attachments",
    response_model=list[AttachmentRead],
    summary="List attachments",
    description="Returns all attachments for a transaction, sorted by upload time.",
)
async def list_attachments(
    transaction_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> list[AttachmentRead]:
    """List all attachments linked to a transaction for the authenticated user, oldest first."""
    user_id = await _resolve_effective_user_id(db, request)
    result = await db.execute(

            select(TransactionAttachment)
            .where(TransactionAttachment.transaction_id == transaction_id)
            .where(
                TransactionAttachment.user_id.is_(None)
                if user_id is None
                else TransactionAttachment.user_id == user_id
            )
            .order_by(TransactionAttachment.created_at.asc())

    )
    return [_to_read(a) for a in result.scalars().all()]


@router.post(
    "/{transaction_id}/attachments",
    response_model=AttachmentRead,
    status_code=status.HTTP_201_CREATED,
    summary="Upload attachment",
    description="Upload an attachment for a transaction and process OCR in background.",
    responses={404: {"description": "Transaction not found"}, 413: {"description": "File too large"}, 415: {"description": "Unsupported file type"}},
    dependencies=[Depends(limit_files_in_demo)],
)
async def upload_attachment_for_transaction(
    transaction_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
) -> AttachmentRead:
    """Upload an attachment already linked to the given transaction and process OCR in the background."""
    user_id = await _resolve_effective_user_id(db, request)
    attachment = await _store_attachment(
        db=db,
        background_tasks=background_tasks,
        user_id=user_id,
        file=file,
        transaction_id=transaction_id,
    )
    return _to_read(attachment)


@router.get(
    "/{transaction_id}/attachments/{attachment_id}",
    response_class=FileResponse,
    summary="Download attachment",
    responses={404: {"description": "Attachment not found"}},
)
async def download_attachment(
    transaction_id: str,
    attachment_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> FileResponse:
    """Download a transaction's attachment file, verifying it belongs to that transaction."""
    user_id = await _resolve_effective_user_id(db, request)
    att = await _get_attachment_for_user(db=db, user_id=user_id, attachment_id=attachment_id)
    if att.transaction_id != transaction_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Attachment not found",
        )

    resolved = _readable_stored_file(att.storage_path)
    if resolved is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="File not found",
        )
    return FileResponse(
        resolved,
        media_type=att.content_type,
        filename=att.filename,
    )


@router.delete(
    "/{transaction_id}/attachments/{attachment_id}",
    response_model=dict[str, bool],
    summary="Delete attachment",
    responses={404: {"description": "Attachment not found"}},
)
async def delete_attachment(
    transaction_id: str,
    attachment_id: int,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, bool]:
    """Delete a transaction's attachment (and its stored file), verifying it belongs to that transaction."""
    user_id = await _resolve_effective_user_id(db, request)
    att = await _get_attachment_for_user(db=db, user_id=user_id, attachment_id=attachment_id)
    if att.transaction_id != transaction_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Attachment not found",
        )

    await db.delete(att)
    await db.commit()
    return {"deleted": True}
