"""What keying an old statement's rows from its file would do, and did (#1546). Counts only:
never an amount, a name or a line of the file."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.transaction import BankImportDateReading


class SourceKeyPlan(BaseModel):
    """What `POST /transactions/import/keys` would write for this file on this account; nothing is
    written to produce it."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "account_id": "acc_123",
                "lines": 89,
                "groups": 84,
                "rows_to_key": 86,
                "groups_to_key": 81,
                "groups_refused": 2,
                "groups_already_keyed": 1,
            }
        }
    )

    account_id: str = Field(description="The account the file's lines are matched against.")
    lines: int = Field(description="Lines the file was read into.")
    groups: int = Field(description="Distinct (booking date, amount) groups among those lines.")
    rows_to_key: int = Field(description="Rows on the account that would take the key of their line.")
    groups_to_key: int = Field(description="Groups whose rows would take a key: the file and the account hold the same number of rows there.")
    groups_refused: int = Field(description="Groups left alone because the file and the account hold a different number of rows there, or a line could not be read raw.")
    groups_already_keyed: int = Field(description="Groups left alone because a row there already carries a key.")
    date_reading: BankImportDateReading | None = Field(
        default=None,
        description=(
            "How a CSV's dates such as 09/10/2026 were read and what decided it, as the import "
            "preview says it (#1831, #1866), so the screen can ask the reader; null for a file "
            "without such a date."
        ),
    )


class SourceKeysWritten(BaseModel):
    """What keying the file's rows came to: the keys written, and the groups left alone."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "account_id": "acc_123",
                "written": 86,
                "groups_refused": 2,
                "groups_already_keyed": 1,
                "backup": "balance.db.stamphash.20260926_031500.bak",
            }
        }
    )

    account_id: str = Field(description="The account whose rows were keyed.")
    written: int = Field(description="Rows that now carry the key of their line; nothing else about them changed.")
    groups_refused: int = Field(description="Groups left alone because the file and the account hold a different number of rows there.")
    groups_already_keyed: int = Field(description="Groups left alone because a row there already carried a key.")
    backup: str = Field(description="The name of the database copy taken before writing; empty when nothing was written.")
