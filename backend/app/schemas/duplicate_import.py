"""What the app says about a statement imported twice, and what a repair did (#847)."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class DoubleImportStatus(BaseModel):
    """The stored count of rows a re-imported statement left behind — never measured on the request.

    The scan is a self-join over the whole ledger (0.33 s on 50k rows, about 4 s on 200k); it runs
    once per process start and after every import, merge, unmerge and repair, in the background,
    and this reads the figure it stored. Until the first measurement has finished `measured` is
    false and the counts are zero — a screen shows nothing rather than a guess.
    """

    measured: bool = Field(..., description="Whether the background scan has run since the ledger last changed. False means the counts below are not yet known — ask again in a few seconds.")
    hidden_rows: int = Field(..., description="Rows a repair would hide: the later copy of every pair whose two rows did not arrive together (one file, or two ids the bank issued) and are not told apart by their source-line keys (a copy hidden behind either row counting as that row), excluding manual (cash) rows and clusters where the reader's own work disagrees.")
    pairs: int = Field(..., description="Every pair the duplicates screen would show, uncapped — including pairs whose rows arrived together (one file listing a payment twice, or two ids the bank issued) and pairs their source-line keys tell apart, which the repair never hides.")
    measured_at: datetime | None = Field(default=None, description="When the stored figure was measured; null until the first scan finishes.")
    undo_available: bool = Field(..., description="Whether a record of an earlier repair exists, so that repair can be put back.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "measured": True,
                "hidden_rows": 1519,
                "pairs": 1520,
                "measured_at": "2026-09-19T21:04:11+02:00",
                "undo_available": False,
            }
        }
    )


class DoubleImportRepairResult(BaseModel):
    """What one press of the repair button did — the same as the command-line tool's `--apply`."""

    hidden: int = Field(..., description="Rows soft-merged into their survivor (`duplicate_of_id` set). Nothing is deleted; the Hidden tab and the undo put them back.")
    renamed: int = Field(..., description="Survivors that took the parsed counterparty name from the copy they hid, because their own name was the raw statement line.")
    backup: str = Field(..., description="Name of the database copy taken before anything changed, in the manual-backups directory.")

    model_config = ConfigDict(
        json_schema_extra={"example": {"hidden": 1519, "renamed": 1515, "backup": "balance.db.dupimport.20260919_210512.bak"}}
    )


class DoubleImportUndoResult(BaseModel):
    """What putting a repair back did: exactly the rows that repair hid, and the names it changed."""

    restored: int = Field(..., description="Rows made visible again.")
    hidden_by_run: int = Field(..., description="Rows the repair had hidden; the difference with `restored` is rows already unmerged by hand.")
    names_back: int = Field(..., description="Survivors whose original counterparty name was put back.")

    model_config = ConfigDict(json_schema_extra={"example": {"restored": 1519, "hidden_by_run": 1519, "names_back": 1515}})
