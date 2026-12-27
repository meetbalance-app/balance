from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    ValidationInfo,
    computed_field,
    field_validator,
    model_validator,
)

from app.core.money import Money, decimal_from_json, round_money
from app.core.timezone import today_local
from app.schemas.account import read_odd_codes, twin_code
from app.schemas.base_currency import BASE_CURRENCY_DESCRIPTION, EurNamesKept
from app.schemas.dashboard import (
    CYCLE_BY_READER,
    CYCLE_BY_READER_GIVEN,
    CYCLE_KEPT,
    START_DATE_KEPT,
)
from app.schemas.money import AmountNumber, MoneyNumber, MoneyTwins, Score


class TransactionBase(BaseModel):
    """Shared transaction fields used by create and read schemas."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "account_id": "acc_123",
                "booking_date": "2026-06-15",
                "value_date": "2026-06-16",
                "transaction_date": "2026-06-14",
                "amount": -52.40,
                "currency": "EUR",
                "counterparty_name": "Albert Heijn",
                "counterparty_iban": "NL91ABNA0417164300",
                "description": "Groceries",
            }
        }
    )

    account_id: str | None = Field(
        default=None, description="Identifier of the account this transaction belongs to."
    )
    booking_date: date = Field(
        ..., description="Date the bank processed the transaction (authoritative for sorting)."
    )
    value_date: date | None = Field(
        default=None, description="Date the amount affected the account balance."
    )
    transaction_date: date | None = Field(
        default=None, description="Actual moment the payment occurred (may fall on a weekend)."
    )
    currency: str = Field(..., max_length=3, description="ISO 4217 currency code of the amount.")
    counterparty_name: str | None = Field(
        default=None, max_length=255, description="Name of the counterparty (payer or payee)."
    )
    counterparty_iban: str | None = Field(
        default=None, max_length=34, description="IBAN of the counterparty, if known."
    )
    description: str | None = Field(
        default=None, max_length=500, description="Free-text description of the transaction."
    )


class ManualTransactionCreate(BaseModel):
    """Create a manual (cash) transaction on a manual account (AB F11)."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "account_id": "acc_cash",
                "booking_date": "2026-06-15",
                "amount": -12.50,
                "description": "Coffee",
                "counterparty_name": "Local cafe",
                "category_id": "cat_dining",
                "kind": "expense",
                "notes": "Paid in cash",
                "tags": ["cash"],
            }
        }
    )

    account_id: str = Field(..., description="Identifier of the manual account to add the transaction to.")
    booking_date: date = Field(..., description="Date the transaction occurred.")
    amount: AmountNumber = Field(..., description="Positive = income, negative = expense.")
    description: str | None = Field(
        default=None, max_length=500, description="Free-text description of the transaction."
    )
    counterparty_name: str | None = Field(
        default=None, max_length=255, description="Name of the counterparty (payer or payee)."
    )
    category_id: str | None = Field(
        default=None, description="Optional category to assign to the transaction."
    )
    kind: Literal["income", "expense", "transfer"] | None = Field(
        default=None,
        description=(
            "What this row is (#1074): 'income' makes the amount positive and 'expense' negative "
            "whatever sign was typed; 'transfer' keeps the typed sign (negative leaves this "
            "account), sets is_internal_transfer and files the row under the internal category. "
            "Absent: the amount stands as typed, as before."
        ),
    )
    notes: str | None = Field(
        default=None, max_length=2000, description="Free-text note, the same field the detail panel edits."
    )
    tags: list[str] | None = Field(
        default=None, description="User-defined tags; trimmed, de-duplicated without case, empties dropped."
    )

    @model_validator(mode="after")
    def _tidy_tags(self) -> ManualTransactionCreate:
        if self.tags is not None:
            seen: set[str] = set()
            tidy: list[str] = []
            for raw in self.tags:
                tag = raw.strip()
                if tag and tag.casefold() not in seen:
                    seen.add(tag.casefold())
                    tidy.append(tag)
            self.tags = tidy
        return self

    def signed_amount(self) -> Decimal:
        """The amount with the sign its kind gives it — the one number the endpoint stores and moves
        the balance by. No kind: as typed."""
        if self.kind == "income":
            return self.amount.copy_abs()
        if self.kind == "expense":
            return self.amount.copy_abs().copy_negate()
        return self.amount


class TransactionSplit(BaseModel):
    """One part of a split transaction (F8)."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "category_id": "cat_groceries",
                "amount": -30.00,
                "note": "Shared with roommate",
            }
        }
    )

    category_id: str = Field(..., description="Category assigned to this part of the split.")
    amount: AmountNumber = Field(..., description="Partial amount (same sign as the transaction).")
    note: str | None = Field(
        default=None, max_length=255, description="Optional note describing this split part."
    )


class TransactionSplitRead(BaseModel):
    """One part of a split transaction (F8), its amount in the transaction's currency."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"category_id": "cat_groceries", "amount": -30.00, "note": "Shared with roommate"}
        }
    )

    category_id: str = Field(..., description="Category assigned to this part of the split.")
    amount: MoneyNumber | None = Field(
        ...,
        description=(
            "Partial amount (same sign as the transaction); null for a part stored before an amount "
            "that is not a finite number was refused (#1624)."
        ),
    )
    note: str | None = Field(default=None, description="Optional note describing this split part.")


def _part_read(part: Any, code: str) -> Any:
    part = part.model_dump() if isinstance(part, BaseModel) else part
    if not isinstance(part, Mapping) or isinstance(part.get("amount"), Money):
        return part
    try:
        amount: Money | None = round_money(decimal_from_json(part.get("amount")), code)
    except (TypeError, ValueError):
        amount = None
    return {**part, "amount": amount}


def read_split_parts(parts: Any, currency: str | None) -> Any:
    if not isinstance(parts, list):
        return parts
    return [_part_read(part, twin_code(currency or "")) for part in parts]


class TransactionUpdate(BaseModel):
    """
    Partial update for manual overrides.

    Setting any field marks `is_manual_override=True` to protect
    this transaction from future automated categorization runs.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "category_id": "cat_groceries",
                "is_internal_transfer": False,
                "notes": "Reimbursed by employer",
                "tags": ["work", "reimbursable"],
                "splits": [],
                "is_recurring_override": False,
            }
        }
    )

    category_id: str | None = Field(
        default=None, description="Category to assign to the transaction."
    )
    is_internal_transfer: bool | None = Field(
        default=None, description="Whether to mark the transaction as an internal transfer."
    )
    excluded_from_reports: bool | None = Field(
        default=None,
        description=(
            "Leave this one booking out of income, spending and cashflow (true), or count it again "
            "(false). Its account and balance are untouched (#604, F13)."
        ),
    )
    notes: str | None = Field(
        default=None, max_length=2000, description="Free-text note attached to the transaction."
    )
    counterparty_label: str | None = Field(
        default=None,
        max_length=120,
        description=(
            "The reader's own name for the counterparty (#1234), beside the bank's text; empty "
            "clears it. Display only — rules, the memory and the model keep matching on "
            "`counterparty_name`. Does not set the override flag."
        ),
    )
    tags: list[str] | None = Field(
        default=None, description="List of user-defined tags for the transaction."
    )
    splits: list[TransactionSplit] | None = Field(
        default=None, description="Split parts that divide the transaction across categories."
    )
    is_recurring_override: bool | None = Field(
        default=None, description="Manual override for the detected recurring/subscription flag."
    )
    reset_to_default: bool | None = Field(
        default=None,
        description="Reset to the engine's default category and clear the manual override.",
    )
    # THE FIELDS A ROW TYPED BY HAND MAY CHANGE (#1066, owner's decision of 19 September 2026,
    # form A). On a synced or imported row these five are the bank's facts and are refused (422);
    # on a manual row (`manual_` id on a manual account) they are the reader's, and the account
    # balance the entry moved follows the change.
    amount: AmountNumber | None = Field(
        default=None,
        description=(
            "New amount, manual rows only: the manual account's balance moves by the difference. "
            "Refused on a synced or imported row. A split that no longer adds up is refused too."
        ),
    )
    booking_date: date | None = Field(
        default=None,
        description="New booking date, manual rows only; the value date follows it.",
    )
    account_id: str | None = Field(
        default=None,
        description=(
            "Move the row to another MANUAL account, manual rows only: the old account's balance "
            "gives the amount back and the new one takes it."
        ),
    )
    counterparty_name: str | None = Field(
        default=None,
        max_length=255,
        description="New counterparty name, manual rows only; empty clears it.",
    )
    description: str | None = Field(
        default=None,
        max_length=500,
        description="New free-text description, manual rows only; empty clears it.",
    )


class TransferCandidateRead(BaseModel):
    """A row that could be the other leg of a transfer (#1075): the same amount the other way, on
    another account, within a fortnight, not yet paired. Which one it is, the reader decides."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "eb_txn_def456",
                "account_id": "acc_456",
                "booking_date": "2026-06-16",
                "amount": 250.0,
                "currency": "EUR",
                "counterparty_name": "J. de Vries",
                "description": "Savings",
                "days_apart": 1,
            }
        },
    )

    id: str = Field(description="The candidate row's id — what the pick sends as `partner_id`.")
    account_id: str = Field(description="The other account the row is on.")
    booking_date: date = Field(description="The candidate's booking date.")
    amount: MoneyNumber = Field(description="The candidate's own signed amount — the row's amount the other way.")
    currency: str = Field(description="ISO 4217 currency code; the same as the row's.")
    counterparty_name: str | None = Field(default=None, description="The candidate's counterparty text, as the bank gave it.")
    description: str | None = Field(default=None, description="The candidate's description, as the bank gave it.")
    days_apart: int = Field(description="Days between this row's booking date and the row it would pair with.")


class TransferPartnerLink(BaseModel):
    """The reader names the other leg (#1075): the two rows become one internal transfer."""

    model_config = ConfigDict(extra="forbid", json_schema_extra={"example": {"partner_id": "eb_txn_def456"}})

    partner_id: str = Field(min_length=1, max_length=128, description="The transaction on the other account.")


class TransactionRead(MoneyTwins, TransactionBase):
    """Full transaction representation returned by the API."""

    money_twins = {"amount": ("amount_minor", "currency")}

    @model_validator(mode="before")
    @classmethod
    def _twins_of_odd_codes(cls, data: Any) -> Any:
        return read_odd_codes(data, cls.money_twins)

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": "eb_txn_abc123",
                "account_id": "acc_123",
                "booking_date": "2026-06-15",
                "amount": -52.40,
                "currency": "EUR",
                "counterparty_name": "Albert Heijn",
                "description": "Groceries",
                "category_id": "cat_groceries",
                "is_manual_override": False,
                "is_locked_by_user": False,
                "is_auto_categorized": True,
                "is_internal_transfer": False,
                "is_subscription": False,
                "is_fixed_cost": False,
                "attachment_count": 0,
                "created_at": "2026-06-15T08:30:00Z",
                "updated_at": "2026-06-15T08:30:00Z",
            }
        },
    )

    # SQLite does not enforce VARCHAR(n): a read model reports what is stored, as `AccountRead`.
    amount: MoneyNumber = Field(
        ...,
        description="Positive = credit (income), negative = debit (expense).",
        examples=[-52.40],
    )
    currency: str = Field(..., description="ISO 4217 currency code of the amount.")
    counterparty_name: str | None = Field(
        default=None, description="Name of the counterparty (payer or payee)."
    )
    counterparty_iban: str | None = Field(
        default=None, description="IBAN of the counterparty, if known."
    )
    description: str | None = Field(
        default=None, description="Free-text description of the transaction."
    )

    id: str = Field(..., description="Unique identifier of the transaction.")
    category_id: str | None = Field(
        default=None, description="Category currently assigned to the transaction."
    )
    default_category_id: str | None = Field(
        default=None, description="The engine's auto-assigned category — the one to reset an override back to."
    )
    categorization_confidence: float | None = Field(
        default=None, description="Confidence of the auto-categorisation (mainly meaningful for the ML stage)."
    )
    is_manual_override: bool = Field(
        ..., description="True when a user manually edited the transaction (skips auto-categorization)."
    )
    is_locked_by_user: bool = Field(
        ..., description="True when the user has locked the transaction against changes."
    )
    is_auto_categorized: bool = Field(
        default=False, description="True when the category was assigned by the rule engine."
    )
    is_internal_transfer: bool = Field(
        ..., description="True when the transaction is an internal transfer between own accounts."
    )
    excluded_from_reports: bool = Field(
        default=False,
        description="True when the reader left this booking out of the totals; it still counts in its balance.",
    )
    duplicate_of_id: str | None = Field(
        default=None,
        description=(
            "The transaction this one was soft-merged into, when it was. Null for every visible "
            "row: the default listing already excludes merged ones, so this is only ever set on "
            "the `merged_only` view. It is what lets the recovery surface group hidden rows by the "
            "merge they belong to rather than listing them loose."
        ),
    )
    import_run_id: str | None = Field(
        default=None,
        description=(
            "The statement import that wrote this row (#1041), if one did; the Hidden tab of the "
            "duplicates dialog reads it beside `GET /transactions/import/runs` to put the rows an "
            "undo hid under their import. Null for a synced or hand-typed row."
        ),
    )
    is_subscription: bool = Field(
        default=False, description="True when the transaction is detected as a recurring subscription."
    )
    is_fixed_cost: bool = Field(
        default=False, description="True when the transaction is classified as a fixed cost."
    )
    matched_transfer_id: str | None = Field(
        default=None, description="Identifier of the counterpart transaction in a matched transfer."
    )
    matched_transfer_account_id: str | None = Field(
        default=None,
        description=(
            "Account the counterpart leg belongs to. Filled by the list endpoint so a reader can "
            "be told where a transfer went without the counterpart having to be on screen."
        ),
    )
    notes: str | None = Field(default=None, description="Free-text note attached to the transaction.")
    tags: list[str] | None = Field(
        default=None, description="List of user-defined tags for the transaction."
    )
    splits: list[TransactionSplitRead] | None = Field(
        default=None, description="Split parts that divide the transaction across categories."
    )

    @field_validator("splits", mode="before")
    @classmethod
    def _split_parts_read(cls, value: Any, info: ValidationInfo) -> Any:
        return read_split_parts(value, info.data.get("currency"))

    raw_payload: dict[str, Any] | None = Field(
        default=None, description="Original raw payload received from the bank provider."
    )
    original_description: str | None = Field(
        default=None, description="Original description before any cleaning or enrichment."
    )
    categorization_source: str | None = Field(
        default=None, description="Source that determined the category (e.g. rule, manual)."
    )
    counterparty_label: str | None = Field(
        default=None,
        description="The reader's own name for the counterparty (#1234), if they gave one; the bank's text stays in `counterparty_name`.",
    )
    merchant_clean_name: str | None = Field(
        default=None, description="Cleaned, human-readable merchant name."
    )
    merchant_id: int | None = Field(
        default=None, description="Identifier of the resolved merchant, if any."
    )
    is_recurring_override: bool | None = Field(
        default=None, description="Manual override for the detected recurring/subscription flag."
    )
    merchant_website_url: str | None = Field(
        default=None, description="Official website URL of the merchant, if known."
    )
    counterparty_bank_name: str | None = Field(
        default=None, description="Name of the counterparty's bank, derived from the IBAN."
    )
    attachment_count: int = Field(
        default=0, description="Number of attachments linked to the transaction."
    )
    running_balance: MoneyNumber | None = Field(
        default=None,
        description=(
            "What was left on the account right after this booking (#1077, F19), in the account's "
            "currency. Only on a list filtered to exactly one linked account and sorted by date; "
            "null everywhere else, and null where the account's balance is withheld."
        ),
    )
    created_at: datetime = Field(..., description="Timestamp when the transaction record was created.")
    updated_at: datetime = Field(..., description="Timestamp when the transaction record was last updated.")

    @computed_field(  # type: ignore[prop-decorator]
        description="Origin of the transaction, derived from the transaction ID prefix."
    )
    @property
    def import_source(self) -> str:
        """Derived from the transaction ID prefix."""
        if self.id.startswith("imp_stmt_"):
            return "statement_import"
        if self.id.startswith("manual_"):
            return "manual"
        if self.id[:1].isdigit():
            return "legacy_sync"
        return "psd2"


SubscriptionStatus = Literal["active", "paused", "pending_cancel", "canceled"]
SubscriptionBillingCycle = Literal["weekly", "monthly", "quarterly", "yearly", "unknown"]


class TransactionSubscriptionProfileRead(BaseModel):
    """Subscription/contract profile derived for a single transaction."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "transaction_id": "eb_txn_abc123",
                "key_kind": "iban",
                "key_value": "NL91ABNA0417164300",
                "is_subscription": True,
                "is_recurring_override": None,
                "profile_exists": True,
                "start_date": "2025-01-01",
                "contract_end_date": "2026-12-31",
                "notice_period_days": 30,
                "billing_cycle": "monthly",
                "status": "active",
            }
        }
    )

    transaction_id: str = Field(..., description="Identifier of the transaction this profile belongs to.")
    key_kind: Literal["iban", "name"] | None = Field(
        default=None, description="Which key identifies the subscription (counterparty IBAN or name)."
    )
    key_value: str | None = Field(
        default=None, description="Value of the subscription key (the IBAN or name)."
    )
    is_subscription: bool = Field(
        default=False, description="True when the transaction is detected as a subscription."
    )
    is_recurring_override: bool | None = Field(
        default=None, description="Manual override for the detected recurring/subscription flag."
    )
    profile_exists: bool = Field(
        default=False, description="True when a stored contract profile exists for this key."
    )
    start_date: date | None = Field(
        default=None, description="Start date of the subscription or contract."
    )
    contract_end_date: date | None = Field(
        default=None, description="End date of the contract, if applicable."
    )
    notice_period_days: int | None = Field(
        default=None, description="Notice period in days required to cancel the contract."
    )
    billing_cycle: SubscriptionBillingCycle | None = Field(
        default=None, description="Billing frequency of the subscription."
    )
    billing_cycle_by_reader: bool = Field(default=False, description=CYCLE_BY_READER)
    status: SubscriptionStatus | None = Field(
        default=None, description="Current lifecycle status of the subscription."
    )


class TransactionSubscriptionProfileUpsert(BaseModel):
    """Payload to create or update a transaction's subscription/contract profile."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "start_date": "2025-01-01",
                "contract_end_date": "2026-12-31",
                "notice_period_days": 30,
                "billing_cycle": "monthly",
                "status": "active",
            }
        }
    )

    start_date: date | None = Field(default=None, description=START_DATE_KEPT)
    contract_end_date: date | None = Field(
        default=None, description="End date of the contract, if applicable."
    )
    notice_period_days: int | None = Field(
        default=None, ge=0, description="Notice period in days required to cancel the contract."
    )
    billing_cycle: SubscriptionBillingCycle | None = Field(default=None, description=CYCLE_KEPT)
    billing_cycle_by_reader: bool | None = Field(default=None, description=CYCLE_BY_READER_GIVEN)
    status: SubscriptionStatus = Field(
        default="active", description="Current lifecycle status of the subscription."
    )


class CityCoordinatesRead(BaseModel):
    """Where a city is, as Balance's own table holds it (#1312: nothing is looked up outside)."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "query": "Amsterdam",
                "city": "Amsterdam",
                "latitude": 52.3676,
                "longitude": 4.9041,
                "country_code": "NL",
                "source": "nominatim",
            }
        }
    )

    query: str = Field(..., description="Original city query string that was resolved.")
    city: str = Field(..., description="Resolved canonical city name.")
    latitude: float = Field(..., description="Latitude of the resolved city in decimal degrees.")
    longitude: float = Field(..., description="Longitude of the resolved city in decimal degrees.")
    country_code: str | None = Field(
        default=None, description="ISO 3166-1 alpha-2 country code of the city."
    )
    source: str | None = Field(
        default=None,
        description="Where the row came from: 'nominatim' for the lookups made before #1312.",
    )


class TransactionFilter(BaseModel):
    """Query parameter schema for the transaction list endpoint."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "from_date": "2026-06-01",
                "to_date": "2026-06-30",
                "account_id": "acc_123",
                "direction": "debit",
                "exclude_internal": True,
                "search": "groceries",
                "page": 1,
                "page_size": 50,
            }
        }
    )

    from_date: date | None = Field(
        default=None, description="Only include transactions on or after this date."
    )
    to_date: date | None = Field(
        default=None, description="Only include transactions on or before this date."
    )
    account_id: str | None = Field(
        default=None, description="Filter to a single account by identifier."
    )
    account_ids: list[str] | None = Field(
        default=None, description="Filter to multiple accounts by identifier."
    )
    account_iban: str | None = Field(
        default=None, description="Filter to a single account by IBAN."
    )
    category_id: str | None = Field(
        default=None, description="Filter to a single category by identifier."
    )
    category_ids: list[str] | None = Field(
        default=None, description="Filter to multiple categories by identifier."
    )
    direction: Literal["debit", "credit"] | None = Field(
        default=None, description="Filter by transaction direction (debit or credit)."
    )
    exclude_internal: bool = Field(
        default=False, description="When true, exclude internal transfers from the results."
    )
    search: str | None = Field(
        default=None,
        max_length=100,
        description="Full-text search on description, counterparty fields and transaction id.",
    )
    min_amount: AmountNumber | None = Field(
        default=None, description="Only include transactions with an amount at or above this value."
    )
    max_amount: AmountNumber | None = Field(
        default=None, description="Only include transactions with an amount at or below this value."
    )
    page: int = Field(default=1, ge=1, description="1-based page number to return.")
    page_size: int = Field(default=50, ge=1, le=1000, description="Number of items per page.")

    @model_validator(mode="after")
    def _reject_future_dates(self) -> TransactionFilter:
        """Item 5.4 — future-date filters return 422 instead of an empty result set."""
        today = today_local()
        if self.from_date and self.from_date > today:
            raise ValueError(f"from_date {self.from_date.isoformat()} is in the future")
        if self.to_date and self.to_date > today:
            raise ValueError(f"to_date {self.to_date.isoformat()} is in the future")
        if self.from_date and self.to_date and self.from_date > self.to_date:
            raise ValueError("from_date must be <= to_date")
        return self


class ImportRunRead(BaseModel):
    """One statement import as it happened (#1041): when, which file, which account, how many rows —
    and how many of them are hidden today (undone, or merged as duplicates)."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "run_3f9a1c2e4b5d6a7f",
                "created_at": "2026-09-21T09:12:03",
                "filename": "ing-september.csv",
                "account_id": "acc_123",
                "source_format": "csv",
                "imported": 318,
                "hidden": 0,
                "marked_duplicate": 0,
            }
        }
    )

    id: str = Field(description="The run's id — the handle for undoing it.")
    created_at: datetime = Field(description="When the import ran (UTC).")
    filename: str | None = Field(default=None, description="The file's name as uploaded, if any.")
    account_id: str | None = Field(default=None, description="The account the rows went into.")
    source_format: str = Field(description="csv, camt053, mt940, or bank-statement for the reviewed path.")
    imported: int = Field(description="Rows the run wrote.")
    hidden: int = Field(description="Of those, how many are hidden today — undone, or merged as duplicates.")
    marked_duplicate: int = Field(
        default=0,
        description=(
            "Of the hidden, how many sit behind ANOTHER row as its duplicate: marked by the import "
            "as already there from another source, or merged by hand since (#1546). What \"put back "
            "all\" on the import's head in the Hidden tab restores; an undo's rows are not counted."
        ),
    )
    undone_at: datetime | None = Field(default=None, description="When an undo of this run last hid a row (UTC); null while the run stands.")


class ImportUndoResult(BaseModel):
    """What undoing a run came to (#1041): never fewer hidden than promised without saying so."""

    model_config = ConfigDict(
        json_schema_extra={"example": {"run_id": "run_3f9a1c2e4b5d6a7f", "row_count": 318, "hidden": 312, "kept_edited": 6, "already_hidden": 0, "hidden_ids": ["imp_a1b2c3"]}}
    )

    run_id: str = Field(description="The run that was undone.")
    row_count: int = Field(description="Rows the run wrote.")
    hidden: int = Field(description="Rows hidden by this call — each its own survivor, reversible.")
    kept_edited: int = Field(description="Rows left in place because the reader worked on them since: a category set by hand, a note, tags, a split, a receipt, a lock.")
    kept_linked: int = Field(default=0, description="Rows left in place because a duplicate is hidden behind them: a later sync or import marked its own copy of the booking so, or the reader merged one into it. Hiding them would hide that booking too (#1577).")
    already_hidden: int = Field(description="Rows that were hidden before this call (an earlier undo, or a duplicate merge).")
    hidden_ids: list[str] = Field(default_factory=list, description="The ids this call hid, so the client can put them back with `POST /duplicate-suspects/unmerge`.")


class PaginatedTransactions(BaseModel):
    """Paginated transaction response."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "items": [],
                "total": 120,
                "page": 1,
                "page_size": 50,
                "pages": 3,
            }
        }
    )

    items: list[TransactionRead] = Field(..., description="Transactions on the current page.")
    total: int = Field(..., description="Total number of transactions matching the filter.")
    page: int = Field(..., description="1-based page number of this response.")
    page_size: int = Field(..., description="Number of items per page.")
    pages: int = Field(..., description="Total number of available pages.")
    running_balance_currency: str | None = Field(
        default=None,
        description=(
            "Set when the rows carry `running_balance` (#1077, F19): the currency of the one "
            "account it was walked on. Null when the list has no such column — more or fewer than "
            "one account, another order than the date, or an account kept by hand."
        ),
    )


class TransactionTagCount(BaseModel):
    """One tag the listed transactions carry, and on how many of them (#1077, F43)."""

    model_config = ConfigDict(json_schema_extra={"example": {"tag": "work", "count": 12}})

    tag: str = Field(..., description="The tag, exactly as it is stored on the rows.")
    count: int = Field(
        ..., description="How many listed transactions carry it; merged duplicates do not count."
    )


class BalanceCorrectionRead(BaseModel):
    """A restatement of an account's balance, listed as a kind of its own (#1077, F44).

    Not a booking: a stated balance was stated anew and no money moved, so it counts in no total,
    pairs with no transfer and carries no category. Read from the audit log every restatement
    already writes (`account_balance_adjustments`).
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": 7,
                "account_id": "acc_123",
                "day": "2026-09-03",
                "delta": 500.0,
                "old_balance": 5500.0,
                "new_balance": 6000.0,
                "currency": "EUR",
                "reason": "cash counted in",
            }
        }
    )

    id: int = Field(..., description="The audit entry's id.")
    account_id: str = Field(..., description="The account whose balance was restated.")
    day: date = Field(..., description="The local day the restatement was made.")
    delta: MoneyNumber = Field(
        ..., description="The change: the new balance less the old, in the account's currency."
    )
    old_balance: MoneyNumber = Field(..., description="The balance before the restatement.")
    new_balance: MoneyNumber = Field(..., description="The balance the restatement stated.")
    currency: str = Field(..., description="The account's ISO 4217 currency code.")
    reason: str | None = Field(default=None, description="The reason given, as it was written.")


class PaginatedBalanceCorrections(BaseModel):
    """One page of balance corrections, and how many the whole filter holds (#1077, F44)."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"items": [], "total": 3, "page": 1, "page_size": 50, "pages": 1}
        }
    )

    items: list[BalanceCorrectionRead] = Field(..., description="The corrections on this page.")
    total: int = Field(..., description="Number of corrections matching the filter.")
    page: int = Field(..., description="1-based page number of this response.")
    page_size: int = Field(..., description="Number of items per page.")
    pages: int = Field(..., description="Total number of available pages.")


class DuplicateSuspects(BaseModel):
    """Possible-duplicate groups, and how many of them there really are.

    The endpoint used to return a bare list of groups, and the screen counted its length. That
    number could never exceed the cap on the pair scan underneath it, so a reader with more
    duplicates than the cap saw the cap and read it as a measurement — on the one screen whose
    whole job is telling them whether their money is being counted twice.

    ``total_groups`` is counted over every pair the scan found, not over the groups that fit in
    ``groups``. ``truncated`` says the scan itself hit its bound, which makes ``total_groups`` a
    floor rather than a count — and a screen that shows it has to say "more than", not a number.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "groups": [],
                "total_groups": 493,
                "returned_groups": 200,
                "truncated": False,
            }
        }
    )

    groups: list[list[TransactionRead]] = Field(
        ...,
        description=(
            "The groups carried in this response, most recent first. Capped for payload size; "
            "compare `returned_groups` with `total_groups` to see whether any were left out."
        ),
    )
    total_groups: int = Field(
        ...,
        description=(
            "How many groups the scan found in total. A floor rather than a count when "
            "`truncated` is true."
        ),
    )
    returned_groups: int = Field(
        ..., description="How many groups are actually present in `groups`."
    )
    truncated: bool = Field(
        ...,
        description=(
            "True when the underlying pair scan hit its own bound, so even `total_groups` "
            "understates. A reader-facing count must then say 'more than', not a number."
        ),
    )


class TransactionSummary(EurNamesKept):
    """Totals over a WHOLE filtered selection, not over one page of it.

    A screen that says what you are about to work on at a scale the list cannot show — how many
    transactions, how much money, how many counterparties — needs them over the whole selection.
    Counting those from the fetched rows gives a count of what was fetched — the paged list
    query stops after twelve thousand rows, and a truncated tally fails
    silently: it reports a believable number that is too low.

    ``total_abs_base`` is the ABSOLUTE total. "How much is waiting for a category" is a magnitude
    of money moved, not a net position, and netting a credit against a debit would answer a
    different question. It is summed per currency in minor units and each currency's total
    converted once (never raw-added), into the base currency (``base_currency``).

    ``net_base`` is the SIGNED total — the phone list's header (#795): what the selection amounts
    to once credits and debits have cancelled. Own-account transfers are always left out of it,
    whatever ``exclude_internal`` says; the three fields above follow the filter as sent.

    Both were ``total_abs_eur`` and ``net_eur`` until #1850, and are still sent under those names
    for one release (``EurNamesKept``).
    """

    _eur_names = {"total_abs_eur": "total_abs_base", "net_eur": "net_base"}

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "count": 1237,
                "counterparties": 312,
                "base_currency": "USD",
                "total_abs_base": 48204.17,
                "net_base": -1732.4,
            }
        }
    )

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    count: int = Field(..., description="Number of transactions matching the filter.")
    counterparties: int = Field(
        ...,
        description=(
            "Number of distinct counterparties in the selection, identified by name and falling "
            "back to IBAN. Transactions carrying neither are not counted as a counterparty."
        ),
    )
    total_abs_base: MoneyNumber | None = Field(
        ...,
        validation_alias=AliasChoices("total_abs_base", "total_abs_eur"),
        description=(
            "Sum of the absolute amounts of the selection, in the base currency — grouped by currency and "
            "converted per group, never raw-added. Null when the selection holds a currency with "
            "no exchange rate, or a row whose stored amount cannot be read exactly: the count and "
            "the counterparty tally beside it are still exact."
        ),
    )
    net_base: MoneyNumber | None = Field(
        default=None,
        validation_alias=AliasChoices("net_base", "net_eur"),
        description=(
            "Signed sum of the selection's amounts in the base currency — debits negative, credits positive, "
            "grouped by currency and converted per group. Own-account transfers are never "
            "included, whatever exclude_internal says. Null when a currency in the selection has "
            "no exchange rate, or a row's stored amount cannot be read exactly."
        ),
    )
    unconvertible_currencies: list[str] = Field(
        default_factory=list,
        description=(
            "Currencies in the selection with no rate: why a total is null, unless a row's stored "
            "amount could not be read exactly, which names no currency."
        ),
    )
    sides: TransactionSummarySides | None = Field(
        default=None,
        description=(
            "The credit and the debit side of the same filter, each the answer `direction=credit` "
            "or `direction=debit` gives. Sent only when asked (`sides=true`); null otherwise."
        ),
    )


class TransactionSummarySides(BaseModel):
    """The two directions of one filtered selection, in the answer that asked for them (#2696).

    Each side is the summary the same filter gives with ``direction`` set: the same rows, the same
    per-currency conversion, field for field. A side the filter's own ``direction`` already leaves
    out is null rather than a summary of nothing.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "credit": {
                    "count": 41,
                    "counterparties": 9,
                    "base_currency": "USD",
                    "total_abs_base": 5120.0,
                    "net_base": 5120.0,
                },
                "debit": {
                    "count": 312,
                    "counterparties": 140,
                    "base_currency": "USD",
                    "total_abs_base": 4380.55,
                    "net_base": -4105.3,
                },
            }
        }
    )

    credit: TransactionSummary | None = Field(
        default=None,
        description="The summary of the credits alone (`direction=credit`); null when the filter asks debits only.",
    )
    debit: TransactionSummary | None = Field(
        default=None,
        description="The summary of the debits alone (`direction=debit`); null when the filter asks credits only.",
    )


TransactionSummary.model_rebuild()


class TransactionImportError(BaseModel):
    """One rejected CSV row during import."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "row": 7,
                "message": "Invalid amount format",
            }
        }
    )

    row: int = Field(..., description="1-based row number in the CSV file.")
    message: str = Field(..., description="Reason the row was rejected.")


class TransactionImportResult(BaseModel):
    """Summary of a CSV import."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "account_id": "acc_123",
                "total_rows": 100,
                "imported": 95,
                "duplicates": 4,
                "matched_earlier_rows": 0,
                "errors": [],
            }
        }
    )

    account_id: str = Field(..., description="Identifier of the account the rows were imported into.")
    total_rows: int = Field(..., description="Number of data rows in the file (excl. header).")
    imported: int = Field(..., description="Number of newly added transactions.")
    duplicates: int = Field(..., description="Skipped rows that already existed or were duplicates.")
    already_imported: int = Field(
        0,
        description=(
            "Of the skipped rows, those whose source line this account already carries — the "
            "same file, or the same lines in another export, imported before."
        ),
    )
    import_run_id: str | None = Field(
        default=None,
        description="The run this import was stamped with (#1041); the handle for undoing it. Null when nothing was imported.",
    )
    matched_earlier_rows: int = Field(
        0,
        description=(
            "Rows in this import that look like the same movement as a row an EARLIER run "
            "already wrote, each earlier row answering for one: a second identical purchase in a "
            "fuller file is not counted (#2115). A report, not a refusal: the natural key is not unique in practice "
            "(internal transfers exist twice by design, and one statement can list a payment "
            "twice), so this says what came in rather than blocking what may be legitimate."
        ),
    )
    marked_duplicate: int = Field(
        0,
        description=(
            "Of the imported rows, those that are probably a row this account already had from "
            "another source: a sync, another file, another format (#1455). Each is written and "
            "marked as that row's duplicate (duplicate_of_id), so it counts nowhere, and unmerge "
            "puts it back."
        ),
    )
    errors: list[TransactionImportError] = Field(
        default_factory=list, description="Rows that could not be imported, with reasons."
    )


class ImportPreviewResult(BaseModel):
    """Preview result for CSV/CAMT import wizard."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "format": "csv",
                "headers": ["date", "amount", "description"],
                "preview_rows": [["2026-06-15", "-52.40", "Groceries"]],
                "detected_mapping": {"booking_date": 0, "amount": 1, "description": 2},
                "required_missing": [],
                "entry_count": 100,
            }
        }
    )

    format: Literal["csv", "camt053", "mt940", "unknown"] = Field(
        ..., description="Detected file format of the uploaded statement."
    )
    headers: list[str] = Field(..., description="Column headers detected in the file.")
    preview_rows: list[list[str]] = Field(..., description="Sample rows shown in the import preview.")
    detected_mapping: dict[str, int] = Field(
        ..., description="Mapping of target fields to detected column indices."
    )
    required_missing: list[str] = Field(
        ..., description="Required target fields that could not be mapped."
    )
    entry_count: int = Field(..., description="Total number of entries detected in the file.")


class BankImportFieldConfidence(BaseModel):
    """Per-field parsing confidence for an imported bank statement row."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "booking_date": 1.0,
                "amount": 1.0,
                "sign": 0.9,
                "description": 1.0,
            }
        }
    )

    booking_date: Score = Field(default=1.0, description="Confidence in the parsed booking date (0-1).")
    amount: Score = Field(default=1.0, description="Confidence in the parsed amount (0-1).")
    sign: Score = Field(default=1.0, description="Confidence in the parsed amount sign (0-1).")
    description: Score = Field(default=1.0, description="Confidence in the parsed description (0-1).")


class BankImportAccountResolution(BaseModel):
    """How the importer resolved the statement IBAN to an account."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "detected_iban": "NL91ABNA0417164300",
                "matched_account_id": "acc_123",
                "matched_account_name": "Main checking",
                "needs_manual_linking": False,
            }
        }
    )

    detected_iban: str | None = Field(
        default=None, description="IBAN detected on the imported statement."
    )
    detected_account_number: str | None = Field(
        default=None,
        description=(
            "The account's own number where the statement states one that is not an IBAN: an ICS "
            "card statement's customer number (#1552). The statement is linked to the active "
            "account that carries it, as by an IBAN, and a new account is made under it."
        ),
    )
    proposed_settlement_iban: str | None = Field(
        default=None,
        description=(
            "The card issuer's IBAN from the statement header, where the card's monthly payment "
            "goes: proposed as the card's settlement IBAN (#1553). Nothing sets it by itself."
        ),
    )
    matched_account_id: str | None = Field(
        default=None, description="Identifier of the account matched to the detected IBAN."
    )
    matched_account_name: str | None = Field(
        default=None, description="Name of the account matched to the detected IBAN."
    )
    needs_manual_linking: bool = Field(
        default=False,
        description="True when the detected IBAN could not be linked to an existing active account.",
    )


class BankImportDuplicateMatch(BaseModel):
    """An existing transaction that an imported row may duplicate."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "transaction_id": "eb_txn_abc123",
                "booking_date": "2026-06-15",
                "amount": -52.40,
                "description": "Groceries",
                "counterparty_name": "Albert Heijn",
                "similarity": 0.97,
            }
        }
    )

    transaction_id: str = Field(..., description="Identifier of the existing transaction.")
    booking_date: date = Field(..., description="Booking date of the existing transaction.")
    amount: MoneyNumber = Field(..., description="Amount of the existing transaction.")
    description: str | None = Field(
        default=None, description="Description of the existing transaction."
    )
    counterparty_name: str | None = Field(
        default=None, description="Counterparty name of the existing transaction."
    )
    similarity: float = Field(..., description="Similarity score between the imported row and the match (0-1).")


class BankImportPreviewRow(BaseModel):
    """A single parsed row in a bank statement import preview."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "import_token": "imp_tok_xyz",
                "line_number": 12,
                "booking_date": "2026-06-15",
                "merchant_name": "Albert Heijn",
                "description_raw": "AH 1234 AMSTERDAM",
                "amount": -52.40,
                "currency": "EUR",
                "counterparty_iban": "NL91ABNA0417164300",
                "counterparty_name": "Albert Heijn",
                "potential_duplicate": False,
                "duplicate_match": None,
                "in_psd2_window": False,
                "source_page": 1,
                "source_lines": [12],
                "raw_line_excerpt": "15-06 AH 1234 -52,40",
                "parse_strategy": "text-layer",
                "confidence": 1.0,
                "warnings": [],
                "field_confidence": {
                    "booking_date": 1.0,
                    "amount": 1.0,
                    "sign": 1.0,
                    "description": 1.0,
                },
            }
        }
    )

    import_token: str = Field(..., description="Opaque token identifying this preview row for commit.")
    line_number: int = Field(..., description="Line number of the row in the source file.")
    booking_date: date = Field(..., description="Parsed booking date of the row.")
    merchant_name: str = Field(..., description="Detected merchant name for the row.")
    description_raw: str = Field(..., description="Raw, unparsed description text of the row.")
    amount: MoneyNumber = Field(..., description="Parsed amount (negative = expense, positive = income).")
    currency: str = Field(..., description="ISO 4217 currency code of the amount.")
    counterparty_iban: str | None = Field(
        default=None, description="Parsed counterparty IBAN, if present."
    )
    counterparty_name: str | None = Field(
        default=None, description="Parsed counterparty name, if present."
    )
    potential_duplicate: bool = Field(
        default=False, description="True when the row may duplicate an existing transaction."
    )
    duplicate_match: BankImportDuplicateMatch | None = Field(
        default=None, description="The existing transaction this row potentially duplicates."
    )
    in_psd2_window: bool = Field(
        default=False, description="True when the row falls within the PSD2 sync coverage window."
    )
    already_imported: bool = Field(
        default=False,
        description=(
            "True when a row on this account already carries this row's source-line hash: the "
            "same line of the same statement was imported before, whatever the parser made of "
            "it then or now. Such a row is skipped on commit; it cannot be selected."
        ),
    )
    # Evidence / explainability fields
    source_page: int | None = Field(
        default=None, description="Page number in the source document where the row was found."
    )
    source_lines: list[int] = Field(
        default_factory=list, description="Source line numbers that contributed to this row."
    )
    raw_line_excerpt: str = Field(
        default="", description="Excerpt of the raw source text for the row."
    )
    parse_strategy: str = Field(
        default="text-layer", description="Parsing strategy used to extract the row."
    )
    confidence: float = Field(default=1.0, description="Overall parsing confidence for the row (0-1).")
    warnings: list[str] = Field(
        default_factory=list, description="Warnings raised while parsing the row."
    )
    field_confidence: BankImportFieldConfidence = Field(
        default_factory=BankImportFieldConfidence,
        description="Per-field parsing confidence for the row.",
    )


class BankImportTotalsMiss(BaseModel):
    """A figure a statement's header states that the rows read from it do not reach."""

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {"figure": "out", "statement": 512.35, "rows": 512.34, "difference": 0.01}
        },
    )

    figure: Literal["out", "in", "closing"] = Field(
        ...,
        description="The stated figure the rows miss: the total out, the total in, or the new balance.",
    )
    statement: MoneyNumber = Field(..., description="The figure as the statement states it.")
    rows: MoneyNumber = Field(
        ...,
        description=(
            "The same figure from the rows read: their sum out or in, or the opening balance "
            "moved by them."
        ),
    )
    difference: MoneyNumber = Field(..., description="How far apart the two figures are, never negative.")


class BankImportStatementTotals(BaseModel):
    """The totals a statement's header states, checked against the rows read from it."""

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "stated_out": 512.34,
                "stated_in": 1000.0,
                "opening": 1000.0,
                "closing": 1487.66,
                "adds_up": True,
                "misses": [],
            }
        },
    )

    stated_out: MoneyNumber = Field(..., description="The total of money out, as the statement states it.")
    stated_in: MoneyNumber = Field(..., description="The total of money in, as the statement states it.")
    opening: MoneyNumber | None = Field(
        default=None,
        description=(
            "The balance before the statement, signed the ledger's way (what is owed on a card is "
            "negative); null where the header states none."
        ),
    )
    closing: MoneyNumber | None = Field(
        default=None,
        description="The balance after the statement, signed the same way; null where the header states none.",
    )
    adds_up: bool = Field(
        ...,
        description="True when the rows read reach every stated figure, to the minor unit.",
    )
    misses: list[BankImportTotalsMiss] = Field(
        default_factory=list,
        description="Each stated figure the rows read do not reach, and by how much; empty when they add up.",
    )


class BankImportScanReport(BaseModel):
    """What OCR could not give from a statement it read, each said in the import dialog."""

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {"pages_without_text": [2], "pages_past_cap": [25, 26], "totals_checked": False}
        },
    )

    pages_without_text: list[int] = Field(
        default_factory=list,
        description="Pages OCR read and got no text from, numbered from 1: rows on them are missing.",
    )
    pages_past_cap: list[int] = Field(
        default_factory=list,
        description=(
            "Pages past the most OCR reads from one file, numbered from 1: they were not read, and "
            "rows on them are missing."
        ),
    )
    totals_checked: bool = Field(
        ...,
        description=(
            "True when the header's totals were read, so the rows were checked against them "
            "(see totals); false when none could be read and nothing checked the rows."
        ),
    )


class BankImportDateReading(BaseModel):
    """How a CSV's dates such as 09/10/2026 were read, and what decided it (#1831)."""

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "order": "mdy",
                "decided_by": "country",
                "example": "09/10/2026",
                "example_day_first": "2026-10-09",
                "example_month_first": "2026-09-10",
            }
        },
    )

    order: Literal["dmy", "mdy"] = Field(
        ..., description="The order the rows were read in: day first (dmy) or month first (mdy)."
    )
    decided_by: Literal["reader", "file", "country", "none"] = Field(
        ...,
        description=(
            "What decided it: the date_order sent with the request (reader), a date of the file with "
            "a number above 12 in one place (file), the installation's country (country), or nothing "
            "(none) — then the rows stand day first until the reader answers."
        ),
    )
    example: str | None = Field(
        default=None,
        description="The first date of the file that reads both ways, as the file writes it; null when none does.",
    )
    example_day_first: date | None = Field(default=None, description="The example read day first.")
    example_month_first: date | None = Field(default=None, description="The example read month first.")


class BankImportPreviewResult(BaseModel):
    """Full preview of a parsed bank statement import."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "bank_key": "abnamro",
                "bank_name": "ABN AMRO",
                "account_resolution": {
                    "detected_iban": "NL91ABNA0417164300",
                    "matched_account_id": "acc_123",
                    "matched_account_name": "Main checking",
                    "needs_manual_linking": False,
                },
                "total_rows": 100,
                "psd2_coverage_start": "2026-03-01",
                "rows": [],
            }
        }
    )

    bank_key: str = Field(..., description="Internal key of the detected bank.")
    bank_name: str = Field(..., description="Human-readable name of the detected bank.")
    account_resolution: BankImportAccountResolution = Field(
        ..., description="How the statement IBAN was resolved to an account."
    )
    total_rows: int = Field(..., description="Total number of rows parsed from the statement.")
    psd2_coverage_start: date | None = Field(
        default=None, description="Start date covered by existing PSD2 sync data, if any."
    )
    rows: list[BankImportPreviewRow] = Field(..., description="Parsed preview rows from the statement.")
    skipped_entries: list[str] = Field(
        default_factory=list,
        description=(
            "Entries the parser refused rather than guessed at, one sentence each — an MT940 amount "
            "that is not the SWIFT comma form, a CAMT entry without an amount or a date (#100, #102). "
            "Never the entry's own text."
        ),
    )
    totals: BankImportStatementTotals | None = Field(
        default=None,
        description=(
            "The totals the statement's header states, checked against the rows read (#1544): an "
            "ICS card statement and an ABN AMRO PDF state them. Null for a file that states none."
        ),
    )
    scan: BankImportScanReport | None = Field(
        default=None,
        description=(
            "What OCR could not give from a statement it read (#1644): the pages without text, the "
            "pages past the cap and whether the header's totals could be checked. Null for a file "
            "read without OCR."
        ),
    )
    date_reading: BankImportDateReading | None = Field(
        default=None,
        description=(
            "How the file's dates such as 09/10/2026 were read (#1831): day or month first, and "
            "whether the file, the installation's country or the reader's answer decided it. Null "
            "for a file without such a date."
        ),
    )


class BankImportCommitResult(BaseModel):
    """Outcome summary after committing a bank statement import."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "account_id": "acc_123",
                "total_detected": 100,
                "selected_for_import": 90,
                "imported": 88,
                "duplicates_skipped": 2,
                "skipped_unselected": 10,
                "matched_earlier_rows": 0,
            }
        }
    )

    account_id: str = Field(..., description="Identifier of the account the rows were imported into.")
    total_detected: int = Field(..., description="Total number of rows detected in the statement.")
    selected_for_import: int = Field(..., description="Number of rows the user selected to import.")
    imported: int = Field(..., description="Number of rows actually imported.")
    duplicates_skipped: int = Field(..., description="Selected rows skipped as duplicates.")
    skipped_unselected: int = Field(..., description="Detected rows the user did not select.")
    already_imported: int = Field(
        0,
        description=(
            "Selected rows whose source line this account already carries — the same statement "
            "imported before. Skipped without inserting; counted separately from the "
            "name-similarity suspects in duplicates_skipped."
        ),
    )
    marked_duplicate: int = Field(
        0,
        description=(
            "Of the imported rows, those that are probably a row this account already had from "
            "another source: a sync, another file, another format (#1455). Each is written and "
            "marked as that row's duplicate (duplicate_of_id), so it counts nowhere, and unmerge "
            "puts it back."
        ),
    )
    import_run_id: str | None = Field(
        default=None,
        description="The run this import was stamped with (#1041); the handle for undoing it. Null when nothing was imported.",
    )
    matched_earlier_rows: int = Field(
        0,
        description=(
            "Rows in this import that look like the same movement as a row an EARLIER run "
            "already wrote, each earlier row answering for one: a second identical purchase in a "
            "fuller file is not counted (#2115). A report, not a refusal: the natural key is not unique in practice "
            "(internal transfers exist twice by design, and one statement can list a payment "
            "twice), so this says what came in rather than blocking what may be legitimate."
        ),
    )
    after_closing_day: int = Field(
        0,
        description=(
            "Selected rows dated after the target account's closing day, left out: a closed "
            "account takes no booking after its last open day (#2172). Reopen it to import them."
        ),
    )
    after_closing_day_lines: list[int] = Field(
        default_factory=list,
        description="The statement lines of those rows, numbered as the preflight's `line_number`.",
    )
