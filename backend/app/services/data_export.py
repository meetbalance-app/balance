"""Portable JSON data export (F12 — open ecosystem).

Produces a single, documented, machine-readable bundle of the user's core data
so the self-hosted community can build integrations on top of it. Unlike the
binary SQLite backup (`/system/backup`), this is an open, parseable format; unlike
the per-resource CSV export, it covers the full picture in one document.

Read-only. Transactions are capped at ``MAX_TRANSACTIONS`` for safety; truncation
is flagged in the bundle meta so consumers never mistake a partial export for a
complete one. The bundle is a SUBSET of the owner's data by design (#918): ``meta.omitted``
names every collection it leaves out and why, and ``meta.portable_copy`` points at the SQLite
backup, which carries everything.

AMOUNTS ARE TEXT SINCE VERSION 2 (#1850, ADR-0045 decision 3): each one with exactly its currency's
decimals ("-12.50", "1234", "-1.234"), read from its minor-unit twin, so no float sits anywhere on
the way (`services/export_amounts.py`). `meta.base_currency` names the currency of the amounts that
carry none of their own: a savings goal, a monthly budget, a rule's bounds. A quantity is not an
amount and stays a number. Version 1 wrote every amount as a JSON number.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.money import Money
from app.core.timezone import now_local
from app.models.account import Account
from app.models.category import Category
from app.models.investment import Investment
from app.models.manual_asset import ManualAsset
from app.models.rule import Rule
from app.models.transaction import Transaction
from app.schemas.money import money_text
from app.schemas.transaction import read_split_parts
from app.services import fx
from app.services.export_amounts import amount_text

EXPORT_FORMAT = "balance.data-export"
EXPORT_VERSION = 2
MAX_TRANSACTIONS = 100_000


# THE PORTABLE COPY IS THE SQLITE BACKUP. `POST /system/backup` carries every table there is; this
# bundle is the open-format SUBSET for integrations, and a reader asking for "my data" is sent to
# the backup. The export does not grow to carry the other collections — it NAMES them in
# `meta.omitted`, each with the reason it stays out, and a test holds every table in the metadata to
# one of the three lists below, so a table added later cannot go missing quietly.

#: Collections this bundle serialises, by model name.
EXPORTED: frozenset[str] = frozenset(
    {"Account", "Category", "Rule", "Investment", "ManualAsset", "Transaction"}
)

#: The owner's own data this bundle does NOT carry, and why. Every one of these is in the backup.
OMITTED: dict[str, str] = {
    # money history
    "BudgetEnvelope": "budget board rows per month — derived from budgets and bookings, and re-derived on read",
    "BudgetEnvelopePosting": "the assign/move ledger of the budget board — recomputable from its rows",
    "AccountBalanceAdjustment": "stated-balance corrections — history behind a figure, not the figure",
    "AccountBalanceSnapshot": "daily balance history — recomputed by the nightly snapshot",
    "AccountHidePeriod": "the periods an account counted in no total — history behind a figure; in the backup only",
    "NetWorthSnapshot": "daily net-worth history — recomputed by the nightly snapshot",
    "NetWorthMilestone": "net-worth milestones — the owner's own marks; in the backup only",
    "InvestmentSnapshot": "investment value history — in the backup only",
    "ManualAssetValuation": "dated valuations behind a manual asset — in the backup only",
    "CryptoWallet": "watched wallet addresses — in the backup only",
    "SubscriptionProfile": "contract dates and notice periods per counterparty — in the backup only",
    # the reader's corrections and the engine's trail
    "CategorizationFeedback": "the reader's own corrections — this is what teaches the engine; in the backup only",
    "CategoryMemory": "counterparty→category memory learned from those corrections",
    "CategorizationDecision": "per-transaction decision trace of the engine — evidence, not data",
    "MerchantAlias": "the reader's own names for counterparties",
    "DashboardAlertAcknowledgement": "which alerts were acknowledged",
    "RecurringTabOverride": "the reader's own corrections to the recurring list — which tab, which are pinned",
    "ReaderPreference": "the reader's own settings — board layout, language, theme, saved filters",
    "ActivityEvent": "the activity log — what happened, as the reader would ask about it",
    "CityCoordinates": "places the owner's transactions had Balance look up (Nominatim, before #1312) — location history, in the backup only",
    "ImportRun": "one row per statement import — the moment, the file's name and a count; the rows it stamped carry its id",
    "AppSetting": "settings stored in the database — some hold secrets, all are operator state",
    # attachments and free text
    "TransactionAttachment": "receipt files — the rows point at files on disk that JSON cannot carry",
    "AssistantConversation": "copilot conversations",
    "AssistantMessage": "copilot messages",
    "AssistantMemory": "what the copilot was told to remember",
    # reports and forecasts
    "ReportTemplate": "report designs — in the backup only",
    "ReportTemplateVersion": "report design history",
    "ReportRun": "generated reports and their frozen figures",
    "ReportArchive": "archived report output",
    "ReportSubscription": "report mail schedules — carry addresses",
    "ReportSubscriptionRecipient": "the addresses a report schedule mails to — other people's, often",
    "ReportSubscriptionDispatch": "the send log of report schedules — when, to whom, and whether it arrived",
    # channels and devices
    "NotificationChannel": "notification endpoints — encrypted at rest and never exported in clear",
    "PushSubscription": "browser push subscriptions — bound to one device",
    # credentials, sessions and consents: never leave through an export
    "AuthUser": "the account and its password hash — credentials never leave through an export",
    "AuthSession": "live sessions",
    "RecoveryCode": "recovery codes — secrets",
    "AuthWebAuthnCredential": "passkeys — secrets bound to this address",
    "ApiKey": "API keys — secrets",
    "LoginAudit": "login history — security evidence, in the backup only",
    "EnableBankingSession": "bank consents — a consent is not portable to another installation",
    "EnableBankingSessionAccount": "the accounts under a bank consent",
    # the public site's own tables (only ever populated on the website instance)
    "WaitlistSignup": "the public site's waitlist — other people's addresses, never a user's export",
    "WaitlistUnsubscribe": "the public site's unsubscribe fingerprints — other people's, never a user's export",
    "FoundingSurvey": "the public site's anonymous survey answers",
}

#: Tables that hold nothing of the owner's: caches, curated data, engine bookkeeping.
NOT_PERSONAL: dict[str, str] = {
    "ExchangeRate": "ECB rates — public data, refetched",
    "ExchangeRateHistory": "ECB rates per day — public data, refetched",
    "Merchant": "the curated merchant dictionary — shipped, not the reader's",
    "CategorizationPolicyVersion": "engine policy versions — configuration, not data",
    "ModelTrainingRun": "training-run audit — engine bookkeeping",
    "AuthWebAuthnChallenge": "ephemeral passkey challenges — expire in minutes",
    "PasswordResetToken": "one-time reset links, their hashes only — end on use and within days",
}


def omitted_meta() -> list[dict[str, str]]:
    """`meta.omitted`: every collection of the owner's data this bundle leaves out, with its reason."""
    return [{"model": name, "reason": reason} for name, reason in OMITTED.items()]


def _iso(value: date | datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _split_parts(t: Transaction, base: str) -> list[dict[str, Any]] | None:
    """A row's split parts as the reader divided it (TXN-6), each amount as text on the row's
    currency's grid like every other amount here; None where the row is not split. A part whose
    stored amount reads as no number keeps a null amount rather than a guess; a stored value that
    is no list of parts at all is no split the app could read, and fails no export either."""
    if not t.splits or not isinstance(t.splits, list):
        return None
    parts = read_split_parts(t.splits, t.currency or base)
    return [
        {
            "category_id": p.get("category_id"),
            "amount": money_text(p["amount"]) if isinstance(p.get("amount"), Money) else None,
            "note": p.get("note"),
        }
        for p in parts
        if isinstance(p, dict)
    ]


async def build_export_bundle(session: AsyncSession) -> dict[str, Any]:
    """Build the full data-export bundle as a JSON-serializable dict."""
    from app.core.version import current_version

    accounts = (await session.execute(select(Account))).scalars().all()
    categories = (await session.execute(select(Category))).scalars().all()
    rules = (await session.execute(select(Rule))).scalars().all()
    investments = (await session.execute(select(Investment))).scalars().all()
    base = await fx.get_base_currency(session)
    manual_assets = (await session.execute(select(ManualAsset))).scalars().all()

    txn_total = len(
        (await session.execute(
            select(Transaction.id).where(Transaction.duplicate_of_id.is_(None))
        )).scalars().all()
    )
    txn_rows = (
        (
            await session.execute(
                select(Transaction)
                .where(Transaction.duplicate_of_id.is_(None))
                .order_by(Transaction.booking_date.desc())
                .limit(MAX_TRANSACTIONS)
            )
        )
        .scalars()
        .all()
    )

    bundle: dict[str, Any] = {
        "meta": {
            "format": EXPORT_FORMAT,
            "version": EXPORT_VERSION,
            "generated_at": now_local().isoformat(),
            "app_version": current_version(),
            "base_currency": base,
            "transaction_count": len(txn_rows),
            "transaction_total": txn_total,
            "transactions_truncated": txn_total > len(txn_rows),
            # WHAT IS NOT HERE, said in the bundle itself (#918): the collections of the owner's
            # data this open-format subset leaves out, each with why, and where the whole lives.
            "carries": sorted(EXPORTED),
            "omitted": omitted_meta(),
            "portable_copy": (
                "POST /system/backup — the SQLite file carries every table, including the ones "
                "listed under omitted; this bundle is the open-format subset for integrations."
            ),
        },
        "accounts": [
            {
                "id": a.id,
                "iban": a.iban,
                "name": a.name,
                "balance": amount_text(a, "balance", a.currency or base),
            # The provenance travels with the number: an export is EVIDENCE, so it states what the
            # figure is rather than withholding it (#412).
            "balance_source": a.balance_source,
                "currency": a.currency,
                "is_active": a.is_active,
                "is_manual": a.is_manual,
                "is_own_account": a.is_own_account,
                "manual_account_kind": a.manual_account_kind,
                "savings_goal": amount_text(a, "savings_goal", base),
                "savings_target_date": _iso(a.savings_target_date),
            }
            for a in accounts
        ],
        "categories": [
            {
                "id": c.id,
                "name": c.name,
                "color": c.color,
                "icon": c.icon,
                "parent_id": c.parent_id,
                "monthly_budget": amount_text(c, "monthly_budget", base),
                "rollover_enabled": c.rollover_enabled,
                "is_system": c.is_system,
                "is_excluded_from_cashflow": c.is_excluded_from_cashflow,
                "is_archived": c.is_archived,
            }
            for c in categories
        ],
        "rules": [
            {
                "id": r.id,
                "pattern": r.pattern,
                "match_field": r.match_field,
                "category_id": r.category_id,
                "priority": r.priority,
                "amount_min": amount_text(r, "amount_min", base),
                "amount_max": amount_text(r, "amount_max", base),
                "is_active": r.is_active,
            }
            for r in rules
        ],
        "investments": [
            {
                "id": i.id,
                "name": i.name,
                "kind": i.kind,
                "quantity": i.quantity,
                "current_value": amount_text(i, "current_value", i.currency or base),
                "cost_basis": amount_text(i, "cost_basis", i.currency or base),
                "currency": i.currency,
                "ticker_symbol": i.ticker_symbol,
                "isin": i.isin,
                "is_active": i.is_active,
            }
            for i in investments
        ],
        "manual_assets": [
            {
                "id": m.id,
                "name": m.name,
                "kind": m.kind,
                "is_liability": m.is_liability,
                "current_value": amount_text(m, "current_value", m.currency or base),
                "currency": m.currency,
                "notes": m.notes,
                "is_active": m.is_active,
            }
            for m in manual_assets
        ],
        "transactions": [
            {
                "id": t.id,
                "account_id": t.account_id,
                "booking_date": _iso(t.booking_date),
                "value_date": _iso(t.value_date),
                "amount": amount_text(t, "amount", t.currency or base),
                "currency": t.currency,
                "counterparty_name": t.counterparty_name,
                # The reader's own name for the other party (#1234), beside the bank's text.
                "counterparty_label": t.counterparty_label,
                "counterparty_iban": t.counterparty_iban,
                "description": t.description,
                "category_id": t.category_id,
                "is_internal_transfer": t.is_internal_transfer,
                "is_subscription": t.is_subscription,
                "excluded_from_reports": t.excluded_from_reports,
                "notes": t.notes,
                "tags": t.tags,
                # The reader's division of the row over categories (TXN-6): without it a split
                # receipt reads as wholly under `category_id`.
                "splits": _split_parts(t, base),
            }
            for t in txn_rows
        ],
    }
    return bundle
