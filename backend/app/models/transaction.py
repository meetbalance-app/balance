from __future__ import annotations

from datetime import date
from typing import TYPE_CHECKING, cast

from sqlalchemy import (
    DDL,
    JSON,
    Boolean,
    Column,
    ColumnElement,
    Date,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    event,
    false,
    func,
    literal_column,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin
from app.models.money_minor_triggers import minor_twin

if TYPE_CHECKING:
    from app.models.account import Account
    from app.models.category import Category
    from app.models.transaction_attachment import TransactionAttachment


class Transaction(Base, TimestampMixin):
    """
    A single financial transaction fetched from the Enable Banking API.

    Key design decisions:
    - `amount` is positive for credits (income) and negative for debits (expense).
      This matches the PSD2 / CAMT.053 convention.
    - `is_internal_transfer` is the TrueFlow flag. When True, this transaction
      is excluded from cashflow analytics.
    - `matched_transfer_id` is a self-referential FK pointing to the counterpart
      transaction in an internal transfer pair (both transactions reference each other).
    - `is_manual_override` protects user-made edits from being overwritten
      by the automated categorization engine.
    """

    __tablename__ = "transactions"

    id: Mapped[str] = mapped_column(
        String,
        primary_key=True,
        doc="Opaque transaction ID from Enable Banking API.",
    )
    account_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("accounts.id", ondelete="CASCADE"),
        nullable=True,
        doc="The account this transaction belongs to.",
    )

    booking_date: Mapped[date] = mapped_column(
        Date,
        nullable=False,
        doc="The date the transaction was booked (cleared) by the bank.",
    )
    value_date: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
        doc="Value date (interest calculation date). May differ from booking_date.",
    )
    transaction_date: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
        doc="Actual payment date from the bank (may be a weekend; booking_date is always a weekday). "
            "Use for spending-pulse / heatmap; fall back to booking_date when null.",
    )
    booking_sequence: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        doc="Optional provider-supplied ordinal within a booking_date. "
            "Used as deterministic tiebreaker when sorting by date so that "
            "intra-day ordering is stable across re-syncs (item 2.8).",
    )

    amount: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        doc="Transaction amount. Positive = credit (income), negative = debit (expense).",
    )
    amount_minor: Mapped[int | None] = minor_twin(
        "`amount` in whole minor units of `currency` (#1847); written by triggers (the "
        "migration's, or `money_minor_triggers`' after a `create_all`) and read back after "
        "every flush (#1849); read by the money paths #1849 has converted."
    )
    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
        default="EUR",
        doc="ISO 4217 currency code.",
    )

    counterparty_name: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        doc="Name of the other party, e.g. 'Albert Heijn B.V.'",
    )
    counterparty_iban: Mapped[str | None] = mapped_column(
        String(34),
        nullable=True,
        doc="IBAN of the other party. Central to the Kruispost-matching algorithm.",
    )
    counterparty_label: Mapped[str | None] = mapped_column(
        String(120),
        nullable=True,
        doc="The reader's own name for the other party (#1234), shown beside the bank's text. "
        "Display only: rules, the memory and the model keep matching on `counterparty_name`.",
    )
    description: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
        doc="Free-text transaction description / remittance information.",
    )
    original_description: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
        doc="Raw, unmodified description as received from the provider. "
            "Written once on first sync; never overwritten on subsequent syncs.",
    )
    raw_payload: Mapped[dict | None] = mapped_column(
        JSON,
        nullable=True,
        doc="Full raw transaction payload returned by provider for drill-down/debug.",
    )
    source_line_hash: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        doc=(
            "sha256 over account, booking date, amount and the raw source line of an imported "
            "row (#794). Unique per account where present, so a statement imported twice cannot "
            "insert its lines a second time whatever the parser made of them. NULL for synced "
            "rows and for rows imported before the column existed."
        ),
    )

    category_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("categories.id", ondelete="SET NULL"),
        nullable=True,
        doc="Assigned budget category. Null means uncategorized.",
    )
    default_category_id: Mapped[str | None] = mapped_column(
        String,
        nullable=True,
        doc="The engine's auto-assigned category id, frozen once the user overrides — the "
            "category to 'reset to default'. Plain string (no FK) to avoid an ambiguous "
            "second join to categories; the referenced category is guaranteed to exist.",
    )
    categorization_confidence: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
        doc="Confidence of the auto-categorisation (mainly meaningful for the ML stage).",
    )
    is_manual_override: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        doc="True if the user manually assigned a category or kruispost status. "
            "Prevents the automated engine from overwriting this transaction.",
    )
    is_locked_by_user: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        doc="Explicit user lock for categorization decisions. "
            "Locked transactions are never touched by automated recategorization/retrain flows.",
    )

    is_internal_transfer: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        doc="TrueFlow flag. True = this transaction is a transfer between own accounts "
            "and should be excluded from cashflow analytics.",
    )
    memory_declined: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
        doc="#1354: the reader filed this row with \"don't remember\". The category memory's "
            "bootstrap passes do not learn from it; filing it again with remember clears it.",
    )
    excluded_from_reports: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
        doc="F13 (#604): the reader left this one booking out of income, spending and cashflow. "
            "Its account and balance are untouched; only the totals that honour the category "
            "exclusion leave it out.",
    )
    matched_transfer_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("transactions.id", ondelete="SET NULL"),
        nullable=True,
        doc="ID of the counterpart transaction in this internal transfer pair.",
    )
    import_run_id: Mapped[str | None] = mapped_column(
        String(40),
        ForeignKey("import_runs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        doc="The statement import this row came from (#1041); null for synced and hand-typed rows "
        "and for rows imported before the stamp existed. Undoing the run hides its untouched rows.",
    )
    duplicate_of_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("transactions.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        doc="Set on the losing row of a user-confirmed duplicate → the surviving transaction. "
        "Non-null = soft-hidden: excluded from every figure, listing, and detection, and skipped "
        "by sync so the flag persists across re-syncs. Reversible (unmerge clears it and restores "
        "any manual-account balance). We never hard-delete, so the survivor is never removed.",
    )
    moved_manual_account_id: Mapped[str | None] = mapped_column(
        String,
        ForeignKey("accounts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
        doc="The hand-kept account the one-sided transfer pass moved by this row's amount (#1196): "
        "written by the pass when it adjusts a manual balance, so the pot can list what moved it "
        "since the stand the reader stated. Null on a row that moved nothing, and on a pair.",
    )
    # WHAT THE MOVE WAS, KEPT (#1743, point 4): a move in another currency converted again when taken
    # back, at a later rate than the pass used, left the difference in the pot. Not named `*_minor`:
    # that suffix marks the trigger-written twins of #1847.
    moved_manual_minor_units: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        doc="The row's amount as the one-sided transfer pass moved the hand-kept account by it "
        "(`moved_manual_account_id`): in whole minor units of THAT account's currency, signed as "
        "`amount` (the pot moved by minus it). Taking the move back, putting it back and handing it "
        "to a booking read this, so the pot gets back exactly what it got. Read only beside "
        "`moved_manual_account_id`; NULL on a move made before the column, which is converted "
        "again at the rate of the row's own day, as before.",
    )
    one_sided_walk_key: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
        doc="The transfer matcher's bookkeeping (#2924): on a debit it flagged one-sided, the key of "
        "the walk that last found it no other leg, from what that walk read (`transfer_matcher."
        "_walk_key`). A run walks the debit again only when the key differs. No amount; NULL until "
        "the first such walk.",
    )

    notes: Mapped[str | None] = mapped_column(
        String(2000),
        nullable=True,
        doc="Free-text note from the user on this transaction.",
    )
    tags: Mapped[list | None] = mapped_column(
        JSON,
        nullable=True,
        doc="List of free-text labels (strings) the user attaches to this transaction.",
    )
    splits: Mapped[list | None] = mapped_column(
        JSON,
        nullable=True,
        doc="Optional split across multiple categories: list of "
            "{category_id, amount, note?}. Sum of the amounts = transaction amount.",
    )
    categorization_source: Mapped[str | None] = mapped_column(
        String(32),
        nullable=True,
        doc="Source of the categorization: memory/rule/dictionary/description/txn_code/ml/fallback/manual",
    )
    is_recurring_override: Mapped[bool | None] = mapped_column(
        nullable=True,
        doc="Manual override for recurring detection: True=force recurring, False=force non-recurring, None=auto-detect",
    )
    is_subscription: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        doc="Deterministic subscription-flag derived from recurring pattern detection.",
    )
    is_fixed_cost: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        doc="Deterministic fixed-cost flag derived from recurring pattern detection (mortgage, rent, energy, insurance, etc.).",
    )
    sepa_mandate_ref: Mapped[str | None] = mapped_column(
        nullable=True,
        index=True,
        doc="SEPA direct-debit mandate reference ('Machtiging') for a recurring direct debit, "
        "extracted from the bank remittance. Identifies the underlying contract across "
        "payments (for contract tracking / dedup); None for non-mandate transactions.",
    )

    account: Mapped[Account | None] = relationship(
        "Account",
        back_populates="transactions",
        foreign_keys=[account_id],
        lazy="joined",
    )
    category: Mapped[Category | None] = relationship(
        "Category",
        back_populates="transactions",
        lazy="joined",
    )
    matched_transfer: Mapped[Transaction | None] = relationship(
        "Transaction",
        foreign_keys=[matched_transfer_id],
        primaryjoin="Transaction.matched_transfer_id == Transaction.id",
        remote_side="Transaction.id",
        uselist=False,
        lazy="select",
    )
    attachments: Mapped[list[TransactionAttachment]] = relationship(
        "TransactionAttachment",
        back_populates="transaction",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
    )

    __table_args__ = (
        # Primary query hot paths
        Index("ix_transactions_booking_date", "booking_date"),
        Index("ix_transactions_account_id", "account_id"),
        # Kruispost algorithm
        Index("ix_transactions_counterparty_iban", "counterparty_iban"),
        # Compound: most dashboard queries filter by account + date range
        Index("ix_transactions_account_booking", "account_id", "booking_date"),
        # Compound: Kruispost amount matching within date window
        Index("ix_transactions_amount_date", "amount", "booking_date"),
        # Compound: per-category month spend roll-up (envelopes/budgets/category breakdown).
        # Its left prefix also covers plain category_id lookups, so no separate index is needed.
        Index("ix_transactions_category_booking", "category_id", "booking_date"),
        # THE THREE THE MIGRATIONS CREATED (024, 029) AND NO MODEL DECLARED (#666): the suite
        # builds its schema from these models, so it ran on tables without them.
        Index("ix_transactions_counterparty_name", "counterparty_name"),
        Index("ix_transactions_transaction_date", "transaction_date"),
        Index("ix_transactions_date_internal", "booking_date", "is_internal_transfer"),
        # THE DOUBLE-IMPORT SCAN (#847): the three equalities of the IBAN half of
        # `duplicate_pairs.same_movement_halves`, which SQLite would otherwise scan by `account_id` alone.
        Index(
            "ix_transactions_account_iban_description",
            "account_id",
            "counterparty_iban",
            "description",
        ),
        # THE NORMALISED IBAN (#1530) has an index too, declared below the class: it is built on
        # `normalized_counterparty_iban()`, and the queries compare that same function.
        # THE RE-IMPORT KEY (#794): a constraint, not a check. Partial, so the NULLs of synced and
        # pre-#794 rows never collide with each other.
        Index(
            "ux_transactions_account_source_line",
            "account_id",
            "source_line_hash",
            unique=True,
            sqlite_where=text("source_line_hash IS NOT NULL"),
        ),
        # No standalone category_id index and no low-selectivity boolean indexes (migration
        # 76bbd9e0331f): they never drove a hot query and only added write-amplification.
    )

    def __repr__(self) -> str:
        return (
            f"<Transaction id={self.id!r} amount={self.amount!r} "
            f"date={self.booking_date!r} internal={self.is_internal_transfer!r}>"
        )

    @property
    def is_auto_categorized(self) -> bool:
        """True when the current category was set by automation, not by a user lock/override."""
        if self.category_id is None:
            return False
        if self.is_manual_override or self.is_locked_by_user:
            return False
        source = (self.categorization_source or "").strip().lower()
        return source not in {"", "manual"}


def normalized_counterparty_iban() -> ColumnElement[str]:
    """The counterparty IBAN as the category memory keys it, upper case with the spaces out, in SQL
    and spelled exactly as `ix_transactions_counterparty_iban_normalized` below is built (#1530).

    ONE SPELLING FOR THE INDEX AND FOR EVERY QUERY, WITH THE LITERALS INLINE. SQLite uses an
    expression index only for a comparison on the expression it indexes, and it compares the two as
    written: `func.replace(col, " ", "")` sends `replace(counterparty_iban, ?, ?)`, which is another
    expression than `replace(counterparty_iban, ' ', '')`, and a full scan of `transactions`, up to
    three of them inside the write of one answered row.
    """
    return func.upper(
        func.replace(Transaction.counterparty_iban, literal_column("' '"), literal_column("''"))
    )


# Below the class, because it is built on the expression above, which the queries share.
Index("ix_transactions_counterparty_iban_normalized", normalized_counterparty_iban())


# THE BANK'S PENDING STATUS, a column of its own (#2827, F1). A row the bank has not booked moved no
# balance (#1743), and `duplicate_pairs.moved_its_balance` found one by reading every row's payload
# text on every balance walk: about half of the first screen's backend time on a long ledger. The
# column holds `same_booking.is_pending` of the row's payload, kept by the two triggers below on every
# write (the ORM, a Core update, raw SQL, and code older than the column, which writes past it), the
# way the money twins are kept (#1849). It is not mapped: nothing in Python reads it or writes it, so
# no object can hold a value the trigger has since corrected. Migration `6b1e4d9a2f37` creates the
# same column and triggers on an existing database and fills the column;
# `tests/test_schema_matches_migrations.py` holds the trigger text equal.
_table = cast(Table, Transaction.__table__)
_table.append_column(Column("bank_pending", Boolean, nullable=False, server_default=false()))

#: `same_booking.is_pending` in SQL: the payload's `status`, any case, one of the bank's two words for
#: a row it has not booked (`PENDING_STATUSES`); no JSON, or JSON that is no object, is not pending.
#: Python's `json.dumps` writes a number it cannot hold as `NaN` or `Infinity`, which strict JSON has
#: not: the text is read with those words as 0, so such a payload still parses on every SQLite, and
#: `json_valid` keeps text that is no JSON from making a write fail.
_READ = "replace(replace(NEW.raw_payload, 'NaN', '0'), 'Infinity', '0')"
_PENDING = (
    f"CASE WHEN json_valid({_READ}) "
    f"THEN upper(coalesce(json_extract({_READ}, '$.status'), '')) IN ('HOLD', 'PDNG') ELSE 0 END"
)


def bank_pending_triggers() -> dict[str, str]:
    """{name: CREATE TRIGGER text} of the two triggers that keep `bank_pending`, as migration
    `6b1e4d9a2f37` creates them."""
    return {
        "transactions_bank_pending_ins": (
            "CREATE TRIGGER transactions_bank_pending_ins AFTER INSERT ON transactions "  # noqa: S608 — module constants only
            f"WHEN NEW.bank_pending IS NOT ({_PENDING}) "
            f"BEGIN UPDATE transactions SET bank_pending = ({_PENDING}) WHERE id = NEW.id; END"
        ),
        "transactions_bank_pending_upd": (
            "CREATE TRIGGER transactions_bank_pending_upd AFTER UPDATE OF raw_payload, bank_pending ON transactions "  # noqa: S608 — module constants only
            f"WHEN NEW.bank_pending IS NOT ({_PENDING}) "
            f"BEGIN UPDATE transactions SET bank_pending = ({_PENDING}) WHERE id = NEW.id; END"
        ),
    }


for _ddl in bank_pending_triggers().values():
    event.listen(_table, "after_create", DDL(_ddl).execute_if(dialect="sqlite"))
