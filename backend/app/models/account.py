from __future__ import annotations

from datetime import date, datetime
from typing import TYPE_CHECKING

import sqlalchemy as sa
from sqlalchemy import Date, DateTime, Float, String
from sqlalchemy.orm import Mapped, aliased, mapped_column, relationship

from app.models.base import Base, TimestampMixin
from app.models.money_minor_triggers import minor_twin

if TYPE_CHECKING:
    from sqlalchemy.sql import ColumnElement

    from app.models.transaction import Transaction


#: The first day of a hide nothing kept (#1743): `Account.hidden_on` after a restore from a hide made
#: before that column, and an `AccountHidePeriod` whose start is not on file (#1974). No stored day
#: comes before it, so none is taken as having held the account.
HIDE_DAY_NOT_ON_FILE = date.min

#: The two booking clauses of `Account`, built once (#2696). A clause is immutable, and building one
#: (two subqueries and an alias) took about 0.9 ms, some twenty times on the dashboard's first
#: screen. Only the class's own: one asked through an alias of it is built for that alias.
_BUILT_CLAUSES: dict[str, ColumnElement[bool]] = {}


class Account(Base, TimestampMixin):
    """
    Represents a bank account linked via the Enable Banking API.

    The `id` is the opaque account identifier returned by the Enable
    Banking API, used as the primary key to prevent duplication across syncs.
    """

    __tablename__ = "accounts"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    iban: Mapped[str] = mapped_column(
        String(34),
        unique=True,
        nullable=False,
        doc="IBAN of this account (NL-format: 18 chars, max 34 for SEPA).",
    )
    name: Mapped[str] = mapped_column(
        String(255),
        nullable=False,
        doc="Human-readable label, e.g. 'Checking account' or 'Savings account'.",
    )
    balance: Mapped[float] = mapped_column(
        Float,
        nullable=False,
        default=0.0,
        doc="Most recent known balance in `currency` units.",
    )
    balance_minor: Mapped[int | None] = minor_twin(
        "`balance` in whole minor units of `currency` (#1847); written by triggers (the "
        "migration's, or `money_minor_triggers`' after a `create_all`) and read back after "
        "every flush (#1849); read by the money paths #1849 has converted."
    )
    balance_source: Mapped[str | None] = mapped_column(
        String(16),
        nullable=True,
        doc=(
            "WHETHER `balance` was measured at all, and by whom: 'provider' (the bank stated it), "
            "'transactions' (derived from this account's own running balance when /balances gave "
            "nothing), 'user' (a human typed it), or 'absent' (NOBODY stated it -- the column is "
            "NOT NULL, so the stored figure is a placeholder rather than a measurement, and every "
            "total built on it is withheld). NULL means the row predates this column and is "
            "counted: existing installs must not have their net worth blanked by an upgrade. "
            "Deliberately not settable through the API: it records what happened, not what anyone "
            "chose. An UNKNOWN value is withheld rather than counted, so a later 'stale' or "
            "'estimated' is refused the day it is first written (#412)."
        ),
    )
    currency: Mapped[str] = mapped_column(
        String(3),
        nullable=False,
        default="EUR",
        doc="ISO 4217 currency code.",
    )
    last_synced: Mapped[datetime | None] = mapped_column(
        DateTime,
        nullable=True,
        doc="UTC timestamp of the last successful sync for this account.",
    )
    is_active: Mapped[bool] = mapped_column(
        nullable=False,
        default=True,
        doc="What the bank says: the account is (still) returned. Set by the sync; read together with `hidden_by_user`.",
    )
    # WHAT THE READER SAYS, apart from what the bank says (#579): the sync sets `is_active` and never
    # touches this column; `GET /accounts` and every total read both (`counts_in_totals`, #1621).
    hidden_by_user: Mapped[bool] = mapped_column(
        nullable=False,
        default=False,
        server_default=sa.false(),
        doc="The reader hid this account. Survives every sync; cleared by the reader alone.",
    )
    # Still written for a code-only rollback to before #1974; read by nothing (`AccountHidePeriod`).
    hidden_on: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
        doc=(
            "The first local day the reader hid this account, written by the hide "
            "(`PATCH`/`DELETE /accounts/{id}`) and kept by a restore and a second hide. Read by "
            "nothing since #1974: the history reads `account_hide_periods`, every period the "
            "account counted in no total. NULL on an account never hidden since this column, and "
            "on one hidden before it; `HIDE_DAY_NOT_ON_FILE` once such an account is restored."
        ),
    )
    # WHERE THE READER PUT IT (#1078, F40). Every list of accounts was sorted by name and nothing
    # could change it, so the account a reader opens every day stood wherever the alphabet put it.
    sort_order: Mapped[int | None] = mapped_column(
        nullable=True,
        default=None,
        doc=(
            "Where the reader placed this account in the accounts panel, from "
            "`POST /accounts/reorder`. NULL means they have not, and the name decides -- so an "
            "install nobody has reordered lists exactly as it always did. Sorted as "
            "(sort_order, name) with NULLs last, the reading `categories.sort_order` has. Order "
            "only: no balance, total or figure reads it."
        ),
    )
    # CLOSED, AND COUNTED IN (#1078, F21 and F41): read through the predicates below.
    closed_on: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
        default=None,
        doc=(
            "The last local day the account was open, from `PATCH /accounts/{id}`: it counts in "
            "every figure up to and including this day and in none after it, and the sync no "
            "longer reads it. Never after today. NULL while it is open; a reopen clears it."
        ),
    )
    counts_in: Mapped[bool] = mapped_column(
        nullable=False,
        default=True,
        server_default=sa.true(),
        doc=(
            "False when the reader left the account out of every figure, on every day, while it "
            "stays in the accounts list and its bookings in the transaction list."
        ),
    )
    is_manual: Mapped[bool] = mapped_column(
        nullable=False,
        default=False,
        doc="True for manually added accounts (e.g. savings); False for Enable Banking sync'd accounts.",
    )
    is_own_account: Mapped[bool] = mapped_column(
        nullable=False,
        default=True,
        doc="Marks whether this account belongs to the household and should be considered for internal-transfer detection.",
    )
    manual_account_kind: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
        doc="The account's kind: 'savings', 'checking', 'card', 'broker' or 'debt'. Free text, not an "
        "enum. Named `manual_` because only hand-kept accounts carried one until #1021; the sync "
        "now seeds 'debt' from the ISO 20022 codes LOAN, MGLD and ODFT, so a synced account can "
        "carry one too. Null where neither the reader nor the sync has said.",
    )
    savings_goal: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
        doc="Optional savings target in EUR; only meaningful for manual savings accounts.",
    )
    savings_goal_minor: Mapped[int | None] = minor_twin(
        "`savings_goal` in whole minor units of the base currency (#1847); written by triggers "
        "(the migration's, or `money_minor_triggers`' after a `create_all`) and read back after "
        "every flush (#1849); no money path reads it yet."
    )
    savings_target_date: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
        doc="Optional target date for the savings goal; feeds the savings-pace advice (F14).",
    )
    balance_as_of: Mapped[date | None] = mapped_column(
        Date,
        nullable=True,
        doc=(
            "THE DAY `balance` IS TRUE FOR, and the reason the transfer pass can be trusted to "
            "move it. That pass folds a transfer into a hand-kept balance only when the transfer "
            "was booked on or after the day the balance was stated -- otherwise the money was "
            "already inside the figure the reader typed. Before this column the anchor was "
            "`created_at`, which does not move when the reader restates the balance, so a "
            "transfer booked between the two was subtracted a second time: silently, once, on the "
            "one figure the reader is the authority on (#626). "
            "NULL means the row predates this column and falls back to `created_at` -- the same "
            "reading `balance_source` and `account_kind_source` settled on, and it keeps every "
            "existing install's behaviour exactly as it was. "
            "RULE B (#627): what comes from outside -- a sync row or an imported one -- counts "
            "from this day, whatever its id prefix; what the reader books by hand always counts, "
            "because it is the reader's own fact; and the reconcile write is for linked accounts, "
            "because on a hand-kept one this figure IS the statement. "
            "A DATE, not a timestamp, because it is compared against `booking_date`, which is a "
            "date. Stamped with today wherever a person or a provider STATES the balance; "
            "deliberately NOT stamped by a movement that carries its own dated transaction, and "
            "never by the transfer pass itself -- that would push the bound past a leg it has not "
            "reached yet. Whether a reader may state a balance as of an EARLIER day is an open "
            "design question; this column already holds whatever date is written into it."
        ),
    )
    account_kind_source: Mapped[str | None] = mapped_column(
        String(16),
        nullable=True,
        doc=(
            "HOW `manual_account_kind` was decided: 'bank' (the provider sent an ISO 20022 "
            "cash_account_type), 'name' (guessed from the account name), or 'user' (chosen by "
            "hand). NULL means unknown — an account typed before this column existed. It cannot "
            "be reconstructed, because the seeder only ever writes into a NULL kind, so a stored "
            "kind can no longer be told apart from a hand-set one; such an account is shown "
            "WITHOUT a provenance line rather than with a guessed one. Deliberately not settable "
            "through the API: it records what happened, not what anyone chose (#413)."
        ),
    )
    settlement_iban: Mapped[str | None] = mapped_column(
        String(34),
        nullable=True,
        doc=(
            "For a card: the ISSUER's collection IBAN — the account its monthly settlement is "
            "paid to. Enable Banking never sends it, because it belongs to the issuer rather "
            "than to the card, so a human enters it. Recording it is what makes the settlement "
            "recognisable as an internal transfer instead of the same spend counting twice "
            "(#410). Deliberately NOT `iban`: that one is unique and the sync merges accounts by "
            "it, while two cards from one issuer share this value."
        ),
    )
    settlement_payee: Mapped[str | None] = mapped_column(
        String(140),
        nullable=True,
        doc=(
            "For a card: the payee its monthly payment names, as the reader typed it, for a payment "
            "no settlement IBAN names (a card in the United States). Safe to spend keeps a "
            "recurring payment to that payee out of the bills, because the card's balance already "
            "holds it (#2507). Compared as a recurring group's name key is, so case, spaces and "
            "punctuation do not matter."
        ),
    )
    low_balance_threshold: Mapped[float | None] = mapped_column(
        Float,
        nullable=True,
        doc="Per-account low-balance threshold, in the base currency. NULL = use the global LOW_BALANCE_THRESHOLD setting.",
    )
    low_balance_threshold_minor: Mapped[int | None] = minor_twin(
        "`low_balance_threshold` in whole minor units of the base currency (#1847); written by "
        "triggers (the migration's, or `money_minor_triggers`' after a `create_all`) and read "
        "back after every flush (#1849); the low-balance alert compares with it (#1849)."
    )

    transactions: Mapped[list[Transaction]] = relationship(
        "Transaction",
        back_populates="account",
        # Named, because `transactions` has two paths to `accounts` since #1196
        # (`moved_manual_account_id` beside `account_id`) and the ORM refuses to guess.
        foreign_keys="Transaction.account_id",
        lazy="select",
        cascade="all, delete-orphan",
    )

    @classmethod
    def counts_while_open(cls) -> ColumnElement[bool]:
        """The accounts some figure counts: active, not hidden and not left out (#1621, #1078). A
        closed one is among them, on the days up to its closing day (`booked_while_open`)."""
        return sa.and_(
            cls.is_active.is_(True), cls.hidden_by_user.is_(False), cls.counts_in.is_(True)
        )

    @classmethod
    def counts_in_totals(cls) -> ColumnElement[bool]:
        """The accounts every total of today adds up: `counts_while_open`, and not closed (#1078).

        ONE PREDICATE FOR EVERY FIGURE OF TODAY: the panel's totals, net worth, the buffer, Ready to
        assign and the alerts. Every change of it opens or closes a period out (`AccountHidePeriod`,
        #1974). Ownership is `is_own_account`, which none of these touch: a transfer to or from such
        an account stays a move between own accounts. A reader of bookings asks
        `booking_counts_in_totals`.
        """
        return sa.and_(cls.counts_while_open(), cls.closed_on.is_(None))

    @property
    def counts_today(self) -> bool:
        """`counts_in_totals` of the row in memory, which a flush compares (`AccountHidePeriod`)."""
        return (
            bool(self.is_active)
            and not self.hidden_by_user
            and self.counts_in is not False
            and self.closed_on is None
        )

    @classmethod
    def booking_counts_in_totals(cls) -> ColumnElement[bool]:
        """A booking's half of `counts_while_open`: on no account the figures leave out (#1621),
        and not after the closing day of its own (#1078, `booked_while_open`).

        THE OWNER'S RULING OF 27 SEPTEMBER 2026: only the transaction list still shows such
        bookings. Every reader that takes bookings from every account, a hand-kept one included,
        takes this clause rather than the cashflow scope's list of linked accounts.
        """
        if cls is Account and (built := _BUILT_CLAUSES.get("booking_counts_in_totals")) is not None:
            return built
        from app.models.transaction import Transaction

        # Never correlated: inside a query that also reads `accounts` it still asks every account.
        uncounted = sa.select(cls.id).where(sa.not_(cls.counts_while_open())).correlate(None)
        clause = sa.and_(
            sa.or_(Transaction.account_id.is_(None), Transaction.account_id.notin_(uncounted)),
            cls.booked_while_open(),
        )
        if cls is Account:
            _BUILT_CLAUSES["booking_counts_in_totals"] = clause
        return clause

    @classmethod
    def booked_while_open(cls) -> ColumnElement[bool]:
        """A booking on no account closed before its day (#1078, F21): the transaction list shows
        one after it, and no figure counts it. The cashflow scope's list of linked accounts holds a
        closed one, so that scope takes this clause beside it. A booking on an open account is
        answered by the list of closed ones, read once; only one on a closed account asks its day."""
        if cls is Account and (built := _BUILT_CLAUSES.get("booked_while_open")) is not None:
            return built
        from app.models.transaction import Transaction

        closed_ids = sa.select(cls.id).where(cls.closed_on.is_not(None)).correlate(None)
        closed = aliased(cls)
        closing_day = (
            sa.select(closed.closed_on)
            .where(closed.id == Transaction.account_id)
            .correlate_except(closed)
            .scalar_subquery()
        )
        clause = sa.or_(
            Transaction.account_id.is_(None),
            Transaction.account_id.notin_(closed_ids),
            Transaction.booking_date <= closing_day,
        )
        if cls is Account:
            _BUILT_CLAUSES["booked_while_open"] = clause
        return clause

    def __repr__(self) -> str:
        return f"<Account id={self.id!r} iban={self.iban!r} name={self.name!r}>"
