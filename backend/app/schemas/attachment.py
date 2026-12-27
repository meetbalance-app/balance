from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.money import AmountNumber

AttachmentOcrStatusLiteral = Literal["processing", "unmatched", "matched", "ocr_failed"]


class AttachmentOcrAmountCandidate(BaseModel):
    """A candidate amount extracted from a receipt via OCR with its scoring signals."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "amount": 42.5,
                "score": 8,
                "has_decimals": True,
                "has_currency": True,
                "line_has_total_keyword": True,
            }
        }
    )

    amount: AmountNumber = Field(..., description="Candidate monetary amount detected on the receipt.")
    score: int = Field(..., description="Heuristic confidence score for this candidate amount.")
    has_decimals: bool = Field(..., description="Whether the detected amount includes decimal digits.")
    has_currency: bool = Field(..., description="Whether a currency symbol was found near the amount.")
    line_has_total_keyword: bool = Field(
        ...,
        description="Whether the source line contained a total-like keyword (e.g. 'total').",
    )


class AttachmentRead(BaseModel):
    """A stored transaction attachment with its OCR status and extracted metadata."""

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": 1,
                "user_id": 1,
                "transaction_id": "txn_abc123",
                "filename": "receipt.pdf",
                "storage_path": "data/attachments/1/receipt.pdf",
                "file_missing": False,
                "content_type": "application/pdf",
                "file_size": 102400,
                "ocr_status": "matched",
                "extracted_amount": 42.5,
                "extracted_date": "2026-06-18",
                "ocr_amount_candidates": [
                    {
                        "amount": 42.5,
                        "score": 8,
                        "has_decimals": True,
                        "has_currency": True,
                        "line_has_total_keyword": True,
                    }
                ],
                "created_at": "2026-06-19T09:00:00Z",
            }
        },
    )

    id: int = Field(..., description="Unique identifier of the attachment.")
    user_id: int | None = Field(..., description="Identifier of the owning user, if assigned.")
    transaction_id: str | None = Field(default=None, description="Identifier of the linked transaction, if any.")
    filename: str = Field(..., description="Original file name of the uploaded attachment.")
    storage_path: str = Field(..., description="Server-side path where the file is stored.")
    file_missing: bool = Field(
        default=False,
        description=(
            "True when the row names a file that is no longer on disk. A row outlives its file: "
            "the one-shot relocation leaves such a row alone rather than move the breakage, so "
            "the screen has to say so instead of offering a download that answers 404."
        ),
    )
    content_type: str = Field(..., description="MIME type of the stored file.")
    file_size: int = Field(..., description="Size of the stored file in bytes.")
    ocr_status: AttachmentOcrStatusLiteral = Field(..., description="Current OCR processing status of the attachment.")
    extracted_amount: AmountNumber | None = Field(default=None, description="Amount extracted from the receipt via OCR, if any.")
    extracted_date: date | None = Field(default=None, description="Date extracted from the receipt via OCR, if any.")
    ocr_amount_candidates: list[AttachmentOcrAmountCandidate] = Field(
        default_factory=list,
        description="Ranked list of candidate amounts detected during OCR.",
    )
    created_at: datetime = Field(..., description="Timestamp when the attachment was created.")


class AttachmentLinkRequest(BaseModel):
    """Request payload to link an attachment to a transaction."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "transaction_id": "txn_abc123",
            }
        }
    )

    transaction_id: str = Field(..., min_length=1, description="Identifier of the transaction to link the attachment to.")
