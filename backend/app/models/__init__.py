"""
SQLAlchemy ORM model registry.

Importing this package registers all models against Base.metadata,
which is required by Alembic's autogenerate and by engine.begin()
create_all() calls. Always import from here rather than individual
model modules to guarantee all tables are registered.
"""

from __future__ import annotations

from app.models.account import Account
from app.models.account_balance_adjustment import AccountBalanceAdjustment
from app.models.account_balance_snapshot import AccountBalanceSnapshot
from app.models.account_hide_period import AccountHidePeriod
from app.models.activity_event import ActivityEvent
from app.models.api_key import ApiKey
from app.models.app_setting import AppSetting
from app.models.assistant import (
    AssistantConversation,
    AssistantMemory,
    AssistantMessage,
)
from app.models.auth import (
    AuthSession,
    AuthUser,
    AuthWebAuthnChallenge,
    AuthWebAuthnCredential,
    LoginAudit,
    PasswordResetToken,
    RecoveryCode,
)
from app.models.base import Base, TimestampMixin
from app.models.budget_envelope import BudgetEnvelope
from app.models.budget_envelope_posting import BudgetEnvelopePosting
from app.models.categorization_governance import (
    CategorizationDecision,
    CategorizationFeedback,
    CategorizationPolicyVersion,
    ModelTrainingRun,
)
from app.models.category import Category
from app.models.category_memory import CategoryMemory
from app.models.city_coordinates import CityCoordinates
from app.models.crypto_wallet import CryptoWallet
from app.models.dashboard_alert_acknowledgement import DashboardAlertAcknowledgement
from app.models.enable_banking_session import (
    EnableBankingSession,
    EnableBankingSessionAccount,
)
from app.models.exchange_rate import ExchangeRate, ExchangeRateHistory
from app.models.founding_survey import FoundingSurvey
from app.models.import_run import ImportRun
from app.models.investment import Investment
from app.models.investment_snapshot import InvestmentSnapshot
from app.models.manual_asset import ManualAsset, ManualAssetValuation
from app.models.merchant import Merchant, MerchantAlias
from app.models.money_minor_triggers import (
    create_money_minor_triggers as create_money_minor_triggers,  # after every create_all (#1849)
)
from app.models.money_minor_writer import (
    minor_of as minor_of,  # the writers write the twins (#1852)
)
from app.models.net_worth_milestone import NetWorthMilestone
from app.models.net_worth_snapshot import NetWorthSnapshot
from app.models.notification_channel import NotificationChannel
from app.models.push_subscription import PushSubscription
from app.models.reader_preference import ReaderPreference as ReaderPreference
from app.models.recurring_tab_override import RecurringTabOverride as RecurringTabOverride
from app.models.report_template import (
    ReportArchive,
    ReportRun,
    ReportSubscription,
    ReportSubscriptionDispatch,
    ReportSubscriptionRecipient,
    ReportTemplate,
    ReportTemplateVersion,
)
from app.models.rule import Rule
from app.models.subscription_profile import SubscriptionProfile
from app.models.transaction import Transaction
from app.models.transaction_attachment import TransactionAttachment
from app.models.waitlist_signup import WaitlistSignup, WaitlistUnsubscribe

__all__ = [
    "Base",
    "TimestampMixin",
    "BudgetEnvelope",
    "BudgetEnvelopePosting",
    "Account",
    "AccountBalanceAdjustment",
    "AccountBalanceSnapshot",
    "AccountHidePeriod",
    "AuthUser",
    "AuthSession",
    "RecoveryCode",
    "LoginAudit",
    "PasswordResetToken",
    "AuthWebAuthnCredential",
    "AuthWebAuthnChallenge",
    "Category",
    "CategorizationPolicyVersion",
    "ActivityEvent",
    "CategorizationDecision",
    "CategorizationFeedback",
    "ModelTrainingRun",
    "CategoryMemory",
    "CityCoordinates",
    "EnableBankingSession",
    "EnableBankingSessionAccount",
    "ExchangeRate",
    "ExchangeRateHistory",
    "ImportRun",
    "Investment",
    "InvestmentSnapshot",
    "ManualAsset",
    "ManualAssetValuation",
    "AssistantConversation",
    "AssistantMessage",
    "AssistantMemory",
    "CryptoWallet",
    "DashboardAlertAcknowledgement",
    "Rule",
    "ReportTemplate",
    "ReportTemplateVersion",
    "ReportRun",
    "ReportArchive",
    "ReportSubscription",
    "ReportSubscriptionRecipient",
    "ReportSubscriptionDispatch",
    "SubscriptionProfile",
    "Transaction",
    "TransactionAttachment",
    "WaitlistSignup",
    "WaitlistUnsubscribe",
    "FoundingSurvey",
    "Merchant",
    "MerchantAlias",
    "NetWorthMilestone",
    "NetWorthSnapshot",
    "NotificationChannel",
    "PushSubscription",
    "ApiKey",
    "AppSetting",
    "ReaderPreference",
    "RecurringTabOverride",
]
