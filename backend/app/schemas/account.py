from __future__ import annotations

from collections.abc import Mapping
from datetime import date as date_type
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core import region
from app.core.constants import CURRENCY_CODE_PATTERN
from app.core.money import Money, decimal_from_json, from_minor, minor_exponent, round_money
from app.core.timezone import today_local
from app.schemas.base_currency import BASE_CURRENCY_DESCRIPTION
from app.schemas.currency import CurrencyCode, on_grid
from app.schemas.money import AmountNumber, MoneyNumber, MoneyTwins

# A LOAN IS MONEY OWED, and net worth reads it that way only because it is stored negative (#1332).
# Net worth sums balances as they stand, so a loan typed the natural way — 15000 — added its size
# instead of taking it off. The owner's decision of 23 September 2026: refuse a positive balance on
# a hand-kept `debt` account with a sentence, rather than flip the sign behind the reader's back.
DEBT_MUST_BE_NEGATIVE = (
    "A loan's balance is money owed: enter it as a negative amount (a loan of 15000 is -15000)."
)
CLOSED_AFTER_TODAY = "An account's closing day is today or a day before it, never a day to come."
# THE SENTENCE FOR THE WAYS AFTER CREATE AND PATCH (#1574): a credit typed onto a loan, a typed row
# retyped or moved onto or off it, and a row hidden, merged, deleted or put back, that would take it
# above zero is refused with this, beside a code the app reads to say it in the reader's language.
LOAN_WOULD_BE_IN_CREDIT = (
    "This would leave a loan in credit: a loan's balance is money owed, so it stays at zero or below."
)
LOAN_IN_CREDIT_CODE = "loan.in_credit"


def loan_in_credit(*, is_manual: bool, kind: str | None, balance: Money) -> bool:
    """True when `balance` would leave a hand-kept loan (`debt`) in credit (#1574).

    THE ONE CHECK: the create validator below, the PATCH route, a row the reader types, retypes or
    moves onto or off the loan, the one-sided transfer pass, the sync when it hands a pending row's
    move to the booking that replaces it (`transfer_matcher.hand_over_move`), and every step that
    gives back or makes again a row's move (`transfer_matcher.would_lift_a_loan_into_credit`, the
    owner's decision of 27 September 2026 that a loan never goes above zero; the sync's own steps
    since #1952 too) all ask it. A step that lowers a loan is never refused, not even on a loan
    already in credit. A synced account's figure is the bank's, and its sign is read elsewhere
    (`card_balance.is_unverified`). Exact (#1849): above zero or not, no tolerance.
    """
    return bool(is_manual) and kind == "debt" and balance.amount > 0


#: ISO 4217's "no currency", whose hundredth is the grid a twin of a code that names none is at.
_NO_GRID = "XXX"


def _grid_of(currency: str) -> str | None:
    code = currency.upper() if currency.isascii() else currency
    try:
        minor_exponent(code)
    except ValueError:
        return None
    return code


def twin_code(currency: str) -> str:
    """The code a stored currency's twins were written at (`money_minor_triggers.scale_sql`): in
    capitals, and a hundredth (XXX) where it names no grid, an imported "€" or "202" (#1886)."""
    return _grid_of(currency) or _NO_GRID


def same_currency(stored: str, other: str) -> bool:
    """Whether two stored codes are one currency: a code that names no grid is only itself, though
    its twins share XXX's hundredth with every other such code."""
    return (_grid_of(stored) or stored) == (_grid_of(other) or other)


class _RowWith:
    """A row read with a few attributes laid over its own, for `from_attributes`."""

    __slots__ = ("_extra", "_row")

    def __init__(self, row: object, extra: Mapping[str, object]) -> None:
        self._row = row
        self._extra = extra

    def __getattr__(self, name: str) -> Any:
        if name in self._extra:
            return self._extra[name]
        return getattr(self._row, name)


def with_currency(row: object, currency: str) -> object:
    """`row` with the currency its twins are in beside it: an adjustment's is its account's."""
    return _RowWith(row, {"currency": currency})


def _field(data: Any, name: str) -> Any:
    return data.get(name) if isinstance(data, Mapping) else getattr(data, name, None)


def read_odd_codes(data: Any, twins: Mapping[str, tuple[str, str | None]]) -> Any:
    """`data` with each twin of a row whose code names no grid read at XXX's hundredth, as its
    trigger wrote it, so such a row still lists rather than failing its whole answer (#1886)."""
    figures: dict[str, Money | None] = {}
    for name, (minor_name, currency_name) in twins.items():
        stored = _field(data, currency_name) if currency_name else None
        if not isinstance(stored, str) or _grid_of(stored) is not None:
            continue
        minor, value = _field(data, minor_name), _field(data, name)
        try:
            figures[name] = (
                from_minor(minor, _NO_GRID)
                if isinstance(minor, int)
                else round_money(decimal_from_json(value), _NO_GRID)
            )
        except (TypeError, ValueError):
            figures[name] = None
    if not figures:
        return data
    return {**data, **figures} if isinstance(data, Mapping) else _RowWith(data, figures)


class AccountBase(BaseModel):
    """Shared base fields for bank account schemas."""

    iban: str = Field(..., description="IBAN of the account.", examples=["NL91ABNA0417164300"])
    name: str = Field(
        ...,
        max_length=255,
        description="Human-readable account name.",
        examples=["Checking account"],
    )
    currency: str = Field(
        ...,
        max_length=3,
        pattern=CURRENCY_CODE_PATTERN,
        description="ISO 4217 currency code of the account.",
        examples=["EUR"],
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "iban": "NL91ABNA0417164300",
                "name": "Checking account",
                "balance": 1250.75,
                "currency": "EUR",
            }
        }
    )


class ManualAccountCreate(BaseModel):
    """Used when creating a manual savings/investment account."""

    iban: str = Field(
        ...,
        max_length=34,
        description="IBAN of the manual account.",
        examples=["NL91ABNA0417164300"],
    )
    name: str | None = Field(
        default=None,
        max_length=255,
        description="Optional human-readable account name.",
        examples=["Joint savings account"],
    )
    balance: AmountNumber | None = Field(
        default=None,
        description=(
            "Initial account balance, as the reader states it. Omit it and no figure is invented: "
            "a new account is created with `balance_source` `absent` (its totals show a dash until "
            "the reader states a balance), and on `?force=true` the existing account keeps its "
            "balance, its source and its date (#629)."
        ),
        examples=[5000.0],
    )
    balance_as_of: date_type | None = Field(
        default=None,
        description=(
            "The day `balance` is true for. Omit it and today is recorded — which is what the "
            "form fills in. Supply an earlier day when the figure comes from a statement that "
            "reached you late: transactions booked before it were already inside the number you "
            "typed, and only transactions on or after it count from here (#634)."
        ),
        examples=["2026-08-20"],
    )
    # An ISO 4217 code that exists (#1886): "eur" is taken as "EUR", "XYZ" is a 422 naming it.
    currency: CurrencyCode = Field(
        # Omitted: the installation's country's currency (#1799), not EUR for everyone.
        default_factory=lambda: region.default_currency(),
        description="ISO 4217 currency code (three letters); omitted, the installation's country's currency.",
    )
    is_own_account: bool = Field(
        default=True,
        description="Whether the account belongs to the user (affects transfer matching).",
    )
    account_kind: Literal["savings", "checking", "card", "broker", "debt"] = Field(
        default="savings",
        description=(
            "Kind of manual account. `card` covers a credit card that has no PSD2 link; `debt` a loan "
            "or mortgage account whose balance is money owed (#1021)."
        ),
    )

    @model_validator(mode="after")
    def _balance_on_grid(self) -> ManualAccountCreate:
        """A balance with more decimals than the account's currency has is refused (#1870)."""
        on_grid(self.balance, self.currency)
        return self

    @model_validator(mode="after")
    def _debt_is_owed(self) -> ManualAccountCreate:
        """A `debt` account's balance is negative or zero; a positive one is refused (#1332)."""
        if self.balance is not None and loan_in_credit(
            is_manual=True, kind=self.account_kind, balance=Money(self.balance, self.currency)
        ):
            raise ValueError(DEBT_MUST_BE_NEGATIVE)
        return self

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "iban": "NL91ABNA0417164300",
                "name": "Joint savings account",
                "balance": 5000.0,
                "currency": "EUR",
                "is_own_account": True,
                "account_kind": "savings",
            }
        }
    )


class AccountUpdate(BaseModel):
    """Partial update — all fields optional."""

    name: str | None = Field(default=None, max_length=255, description="New account name.")
    balance: AmountNumber | None = Field(default=None, description="New account balance.")
    balance_as_of: date_type | None = Field(
        default=None,
        description=(
            "The day the new `balance` is true for. Only read when `balance` is also supplied; "
            "omitting it records today. Stating an earlier day is what a reader working from a "
            "statement a few days old needs (#634)."
        ),
        examples=["2026-08-20"],
    )
    balance_change_reason: str | None = Field(
        default=None,
        max_length=500,
        description="Optional reason for balance adjustment; included in audit log.",
    )
    is_active: bool | None = Field(default=None, description="Whether the account is active.")
    hidden_by_user: bool | None = Field(
        default=None,
        description=(
            "Hide (true) or restore (false) this account. Hiding survives every bank sync — "
            "`is_active` is the bank's word, this one is the reader's (#579)."
        ),
    )
    counts_in: bool | None = Field(
        default=None,
        description=(
            "Leave the account out of every figure (false) or count it again (true) (#1078, F41). "
            "It stays in `GET /accounts` and its bookings in the transaction list."
        ),
    )
    closed_on: date_type | None = Field(
        default=None,
        description=(
            "Close the account: the last day it was open, never after today (#1078, F21). It counts "
            "in every figure up to and including that day and in none after it, and the sync no "
            "longer reads it. Send null to reopen it; omit the field to leave it as it is."
        ),
        examples=["2026-09-30"],
    )
    is_own_account: bool | None = Field(
        default=None,
        description="Whether the account belongs to the user.",
    )
    manual_account_kind: Literal["savings", "checking", "card", "broker", "debt", "payment_service"] | None = Field(
        default=None,
        description=(
            "Account type (savings, checking, card, broker, debt or payment_service); settable on "
            "any account, synced or manual. `payment_service` (#1395) is for a linked account such "
            "as PayPal: the bank's payment to it is then read as a transfer and the service's own "
            "row as the spend. On a hand-kept account it is stored and has no effect."
        ),
    )
    settlement_iban: str | None = Field(
        default=None,
        max_length=34,
        description=(
            "For a card: the issuer's collection IBAN, i.e. the account its monthly settlement "
            "is paid to. Enable Banking never sends it, so it is entered by hand; recording it "
            "is what lets the settlement be recognised as an internal transfer instead of the "
            "same spend counting twice. Send an empty string to clear it."
        ),
    )
    settlement_payee: str | None = Field(
        default=None,
        max_length=140,
        description=(
            "For a card: the payee its monthly payment names on the paying account, for a payment "
            "no settlement IBAN names. Safe to spend then keeps that recurring payment out of the "
            "bills, because the card's balance already holds it (#2507). It needs at least four "
            "letters or digits, as a recurring group's name key does. Send an empty string to clear it."
        ),
    )
    savings_goal: AmountNumber | None = Field(default=None, ge=0, description="Savings goal target amount.")
    savings_target_date: date_type | None = Field(default=None, description="Target date for reaching the savings goal.")
    low_balance_threshold: AmountNumber | None = Field(
        default=None,
        ge=0,
        le=1_000_000,
        description="Balance threshold for low-balance alerts on this account.",
    )

    @model_validator(mode="after")
    def _closed_by_today(self) -> AccountUpdate:
        """A closing day after today is refused: an account is closed when the reader says so."""
        if self.closed_on is not None and self.closed_on > today_local():
            raise ValueError(CLOSED_AFTER_TODAY)
        return self

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "name": "Checking account",
                "balance": 1300.0,
                "balance_change_reason": "Manual correction after reconciliation",
                "is_active": True,
                "hidden_by_user": False,
                "is_own_account": True,
                "manual_account_kind": "checking",
                "savings_goal": 10000.0,
                "savings_target_date": "2026-12-31",
                "low_balance_threshold": 100.0,
            }
        }
    )


class AccountReconcile(BaseModel):
    """Result of a balance reconciliation (gap 10)."""

    account_id: str = Field(..., description="Identifier of the reconciled account.")
    stored_balance: MoneyNumber = Field(..., description="Balance currently stored for the account.")
    derived_balance: MoneyNumber = Field(..., description="Balance derived from the sum of transactions.")
    difference: MoneyNumber = Field(..., description="Difference between stored and derived balance.")
    transaction_count: int = Field(..., description="Number of transactions used to derive the balance.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "account_id": "eb_acc_123abc",
                "stored_balance": 1250.75,
                "derived_balance": 1240.75,
                "difference": 10.0,
                "transaction_count": 412,
            }
        }
    )


class AccountRead(MoneyTwins, AccountBase):
    """Full account representation returned by the API: the balance in the account's currency, the
    savings goal and the low-balance threshold in the installation's base currency."""

    money_twins = {
        "balance": ("balance_minor", "currency"),
        "savings_goal": ("savings_goal_minor", None),
        "low_balance_threshold": ("low_balance_threshold_minor", None),
    }

    # SQLite does not enforce VARCHAR(n) and stores whatever the provider sent: a name past the
    # column width, a currency that is not three capitals (the bank's account currency is written
    # verbatim). Re-declaring the write-side bounds here would make reading that row raise, and
    # one such row 500s the whole `list[AccountRead]`. A read model reports what is stored; the
    # bounds stay on the write schemas and on ingest.
    name: str = Field(..., description="Human-readable account name.")
    currency: str = Field(..., description="ISO 4217 currency code of the account.")
    balance: MoneyNumber = Field(..., description="Current account balance in the account currency.", examples=[1250.75])

    @model_validator(mode="before")
    @classmethod
    def _twins_of_odd_codes(cls, data: Any) -> Any:
        return read_odd_codes(data, cls.money_twins)

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": "eb_acc_123abc",
                "iban": "NL91ABNA0417164300",
                "name": "Checking account",
                "balance": 1250.75,
                "currency": "EUR",
                "is_active": True,
                "hidden_by_user": False,
                "is_manual": False,
                "is_own_account": True,
                "manual_account_kind": None,
                "savings_goal": None,
                "savings_target_date": None,
                "low_balance_threshold": 100.0,
                "last_synced": "2026-06-19T08:00:00Z",
                "created_at": "2026-01-01T00:00:00Z",
                "updated_at": "2026-06-19T08:00:00Z",
            }
        },
    )

    id: str = Field(..., description="Unique account identifier.")
    is_active: bool = Field(..., description="Whether the account is active.")
    hidden_by_user: bool = Field(
        default=False,
        description=(
            "The reader hid this account. Listed only with `include_hidden=true`; a sync never "
            "clears it, only the reader does."
        ),
    )
    counts_in: bool = Field(
        default=True,
        description=(
            "False when the reader left the account out of every figure (#1078, F41); it is still "
            "listed, and its balance and bookings count nowhere."
        ),
    )
    closed_on: date_type | None = Field(
        default=None,
        description=(
            "The last day the account was open, when the reader closed it (#1078, F21): it counts "
            "up to and including that day and in no figure after it. Null while it is open."
        ),
    )
    # WHERE THE READER PUT IT (#1078, F40). A plain int on the read side, for the reason given at
    # the top of this class: a reader states what it found.
    sort_order: int | None = Field(
        default=None,
        description=(
            "Where the reader placed this account, from `POST /accounts/reorder`; null when nobody "
            "has, and then its name decides. `GET /accounts` sorts (sort_order, name) with nulls "
            "last."
        ),
    )
    is_manual: bool = Field(..., description="Whether the account was created manually (not via bank sync).")
    is_own_account: bool = Field(..., description="Whether the account belongs to the user.")
    # WIDENED WITH THE WRITER (#126): a bound on a read model is a promise about what the database
    # holds, and one value outside it 500s the whole list.
    manual_account_kind: Literal["savings", "checking", "card", "broker", "debt", "payment_service"] | None = Field(
        default=None,
        description=(
            "Account type: savings, checking, card, broker, debt (a loan account: its balance is "
            "money owed), or payment_service (an account such as PayPal that pays every purchase "
            "from the bank, #1395)."
        ),
    )
    account_kind_source: Literal["bank", "name", "user"] | None = Field(
        default=None,
        description=(
            "How `manual_account_kind` was decided: `bank` (the provider sent an ISO 20022 "
            "cash_account_type), `name` (guessed from the account name), or `user` (chosen by "
            "hand). Null means unknown — an account typed before this was recorded, which cannot "
            "be reconstructed; show no provenance rather than a guessed one. Read-only: it "
            "records what happened, not what anyone chose."
        ),
    )
    balance_source: Literal["provider", "transactions", "user", "absent", "transfers"] | None = (
        Field(
            default=None,
            description=(
                "Whether `balance` was measured at all: `provider` (the bank stated it), "
                "`transactions` (derived from this account's own running balance), `user` (typed "
                "by hand), `transfers` (the internal-transfer pass moved it — a real movement, "
                "stated by the app rather than by a person), or `absent` (nobody stated it — the "
                "stored `balance` is a NOT NULL placeholder, not a figure, and every total built "
                "on it is withheld). Null means the row predates this field and is still counted. "
                "Read-only: it records what happened, not what anyone chose."
            ),
        )
    )
    balance_as_of: date_type | None = Field(
        default=None,
        description=(
            "The day `balance` is true for, and the day the internal-transfer pass counts from: a "
            "transfer booked before it was already inside the stated figure. Null means the row "
            "predates this field, and the account's creation day is used instead (#626)."
        ),
    )
    settlement_iban: str | None = Field(
        default=None,
        description=(
            "For a card: the issuer's collection IBAN. Null means the settlement is not "
            "recognised yet, so the card's spending and its monthly payment both count as "
            "expenses — the `card_settlement_unknown` alert says so out loud."
        ),
    )
    settlement_payee: str | None = Field(
        default=None,
        description=(
            "For a card: the payee its monthly payment names, as the reader typed it. Null means "
            "Safe to spend knows the payment only by the settlement IBAN or its category (#2507)."
        ),
    )
    savings_goal: MoneyNumber | None = Field(default=None, description="Savings goal target amount.")
    savings_target_date: date_type | None = Field(default=None, description="Target date for reaching the savings goal.")
    low_balance_threshold: MoneyNumber | None = Field(
        default=None,
        description="Balance threshold for low-balance alerts on this account.",
    )
    last_synced: datetime | None = Field(default=None, description="Timestamp of the last successful sync.")
    created_at: datetime = Field(..., description="Timestamp when the account record was created.")
    updated_at: datetime = Field(..., description="Timestamp when the account record was last updated.")


class AccountReorder(BaseModel):
    """The accounts panel's order, sent whole (#1078, F40).

    NOT ONE MOVE. The route writes each id's position in the list, so the order that lands is the
    order the reader was looking at: one id sent alone would be numbered 0, above all the rest.
    """

    model_config = ConfigDict(
        json_schema_extra={"example": {"account_ids": ["eb_acc_123abc", "manual_cash_1"]}}
    )

    account_ids: list[str] = Field(
        min_length=1,
        description=(
            "Every account in the panel, in the order it should stand. Position in this list "
            "becomes `sort_order`, counting from 0. An id left out keeps what it had."
        ),
    )


class AccountBalanceAdjustmentRead(MoneyTwins):
    """Audit-log entry for a manual balance adjustment, its figures in the account's currency."""

    money_twins = {
        "old_balance": ("old_balance_minor", "currency"),
        "new_balance": ("new_balance_minor", "currency"),
        "delta": ("delta_minor", "currency"),
    }

    @model_validator(mode="before")
    @classmethod
    def _twins_of_odd_codes(cls, data: Any) -> Any:
        return read_odd_codes(data, cls.money_twins)

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": 1,
                "account_id": "eb_acc_123abc",
                "old_balance": 1240.75,
                "new_balance": 1250.75,
                "delta": 10.0,
                "reason": "Manual correction after reconciliation",
                "created_at": "2026-06-19T08:00:00Z",
            }
        },
    )

    id: int = Field(..., description="Unique adjustment identifier.")
    account_id: str = Field(..., description="Identifier of the adjusted account.")
    old_balance: MoneyNumber = Field(..., description="Balance before the adjustment.")
    new_balance: MoneyNumber = Field(..., description="Balance after the adjustment.")
    delta: MoneyNumber = Field(..., description="Difference applied by the adjustment.")
    reason: str | None = Field(default=None, description="Optional reason for the adjustment.")
    created_at: datetime = Field(..., description="Timestamp when the adjustment was recorded.")


class AccountBalanceTrendPoint(BaseModel):
    """A single point in an account's daily balance history."""

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "date": "2026-06-19",
                "balance": 1250.75,
            }
        },
    )

    date: date_type = Field(..., description="Date of the balance snapshot.")
    balance: MoneyNumber = Field(..., description="Account balance on that date.")


class AccountMovementRead(BaseModel):
    """One transfer the one-sided pass applied to a hand-kept account (#1196).

    A pot follows every transfer to or from a linked account; the card says "moved by a transfer"
    and the reader could not see WHICH — only a database query showed the fourteen that arrived
    after two weeks without bank data. This is that list: what moved the figure since the stand
    the reader last stated, in the terms they lay beside the bank — the day, the amount as the pot
    saw it, and which account it came from.
    """

    transaction_id: str = Field(..., description="The transaction on the linked account.")
    date: date_type = Field(..., description="Booking date of the transfer.")
    amount: MoneyNumber = Field(
        ...,
        description="What the pot gained (positive) or lost (negative): the negation of the "
        "amount as booked on the source account, which is what the pass applied. A transfer in "
        "another currency is converted into the pot's currency at the rates held now, as the pass "
        "converts it (#1574); with no rate it stays in its own currency.",
    )
    currency: str = Field(..., description="Currency of `amount`.")
    source_account_id: str | None = Field(default=None, description="The linked account the transfer was booked on.")
    source_account_name: str | None = Field(default=None, description="That account's name, for recognition.")
    description: str | None = Field(default=None, description="The bank's description, or the counterparty name.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "transaction_id": "tx-1",
                "date": "2026-09-14",
                "amount": 250.0,
                "currency": "EUR",
                "source_account_id": "acc-checking",
                "source_account_name": "Current account",
                "description": "To savings",
            }
        }
    )


class SettlementCandidate(BaseModel):
    """One payment the reader could point at as "this is what settles my card" (#413).

    A candidate is a counterparty they have actually paid, described the way they would recognise
    it — a date, a name and an amount — rather than as the IBAN it records. The IBAN travels along
    because it is what gets stored, but it is not what the reader reads: they recognise a payment,
    they do not recognise an IBAN, which is why choosing from this list is self-checking and typing
    one is not.
    """

    counterparty_iban: str = Field(..., description="The IBAN this candidate would record.")
    counterparty_name: str | None = Field(
        default=None, description="Counterparty as the bank named it, for recognition."
    )
    last_date: date_type = Field(..., description="Booking date of the most recent payment.")
    last_amount: MoneyNumber = Field(
        ..., description="Amount of the most recent payment, negative (money out)."
    )
    occurrences: int = Field(
        ..., description="How many payments to this counterparty are in the window."
    )
    currency: str = Field(..., description="Currency of `last_amount`.")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "counterparty_iban": "NL99ICSB0000000099",
                "counterparty_name": "INTERNATIONAL CARD SERVICES",
                "last_date": "2026-08-02",
                "last_amount": -312.40,
                "occurrences": 7,
                "currency": "EUR",
            }
        }
    )


class AccountGroupTotal(BaseModel):
    """One group of the accounts panel and the total of its balances in the base (#1850)."""

    model_config = ConfigDict(
        json_schema_extra={"example": {"group": "linked", "count": 2, "total_base": 1250.75}}
    )

    group: Literal["linked", "manual"] = Field(
        ..., description="`linked`: the accounts a bank keeps; `manual`: the accounts kept by hand."
    )
    count: int = Field(..., description="How many accounts the group holds.")
    total_base: MoneyNumber | None = Field(
        ...,
        description=(
            "The group's balances in the base currency: its share of `total_base`, spread over the "
            "groups so they add up to it (V8), or, where the total is withheld, each currency's "
            "total converted once. Null when one is withheld (a balance nobody stated, a card whose "
            "sign is unknown) or a currency has no rate."
        ),
    )


class AccountsSummary(BaseModel):
    """The accounts panel's totals, worked out on the server (#1850): the browser summed them."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "count": 3,
                "total_base": 6250.75,
                "groups": [
                    {"group": "linked", "count": 2, "total_base": 1250.75},
                    {"group": "manual", "count": 1, "total_base": 5000.0},
                ],
                "converted": False,
                "unconvertible_currencies": [],
            }
        }
    )

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    count: int = Field(..., description="How many accounts `GET /accounts` lists.")
    total_base: MoneyNumber | None = Field(
        ...,
        description=(
            "The active listed accounts' balances in the base currency, each currency's total "
            "converted once; null when one is withheld or a currency has no rate."
        ),
    )
    groups: list[AccountGroupTotal] = Field(..., description="The panel's groups, linked first.")
    converted: bool = Field(
        ..., description="True when an account is in another currency than the base."
    )
    unconvertible_currencies: list[str] = Field(
        default_factory=list, description="Currencies listed with no rate: why a total is null."
    )


class AccountFlows(BaseModel):
    """What moved an account in a period, three ways (#556), worked out on the server (#1850).

    Income and expenses are the rows that are not an internal transfer, positive and negative; the
    transfers term is the signed sum of the internal ones; the net is the three added. Each is the
    rows' totals per currency, each converted once into the base.
    """

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "base_currency": "USD",
                "count": 14,
                "income": 2500.0,
                "expenses": -1312.4,
                "transfers": -562.0,
                "net": 625.6,
                "unconvertible_currencies": [],
            }
        }
    )

    base_currency: str = Field(..., description=BASE_CURRENCY_DESCRIPTION)
    count: int = Field(..., description="How many rows the period holds on the account.")
    income: MoneyNumber | None = Field(..., description="Money in that is not a transfer; null without a rate.")
    expenses: MoneyNumber | None = Field(..., description="Money out that is not a transfer, negative; null without a rate.")
    transfers: MoneyNumber | None = Field(
        ..., description="The internal transfers' signed sum; null without a rate."
    )
    net: MoneyNumber | None = Field(..., description="The three added; null when one is.")
    unconvertible_currencies: list[str] = Field(
        default_factory=list, description="Currencies in the period with no rate: why a figure is null."
    )
