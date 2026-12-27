// Shared trigger definitions used by both the notification matrix and per-channel trigger pickers.
// All notification surfaces (push, Apprise channels) use the same set of triggers.
//
// `pushDelivers` IS WHETHER ANYTHING SENDS THE EVENT AS A PUSH (#1628), and the matrix draws a push
// switch only where it is true. `send_push` is called for sync_error and token_expiry (the sync),
// daily_alerts (the digest) and large_debit, budget and upcoming_bill (their daily checks in
// `main.py`). bank_disconnect goes to channels alone, and copilot_digest is not a push trigger at
// all (the server refuses it), so a switch for either saved a choice nothing would act on.

export const TRIGGER_ROWS = [
  {
    key: "large_debit",
    labelKey: "settings.notifMatrix.triggerLargeExpense",
    descKey: "settings.notifMatrix.triggerLargeExpenseDesc",
    labelFallback: "Large expense",
    inAppAlwaysOn: true,
    pushDelivers: true,
  },
  {
    key: "budget",
    labelKey: "settings.notifMatrix.triggerBudgetOverflow",
    descKey: "settings.notifMatrix.triggerBudgetOverflowDesc",
    labelFallback: "Budget overflow",
    inAppAlwaysOn: true,
    pushDelivers: true,
  },
  {
    key: "upcoming_bill",
    labelKey: "settings.notifMatrix.triggerUpcomingBill",
    descKey: "settings.notifMatrix.triggerUpcomingBillDesc",
    labelFallback: "Upcoming bill",
    inAppAlwaysOn: false,
    pushDelivers: true,
  },
  {
    key: "bank_disconnect",
    labelKey: "settings.notifMatrix.triggerBankDisconnect",
    descKey: "settings.notifMatrix.triggerBankDisconnectDesc",
    labelFallback: "Bank connection expired",
    inAppAlwaysOn: true,
    pushDelivers: false,
  },
  {
    key: "token_expiry",
    labelKey: "settings.notifMatrix.triggerTokenExpiry",
    descKey: "settings.notifMatrix.triggerTokenExpiryDesc",
    labelFallback: "Bank connection expiring",
    inAppAlwaysOn: true,
    pushDelivers: true,
  },
  {
    key: "sync_error",
    labelKey: "settings.notifMatrix.triggerSyncError",
    descKey: "settings.notifMatrix.triggerSyncErrorDesc",
    labelFallback: "Sync error",
    inAppAlwaysOn: true,
    pushDelivers: true,
  },
  {
    key: "daily_alerts",
    labelKey: "settings.notifMatrix.triggerDailyDigest",
    descKey: "settings.notifMatrix.triggerDailyDigestDesc",
    labelFallback: "Daily digest",
    inAppAlwaysOn: false,
    pushDelivers: true,
  },
  {
    key: "copilot_digest",
    labelKey: "settings.notifMatrix.triggerCopilotDigest",
    descKey: "settings.notifMatrix.triggerCopilotDigestDesc",
    labelFallback: "Weekly copilot digest",
    inAppAlwaysOn: false,
    pushDelivers: false,
  },
] as const;

export type TriggerKey = (typeof TRIGGER_ROWS)[number]["key"];
