"use client";

import { Fragment, useEffect, useState, useMemo } from "react";
import { DateInput } from "@/components/ui/date-input";
import { instantIsoDate, todayIso } from "@/lib/dates";
import { trendWindow, useScreenPeriod } from "@/lib/screen-period";
import {
  Pencil,
  Check,
  Trash2,
  EyeOff,
  Bell,
  ArrowUpFromLine,
  AlertTriangle,
  PiggyBank,
  Landmark,
  ChevronDown,
  GripVertical,
  Archive,
} from "lucide-react";
import {
  useUpdateAccount,
  useDeleteAccount,
  useReconcile,
  useBalanceHistory,
  useBalanceTrend,
  useInvestments,
  useSavingsGoals,
  useSyncStatus,
  useAccountsSummary,
  useRegionOptions,
} from "@/hooks/use-api";
import { useDragHandle } from "@/hooks/use-drag-handle";
import { SYNC_FAILURE_SENTENCE, syncFailure } from "./sync-failure";
import {
  formatEur,
  cn,
  currencyAffix,
  formatDate,
  formatTimeOfDay,
  groupIban,
  measuredBalance,
  utcStamp,
} from "@/lib/utils";
import { useT } from "@/lib/i18n/context";
import { ApiError, isLoanInCredit } from "@/lib/api";
import { rowsOnAccount } from "@/lib/account-row-count";
import { useConfirm } from "@/components/ui/confirm-dialog";
import { useUndoToast } from "@/components/ui/undo-toast";
import { CardRepaymentsCaveat, couldBeOnlyRepayments } from "./card-repayments-caveat";
import { BalanceRestatements } from "@/components/dashboard/accounts/balance-restatements";
import { WhyItMoved } from "./why-it-moved";
import { MovedByTransfers } from "./moved-by-transfers";
import type { AccountRead } from "@/lib/types";
import { Sparkline } from "@/components/ui/sparkline";
import { CardCaveat } from "@/components/dashboard/card-states";
import { SettlementAccountDialog } from "@/components/settings/sections/settlement-account-dialog";
import { ToggleTrack } from "@/components/ui/toggle";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { stroke16 } from "@/lib/icon-stroke";
import { Emphasised } from "@/components/ui/emphasised";
import { syncAge, valueAge } from "@/lib/freshness";
import {
  ACCOUNT_KINDS,
  MANUAL_ACCOUNT_KINDS,
  movesWithoutTransaction,
  type AccountKind,
} from "@/lib/account-kinds";
import { formatBalanceInput, formatNumberInput, parseBalanceInput } from "@/lib/money-input";
import { KindPicker } from "./kind-picker";
import { SavingsGoalEditor } from "@/components/dashboard/savings-goal-editor";
import { parseMoney } from "@/lib/money-input";
import { FieldRefusal, REFUSED_RING } from "@/components/ui/field-refusal";

// ── Balance history panel (manual accounts) ────────────────────────────────

function BalanceHistoryPanel({ accountId, currency }: { accountId: string; currency: string }) {
  const t = useT();
  const { data, isLoading } = useBalanceHistory(accountId, true);

  if (isLoading) return <p className="text-[11.5px] text-text-muted py-2">{t("common.loading")}</p>;
  if (!data || data.length === 0)
    return <p className="text-[11.5px] text-text-muted py-2">{t("accountsPanel.historyEmpty")}</p>;

  return (
    <div className="max-h-48 overflow-y-auto space-y-1">
      {data.map((row) => (
        <div
          key={row.id}
          className="grid grid-cols-[1fr_auto_auto] gap-2 items-center text-[11.5px] py-1 border-b border-border-soft last:border-0"
        >
          <span className="text-text-muted">
            {/* The installation's day: the stamp is naive UTC (#1973). */}
            {row.created_at ? formatDate(instantIsoDate(new Date(utcStamp(row.created_at)))) : "—"}
          </span>
          {/* A list row, but both columns are committed balance corrections the owner typed
            to the cent — so exact, not "row", and one notation across the row. */}
          <span
            className={cn("font-mono tabular", row.delta >= 0 ? "text-income" : "text-expense")}
          >
            {row.delta >= 0 ? "+" : ""}
            {formatEur(row.delta, "exact", currency)}
          </span>
          <span className="font-mono tabular text-text-secondary">
            {formatEur(row.new_balance, "exact", currency)}
          </span>
        </div>
      ))}
    </div>
  );
}

/* THE GOAL LINE IS THE SERVER'S, as on the Savings goals card (#1850): the goal is kept in the
   base and the balance in the account's own currency, so only the server sets one against the
   other. A balance it could not convert is the dash; an answer on its way or failed says so. */
function GoalProgress({ account }: { account: AccountRead }) {
  const t = useT();
  const { data, isLoading, isFetching, isError } = useSavingsGoals();
  const goal = data?.find((row) => row.account_id === account.id);
  if (!goal && (isLoading || isFetching))
    return <span className="text-[10.5px] text-text-muted">{t("common.loading")}</span>;
  if (!goal && isError)
    return <span className="text-[10.5px] text-text-muted">{t("common.loadErrorBody")}</span>;
  const pct = goal?.progress == null ? null : Math.min(100, Math.round(goal.progress * 100));
  return (
    <>
      <div className="h-[5px] flex-1 overflow-hidden rounded-full bg-bg-elevated">
        {pct != null && (
          <div
            className={cn(
              "h-full rounded-full transition-[width,background-color]",
              pct >= 100 ? "bg-income" : "bg-brand",
            )}
            style={{ width: `${pct}%` }}
          />
        )}
      </div>
      <span className="whitespace-nowrap text-[10.5px] tabular text-text-muted">
        {t("settings.manualAccounts.progressOf", {
          current: formatEur(goal?.current_balance, "row", goal?.base_currency),
          goal: formatEur(goal?.goal ?? account.savings_goal, "row", goal?.base_currency),
        })}
      </span>
    </>
  );
}

// ── Account card ────────────────────────────────────────────────────────────

export function AccountCard({ account }: { account: AccountRead }) {
  const t = useT();
  const { mutate: updateAccount, isPending: isUpdating } = useUpdateAccount();
  const { mutate: deleteAccount, isPending } = useDeleteAccount();
  const confirm = useConfirm();
  const showUndo = useUndoToast();
  /* A DELETE THE SERVER REFUSES SAYS SO (#2757): the dialog has closed by the time it answers, and
     a refusal rendered nothing. The bar says why — a hand-kept loan that putting a merged copy back
     would take above zero — or the sentence the phone's row says (#471). */
  const onDeleteError = (fallback: string) => (error: unknown) =>
    showUndo({ message: isLoanInCredit(error) ? t("txnDetail.deleteRowLoanRefused") : fallback });
  /* The handle the accounts panel gives this card (#1078, F40); `null` anywhere else. */
  const handle = useDragHandle();
  // A button when it moves the card, a div when it does not: the same 34px tile either way.
  const Tile = (handle ? "button" : "div") as "button";
  const [showDetails, setShowDetails] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  /* THE NAME IS THE BUTTON, and that is her "één manier". There were two ways to rename an
     account — a pencil in the head and an always-present "Naam bewerken" field in the panel
     below — and two ways to one thing is how they drift apart. The pencil stays as the SIGN that
     the name can be pressed; what it opens is the field in place of the name, not a second one
     somewhere else. The same argument then applies to the manual balance, which stood in the head
     as an answer AND in the panel as a field: one place, the answer position. */
  const [editingName, setEditingName] = useState(false);
  const [editingBalance, setEditingBalance] = useState(false);
  const [asOfInput, setAsOfInput] = useState(todayIso());
  const [closeOn, setCloseOn] = useState(todayIso());
  /* Keyboard focus on the card's own control, as STATE rather than `peer-focus-visible:`: that
     variant compiles to a SIBLING combinator, and the glyphs it switches live one level down inside
     the tile. `matches(":focus-visible")` asks the browser the same question, so a pointer press
     still gets no chevron. */
  const [nameInput, setNameInput] = useState(account.name);
  const [balanceInput, setBalanceInput] = useState(
    formatBalanceInput(account.balance, account.currency),
  );
  const [thresholdInput, setThresholdInput] = useState(
    formatNumberInput(account.low_balance_threshold),
  );
  /* REFUSED OUT LOUD — her answer B1 of 24 September 2026: *"Een bedrag dat stil wordt genegeerd,
     leest als opgeslagen, en dat is erger dan een fout."* The threshold dropped an unreadable figure
     and left the text standing as if saved; the balance reverted it without a word. */
  const [thresholdRefused, setThresholdRefused] = useState<string | null>(null);
  const [balanceRefused, setBalanceRefused] = useState<string | null>(null);
  const thresholdRefusalId = `${account.id}-threshold-refused`;
  const balanceRefusalId = `${account.id}-balance-refused`;
  const [reconcileOpen, setReconcileOpen] = useState(false);
  const [settlementOpen, setSettlementOpen] = useState(false);
  /* THE THREE FIELDS THAT LIVED ONLY IN SETTINGS. An account was editable in two places with
     different powers: the kind and the savings goal existed there and not here, the alert
     threshold and the own-account switch here and not there, and the balance in both — through
     two different parsers, one of which still carries the #412 defect the other fixed. Two
     copies of one field is how one of them gets repaired alone. They arrive here because this
     is the card the reader opens; settings keeps the bank connection and nothing else. */
  const {
    data: reconcileData,
    isLoading: reconcileLoading,
    error: reconcileError,
  } = useReconcile(account.id, reconcileOpen && !account.is_manual);

  const isManualSavings =
    account.is_manual && (account.manual_account_kind ?? "savings") === "savings";

  const hasGoal = Boolean(account.savings_goal && account.savings_goal > 0);

  /* THE APP'S PERIOD, NOT ONE OF ITS OWN (#1078, F6). Her answer of 20 September 2026: the line
     follows the app's period picker, and the fixed ninety days go. This card opens over a screen,
     so it reads the period that screen's picker shows; a screen with no picker gives this month so
     far, which is what the board opens on. The route counts back from today, so the days after a
     past period's end are dropped here, and the lowest and highest below come off the same days
     the line draws. */
  const screenPeriod = useScreenPeriod();
  const {
    days: trendDays,
    from: trendFrom,
    to: trendTo,
    label: trendLabel,
  } = trendWindow(screenPeriod, todayIso());
  const { data: trendSent } = useBalanceTrend(account.id, true, trendDays);
  const trend = useMemo(
    () =>
      trendSent?.filter(
        (point) => (trendFrom === null || point.date >= trendFrom) && point.date <= trendTo,
      ),
    [trendSent, trendFrom, trendTo],
  );

  /* THE SAME MONEY COUNTED TWICE (#550 instance 2, #440).
     A STATE, NEVER AN AMOUNT. Cash sits on a hand-kept broker account, the purchase never reached
     Balance, and the `Investment` row adds the same money again — so net worth counts it twice for
     as long as it is left that way, and nothing checks. The condition is exactly that state: this
     account is a manual broker, it holds a balance, and holdings exist. No threshold: a euro bound
     would also fire on every legitimate large balance, and a caveat that cries too often is one
     nobody reads — which loses the honesty it was built to add.
     The query is shared by key across every card on the panel, so this costs one request. */
  const { data: allInvestments } = useInvestments();
  /* `Number.isFinite` FIRST, and this is not belt-and-braces: `measuredBalance` returns NaN for a
     balance nobody ever stated (`balance_source: "absent"` — the column holds a placeholder, not a
     figure), and `NaN !== 0` is TRUE. Reading it as "there is cash here" fired the caveat on an
     account with no measured money in it at all. */
  const brokerCash = measuredBalance(account);
  const cashMayBeCountedTwice =
    account.is_manual &&
    movesWithoutTransaction(account.manual_account_kind) &&
    Number.isFinite(brokerCash) &&
    brokerCash !== 0 &&
    (allInvestments ?? []).some((inv) => inv.is_active);
  const trendSeries = (trend ?? []).map((p) => p.balance);
  const trendPoints = (trend ?? []).map((p) => ({ date: p.date, value: p.balance }));
  /* THE ENTERED STANDS, for a value that moves without a transaction (#416, her drawing
     `Balance - standen in beweging.dc.html`, ref nr. 21). The daily snapshots of a manual
     account are flat between edits — the days in between were never measured, so a line would
     invent them. Collapsing consecutive equal values leaves exactly the recorded observations:
     points where someone looked, gaps that stay gaps. */
  const stands = useMemo(() => {
    const rows = trend ?? [];
    const out: { date: string; balance: number }[] = [];
    for (const row of rows) {
      if (!out.length || row.balance !== out[out.length - 1]!.balance) {
        out.push({ date: row.date, balance: row.balance });
      }
    }
    return out;
  }, [trend]);
  const trendRange =
    trendSeries.length >= 2
      ? t("accountsPanel.trendLowHigh", {
          low: formatEur(Math.min(...trendSeries), "row", account.currency),
          high: formatEur(Math.max(...trendSeries), "row", account.currency),
        })
      : null;

  useEffect(() => {
    if (!editingName) setNameInput(account.name);
  }, [account.name, editingName]);

  useEffect(() => {
    if (!editingBalance) setBalanceInput(formatBalanceInput(account.balance, account.currency));
  }, [account.balance, account.currency, editingBalance]);

  // TODAY EVERY TIME THE FIELD OPENS, not the day stored on the account (#634). Restating is a
  // NEW measurement — the stored day says when the previous one was taken, and offering it back
  // would invite re-confirming a figure as of a day that has already passed.
  useEffect(() => {
    if (editingBalance) setAsOfInput(todayIso());
  }, [editingBalance]);

  const toggleOwnAccount = (next: boolean) => {
    updateAccount({ id: account.id, body: { is_own_account: next } });
  };

  /* CLOSED, OR LEFT OUT (#1078, F21 and F41), her answer of 20 September 2026: one place to tidy
     an account up. Either keeps the row here and takes its balance out of every total; a closed
     one still counts up to its closing day, so the close asks for that day and says so. */
  const closed = Boolean(account.closed_on);
  const leftOut = account.counts_in === false;
  async function askClose() {
    const ok = await confirm({
      title: t("accountsPanel.closeTitle", { name: account.name }),
      message: t("accountsPanel.closeWhat", { when: formatDate(closeOn) }),
      confirmLabel: t("accountsPanel.closeConfirm"),
    });
    if (ok) updateAccount({ id: account.id, body: { closed_on: closeOn } });
  }

  function saveName() {
    setEditingName(false);
    const trimmed = nameInput.trim();
    if (!trimmed) {
      setNameInput(account.name);
      return;
    }
    if (trimmed !== account.name) {
      updateAccount({ id: account.id, body: { name: trimmed } });
    }
  }

  function saveManualBalance() {
    const parsed = parseBalanceInput(balanceInput);
    // Unreadable: the field stays open with what was typed, and says why (her answer B1).
    if (account.is_manual && balanceInput.trim() !== "" && parsed === null) {
      setBalanceRefused("common.amountUnreadable");
      return;
    }
    // A positive figure on a loan is refused, as on the create form and in the API (#1332) — and
    // says so, with the field kept open: the owner, 24 September 2026, "nooit stil weigeren".
    if (account.is_manual && kindValue === "debt" && parsed !== null && parsed > 0.005) {
      setBalanceRefused("common.loanPositive");
      return;
    }
    setEditingBalance(false);
    if (!account.is_manual) return;
    if (parsed === null) {
      setBalanceInput(formatBalanceInput(account.balance, account.currency));
      return;
    }
    // THE WAY OUT OF `absent` (#412). An unmeasured account's stored figure IS `0.0`, so a typed
    // `0` would match it, send nothing and stay withheld with no exit; stating it is the change.
    // A NEW DAY IS A STATEMENT TOO (#626, #2047): the same number on another day is a measurement,
    // while an untouched confirm on the day already stored stays a no-op.
    const neverMeasured = account.balance_source === "absent";
    if (
      neverMeasured ||
      Math.abs(parsed - account.balance) > 0.0001 ||
      asOfInput !== account.balance_as_of
    ) {
      updateAccount({ id: account.id, body: { balance: parsed, balance_as_of: asOfInput } });
    }
  }

  function saveThreshold() {
    const raw = thresholdInput.trim();
    const val = raw === "" ? null : parseMoney(raw, getActiveBcp47());
    if (raw !== "" && val === null) {
      setThresholdRefused("common.amountUnreadable");
      return;
    }
    if (val !== null && val < 0) {
      setThresholdRefused("common.thresholdNegative");
      return;
    }
    updateAccount({ id: account.id, body: { low_balance_threshold: val } });
  }

  /* THE KIND, WHICH THIS CARD COULD READ IN SIX PLACES AND WRITE IN NONE. It decides whether the
     balance is a debt, whether the account needs a settlement account, and whether it moves
     without a transaction — so the one surface that shows all of that could not change the thing
     it turns on. Same `KindPicker` the create form uses: one control, not a second design. */
  const kindValue: AccountKind = account.manual_account_kind ?? "checking";

  // A RETYPE TO A CARD ASKS which payment settles it (#413, #2048), once the kind is saved and
  // only while none is recorded: the backend keeps an IBAN across a retype.
  function saveKind(next: AccountKind) {
    if (next === kindValue) return;
    updateAccount(
      { id: account.id, body: { manual_account_kind: next } },
      {
        onSuccess: () => {
          if (next === "card" && !account.settlement_iban) setSettlementOpen(true);
        },
      },
    );
  }

  /* R14 in the direction that ADDS friction. This is the most destructive action in the app — a
     manual account is hard-deleted and every transaction on it cascades away — and it used to ask
     with a bare "Yes / No" carrying no sentence and no number. The rule keeps a dialog exactly
     where a rollback cannot exist, "met het aantal in de vraag", and this is that case.
     The count is fetched on click rather than kept on the row: it is needed once, in the one
     second before the question. A count that cannot be fetched never blocks the action — the
     question is then asked without the number. */
  /* Hiding a manual account keeps everything and is undone under Hidden accounts; the question
     says so, with the count, the same way the bank-account dialog does (#579). */
  async function askHideManual() {
    let count: number | null = null;
    try {
      count = await rowsOnAccount(account.id);
    } catch {
      count = null;
    }
    const ok = await confirm({
      title: t("accountsPanel.hideTitle", { name: account.name }),
      message: count
        ? t("accountsPanel.hideManualKeeps", { count })
        : t("accountsPanel.hideManualKeepsNone"),
      confirmLabel: t("accountsPanel.hideConfirm"),
    });
    if (ok) updateAccount({ id: account.id, body: { hidden_by_user: true } });
  }

  async function askDelete() {
    let count: number | null = null;
    try {
      count = await rowsOnAccount(account.id);
    } catch {
      count = null;
    }
    /* B1 AND B2 ARE TWO DIALOGS, and this asked B1's question under B2's title. Deleting a
       MANUAL account is a hard delete: the row and its transactions cascade away and nothing
       brings them back. Unlinking a BANK account is a soft delete — `is_active = False`, the
       transactions stay, and it can be undone. The dialog said "4.288 transacties gaan mee. Dit
       kun je niet terugdraaien" over that second case: a red line, a toll and an irreversibility,
       none of them true, and the title said "Account ontkoppelen" over B1's sentence. Her B2 in
       her own words: access goes, the data stays, so there is no danger line — and the count
       comes off the button, because a count is there to say what you LOSE. */
    if (!account.is_manual) {
      const ok = await confirm({
        title: t("accountsPanel.hideTitle", { name: account.name }),
        message: count ? t("accountsPanel.hideKeeps", { count }) : t("accountsPanel.hideKeepsNone"),
        confirmLabel: t("accountsPanel.hideConfirm"),
      });
      if (ok)
        deleteAccount(
          { id: account.id, force: true },
          { onError: onDeleteError(t("common.actionFailed")) },
        );
      return;
    }

    const action = t("accountsPanel.deleteAccount");
    const ok = await confirm({
      title: action,
      /* HER B1, and the split is the point. The neutral sentence says WHICH account, the red line
         says WHAT IT COSTS — one merged sentence carried both and could therefore only be
         all-neutral or all-red. The count appears twice on purpose: as a fact in the red line and
         as a consequence on the button, and the fact is the bold half. */
      detail: t("accountsPanel.deleteAccountWhat", { name: account.name }),
      message:
        count && count > 0 ? (
          <>
            <b className="font-semibold">{t("accountsPanel.deleteAccountToll", { count })}</b>{" "}
            {t("common.cannotBeUndone")}
          </>
        ) : (
          t("common.cannotBeUndone")
        ),
      /* THE BUTTON CARRIES THE HANDLING AND THE COUNT, and when it carries a count the NOUN comes
         off it: "Verwijderen · 4.288 transacties". The title already says what is being deleted,
         and that repetition cost about fifty pixels at the edge of a 420 dialog. */
      confirmLabel:
        count && count > 0
          ? t("accountsPanel.actionWithCount", { action: t("common.delete"), count })
          : action,
      tone: "danger",
    });
    if (ok)
      deleteAccount(
        { id: account.id, force: true },
        { onError: onDeleteError(t("settings.manualAccounts.deleteFailed")) },
      );
  }

  /* "ACTIEF" SAID NOTHING — every account is active — and her replacement is the question behind
     it: when was this last brought up to date. Her line reads "bijgewerkt 09:14", so the time is
     what it shows on the day itself and the date on any other day; a bare time on a five-day-old
     sync would be a lie of omission. Never synced says the word rather than a dash (the dash is
     already the not-a-number on this screen).

     A MANUAL ACCOUNT ANSWERS THE SAME QUESTION HERE, and it may not answer a different one: its
     TYPE in this slot took 216px against her line's 134, cutting the IBAN beside it, whose last
     four characters are the ones you compare. The tile draws the type; the line under says it. */
  /* Linked accounts: a sync that stopped coming. Manual accounts are as current as the last
     touch — EXCEPT where the value moves without a transaction (#416): a broker's cash stand is
     a claim whose age matters, so its stamp gets the second reading from lib/freshness. The gate
     is the PROPERTY, not the kind, so a future self-moving kind inherits it without a new rule
     here — and nothing changes for savings, checking or the card, which is the designer's own
     test of her ruling. */
  const valueStale =
    Boolean(account.is_manual) &&
    movesWithoutTransaction(account.manual_account_kind) &&
    valueAge(account.updated_at).stale;
  /* A FIGURE OLDER THAN THE SYNC (#1399). A bank can deliver the transactions and refuse the
     balance; the sync then keeps the last stated figure with its own `balance_as_of` while
     `last_synced` moves on. The note that says why lives in the server's memory and is gone after
     a restart; these two dates are not, so the card still says how old the figure is. A figure
     the transaction feed rescued is stamped today, and an unmeasured one has no date to age. */
  // `last_synced` is naive UTC (the column has no zone and the schema adds none): read it as UTC,
  // or a browser takes it for local time and the day of the sync is the UTC day.
  const syncedIso = account.last_synced ? utcStamp(account.last_synced) : account.last_synced;
  const balanceBehind =
    !account.is_manual &&
    account.balance_as_of != null &&
    syncedIso != null &&
    account.balance_as_of < instantIsoDate(new Date(syncedIso));
  // A closed account is synced no more, so it is never behind (#1078).
  const stale =
    !closed &&
    ((!account.is_manual && syncAge(account.last_synced).behind) || valueStale || balanceBehind);

  /* WHAT THE LAST SYNC SAID ABOUT THIS ACCOUNT (#716). The server reports per account what went
     wrong — `SyncStatus.account_errors`, keyed by the id this row keeps — and until now no screen
     could name it: a bank whose link lapsed sat under "updated 3 days ago" while the rest of the
     board refreshed. One shared query (react-query dedupes the key), read only for a linked
     account: a hand-kept one has no sync to fail. The kind decides the sentence; the provider's
     own words follow under the head, in the muted mono every other quotation from elsewhere uses. */
  const { data: syncStatus } = useSyncStatus();
  const failure =
    account.is_manual || closed ? null : syncFailure(syncStatus?.account_errors?.[account.id]);
  /* A CURRENCY WITH NO RATE (#2130, her B9c of 5 October 2026): a transfer in it is marked and
     leaves a hand-kept balance as stated, so the card says so under the balance. The panel's own
     summary query, shared. Never on a card: the transfer pass leaves a card's balance alone. ONLY
     WHERE THE ECB NEVER QUOTES IT, the pass's own rule (#2150): the base currencies are the ECB's
     quotes and the euro, and a quoted rate not here yet makes the transfer wait, then move.
     THE ROW'S CURRENCY COUNTS AS MUCH AS THE POT'S (#2169): the pass leaves the pot when either is
     unquoted, so a dollar pot names the dirham an account on the board is held in, a line each —
     unless its own line stands, which already says it of every other currency. */
  const { data: summary } = useAccountsSummary();
  const { data: regionOptions } = useRegionOptions();
  const noRateCodes =
    Boolean(account.is_manual) &&
    account.manual_account_kind !== "card" &&
    regionOptions !== undefined
      ? (summary?.unconvertible_currencies ?? []).filter(
          (code) => !regionOptions.base_currencies.includes(code.toUpperCase()),
        )
      : [];
  const noRate = noRateCodes.includes(account.currency);
  const noRateFrom = noRate ? [] : noRateCodes.filter((code) => code !== account.currency);
  /* A FIGURE THE BANK DID NOT RENEW (#1399) — her answer C9 of 25 September 2026. The line says
     only the day of the figure, "saldo van 10 sep.", where "updated" stood: from the sync's note
     while the server holds it, from the two dates after a restart. Why goes in the line's tooltip,
     and her sentence says "today", so it stands only on the day of the sync that brought none. */
  const balanceOf = failure
    ? failure.kind === "balance_unavailable" && Boolean(account.balance_as_of)
    : balanceBehind;
  const balanceWhy =
    balanceOf && syncedIso != null && instantIsoDate(new Date(syncedIso)) === todayIso()
      ? t("accountsPanel.balanceNotSentToday")
      : undefined;

  const updatedLabel = (() => {
    if (account.closed_on)
      return t("accountsPanel.closedOn", { when: formatDate(account.closed_on) });
    // This line replaces "updated", so it is the only place on the card the figure's age can go.
    if (balanceOf)
      return t("accountsPanel.balanceDated", { when: formatDate(account.balance_as_of) });
    if (failure) return t(SYNC_FAILURE_SENTENCE[failure.kind]);
    const stamp = account.is_manual ? account.updated_at : account.last_synced;
    if (!stamp) return t("accountsPanel.neverSynced");
    /* THE READER'S DAY, NOT THE UTC ONE (#1534). Both stamps arrive naive UTC: their first ten
       characters are the UTC day, yesterday in Amsterdam between midnight and 02:00, and
       `new Date` on the bare string takes it for local time. Read as UTC, then dated off the
       installation's clock (#1799); every branch below says this one day. */
    const moment = new Date(utcStamp(stamp));
    const day = instantIsoDate(moment);
    // An ageing claim is not "updated": "bijgewerkt" is an action of ours, "stand van" is a
    // date on a claim — her exact wording, and the only textual change staleness makes.
    if (valueStale) {
      return t("accountsPanel.valueAsOf", { when: formatDate(day) });
    }
    // A FIGURE THE TRANSFER PASS MOVED IS NOT ONE THE READER UPDATED (#1185). "bijgewerkt" is an
    // action of the reader's; the one-sided pass writes `balance_source: "transfers"` when a
    // transfer to or from a linked account shifted this stand, and six shifted savings balances
    // under "updated today" read as "the sync broke my savings accounts". The line under the
    // card says what the pass cannot see.
    if (account.is_manual && account.balance_source === "transfers") {
      return t("accountsPanel.movedByTransfer", { when: formatDate(day) });
    }
    const when = day === todayIso() ? formatTimeOfDay(moment) : formatDate(day);
    return t("accountsPanel.updatedAt", { when });
  })();

  return (
    /* Her D3 card: --r, 18 above / 20 at the sides / 16 below. Ours sat at 13/12 all round,
      which is tighter than any other card in the product and made the row read as a list item
      rather than as a card that opens. Her blocks stand 14 apart. */
    <div className="group rounded-card border border-border-card bg-[color:rgb(var(--c-card-bg))] px-[20px] pb-[16px] pt-[18px] transition-colors hover:border-border-strong hover:bg-bg-tint/40">
      <div className="relative flex items-start gap-[11px]">
        {/* THE CARD'S OWN CONTROL, and it takes no width. Her D3 never draws what opens the card; the
          pencil inside the name means rename, and a chevron in the row costs the head width its IBAN
          needs. So the control lies UNDER the head: a real button filling the row, with the name, the
          balance and the tile stacked above it. One tab stop, no nesting, no pixels. */}
        {/* AND A CLICK ANYWHERE ON THE HEAD REACHES IT (the owner, 27 September 2026). The two
          columns stood on top of it edge to edge, so only a sliver beside the tile opened the card,
          while the whole card lit up on hover as if all of it did. The button now reaches out over
          the card's own padding at the top and the sides, and the columns let a click through
          everywhere except on a control of their own: the name renames, the balance edits, the
          grip moves the card, and every other point of the head opens it. */}
        <button
          onClick={() => setShowDetails((v) => !v)}
          aria-expanded={showDetails}
          aria-label={t("accountsPanel.accountSettings")}
          className="absolute -left-[20px] -right-[20px] -top-[18px] bottom-0 cursor-pointer rounded-t-card"
        />
        {/* HER D3 ROW TILE: 34 square at --r2 (9px) on --card2, with a 16px mark. A tile is a
          MARK HOLDER and not a control — her words, and the reason this no longer swaps to a
          chevron on hover: a control that happens to be square and filled is not a tile. It
          carries our own glyph, so it keeps the --card2 ground; only a tile carrying a bank's
          own logo goes white (A13, D4). */}
        {/* AND IN THE ACCOUNTS PANEL IT IS ALSO THE GRIP (#1078, F40), her answer of 20 September
          2026: a grip on the left of every row of that list, the way the tile works on a card on
          the board (her A5), with the same cross-fade to the six dots. The panel provides the
          handle; anywhere else this reads `null` and the tile is the mark it was. It opens nothing:
          the rest of the row still opens the card. */}
        <Tile
          {...(handle?.props ?? {})}
          aria-label={handle?.label}
          className={cn(
            "relative grid h-[34px] w-[34px] flex-shrink-0 place-items-center rounded-pill bg-bg-elevated text-text-secondary",
            handle ? "cursor-grab touch-none active:cursor-grabbing" : "pointer-events-none",
          )}
        >
          {isManualSavings ? (
            <PiggyBank
              size={16}
              strokeWidth={stroke16(1.3)}
              className={cn(handle && "tile-ico transition-opacity duration-[var(--t-vinger)]")}
            />
          ) : (
            <Landmark
              size={16}
              strokeWidth={stroke16(1.3)}
              className={cn(handle && "tile-ico transition-opacity duration-[var(--t-vinger)]")}
            />
          )}
          {handle && (
            <GripVertical
              size={16}
              strokeWidth={stroke16(1.3)}
              aria-hidden
              className="tile-greep absolute transition-opacity duration-[var(--t-vinger)]"
            />
          )}
        </Tile>

        {/* `flex-auto`, NOT `flex-1`: a basis of 0 left this column only what the balance column
          did not claim, and that column claims its caption's full width — "VERSCHOVEN DOOR
          OVERBOEKING 24 SEP" left a manual account "P.." for a name and "NL91 AB…" for an IBAN
          (the owner's screenshot, 27 September 2026). At its own width the name comes first, and
          the column beside it gives way (`shrink-[99]`) by wrapping its caption. */}
        <div className="pointer-events-none relative flex min-w-0 flex-auto flex-col gap-[2px] [&_button]:pointer-events-auto [&_input]:pointer-events-auto">
          {editingName ? (
            <div className="flex items-center gap-[7px]">
              <input
                autoFocus
                value={nameInput}
                onChange={(e) => setNameInput(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") saveName();
                  if (e.key === "Escape") {
                    setNameInput(account.name);
                    setEditingName(false);
                  }
                }}
                aria-label={t("accountsPanel.editName")}
                className="min-w-0 flex-1 rounded-[8px] border border-text-muted bg-bg-elevated px-[10px] py-[6px] font-serif text-[17px] text-text-primary"
              />
              <button
                onClick={saveName}
                disabled={isUpdating}
                title={t("accountsPanel.saveName")}
                aria-label={t("accountsPanel.saveName")}
                /* ROUND, her word for it: `rounded-pill` is 9px in this codebase (tailwind
                  `pill: "9px"`), and a 28x28 square with 9px corners is a rounded square. The
                  circle is `rounded-round`. */
                className="grid h-[28px] w-[28px] flex-none place-items-center rounded-round bg-[color:rgb(var(--pill-bg))] text-[color:rgb(var(--pill-ink))] disabled:opacity-[var(--disabled-opacity)]"
              >
                <Check size={12} strokeWidth={2.2} />
              </button>
            </div>
          ) : (
            <div className="flex min-w-0 items-center gap-[6px]">
              {/* THE SIGN THAT IT OPENS STANDS BY THE NAME, AND ALWAYS (her rule: a chevron belongs
                beside the thing that opens, and is there the whole time or is not a sign). LEFT OF
                THE NAME, not in the head row, so it costs the name's truncation rather than the
                IBAN's last four characters. `pointer-events-none` so a click on it falls through to
                the button filling the card; inside the rename button it would rename instead. */}
              <ChevronDown
                size={14}
                strokeWidth={stroke16(1.3)}
                aria-hidden
                className={cn(
                  "pointer-events-none flex-none text-text-muted transition-transform duration-[var(--t-kaart)]",
                  showDetails && "rotate-180",
                )}
              />
              <button
                onClick={() => setEditingName(true)}
                title={t("accountsPanel.editName")}
                className="flex min-w-0 items-center gap-[7px] text-left"
              >
                {/* HER NAME: the serif at 17, medium, tracked in. Ours set it in the sans at 13 in
                semibold — the weight was doing the work the face is supposed to do, which reads as
                emphasis rather than as the account's name. */}
                {/* `leading-[normal]`, the v4 ruling: the face sets the line, as in her file. Without
                it both this span and the IBAN inherit preflight's `line-height:1.5`, while the
                amount on the right runs on 1/normal, and two top-aligned columns drift apart. */}
                <span className="truncate font-serif text-[17px] font-medium leading-[normal] tracking-[-0.01em] text-text-primary">
                  {account.name}
                </span>
                <Pencil size={12} className="flex-none text-text-muted" />
              </button>
            </div>
          )}
          <span className="truncate font-mono text-[11.5px] leading-[normal] text-text-muted">
            {groupIban(account.iban)}
          </span>
          {leftOut && (
            <span className="truncate text-[11.5px] leading-[normal] text-text-muted">
              {t("accountsPanel.leftOutLine")}
            </span>
          )}
        </div>

        {/* THE NAME OUTRANKS THE CAPTION: what gives way must be the least load-bearing thing, and
          between an account's name and the note saying when it was last read, the name is the
          identity. The BALANCE still never shrinks (R8: an amount that truncates is an amount you
          cannot read); only the line under it may. */}
        {/* AND IT GIVES WAY FIRST, which `min-w-0` alone does not do: flexbox then shrinks both
          columns in proportion to their size, so the name still lost 17px of the 164 it needed.
          A shrink priority instead of a width — no number to guess, and it holds at any panel
          width and in any language. */}
        {/* NO `min-w-0` here: the column may shrink to its own min-content (the balance, which
          never breaks, and the caption's longest word) and no further, so it never runs under the
          name. */}
        <div className="pointer-events-none relative flex shrink-[99] flex-col items-end gap-[4px] [&_a]:pointer-events-auto [&_button]:pointer-events-auto [&_input]:pointer-events-auto">
          {/* THE BALANCE IS THE ANSWER POSITION, and it is the only one. It stood here AND again
            in the panel below as "Huidig saldo" — twice, and on a manual account the second one
            was the editable copy. So the editing happens HERE, the way the name does: press the
            figure, it becomes the field. Her serif at 19; ours was at 17, which is her NAME size
            one row over. */}
          {account.is_manual && editingBalance ? (
            <div className="flex items-center gap-[7px]">
              <input
                autoFocus
                value={balanceInput}
                onChange={(e) => {
                  setBalanceInput(e.target.value);
                  setBalanceRefused(null);
                }}
                onKeyDown={(e) => {
                  if (e.key === "Enter") saveManualBalance();
                  if (e.key === "Escape") {
                    setBalanceInput(formatBalanceInput(account.balance, account.currency));
                    setBalanceRefused(null);
                    setEditingBalance(false);
                  }
                }}
                inputMode="decimal"
                aria-label={t("accountsPanel.editBalance", { name: account.name })}
                aria-invalid={balanceRefused ? true : undefined}
                aria-describedby={balanceRefused ? balanceRefusalId : undefined}
                className={cn(
                  "num w-[120px] rounded-[8px] border border-text-muted bg-bg-elevated px-[10px] py-[6px] text-right font-serif text-[17px] tabular text-text-primary",
                  balanceRefused && REFUSED_RING,
                )}
              />
              {/* NEVER ON A CARD, the same rule the create form follows (#594): the transfer pass
                leaves a card's balance alone, so a date there reads a mechanism that never runs. */}
              {account.manual_account_kind !== "card" && (
                <span className="w-[132px] flex-none">
                  <DateInput
                    value={asOfInput}
                    onChange={setAsOfInput}
                    max={todayIso()}
                    aria-label={t("accountsPanel.balanceAsOf")}
                  />
                </span>
              )}
              <button
                onClick={saveManualBalance}
                disabled={isUpdating}
                title={t("accountsPanel.saveBalance")}
                aria-label={t("accountsPanel.saveBalance")}
                /* ROUND, her word for it: `rounded-pill` is 9px in this codebase (tailwind
                  `pill: "9px"`), and a 28x28 square with 9px corners is a rounded square. The
                  circle is `rounded-round`. */
                className="grid h-[28px] w-[28px] flex-none place-items-center rounded-round bg-[color:rgb(var(--pill-bg))] text-[color:rgb(var(--pill-ink))] disabled:opacity-[var(--disabled-opacity)]"
              >
                <Check size={12} strokeWidth={2.2} />
              </button>
            </div>
          ) : account.is_manual ? (
            /* 30, HER 2c OF 12 SEPTEMBER — `--fs-antwoord`, and the reason is in the card's own
              name: *"een account-card heeft één rekening als onderwerp, en het saldo is dan het
              antwoord van die kaart, geen rij in een lijst."* 23 is the KPI rung, for the four
              readings that sit four to a row; this figure is alone on its card.
              NOT 40: *"40 is er één per scherm en die is op Rapporten al vergeven"* — one hero per
              screen, and this is not it. The ruling followed our own measurement, which corrected
              hers: she had assumed these sat at 19. */
            <button
              onClick={() => setEditingBalance(true)}
              title={t("accountsPanel.adjustBalance")}
              className={cn(
                "num whitespace-nowrap font-serif text-[30px] leading-none tabular [font-weight:var(--num-weight)]",
                closed || leftOut ? "text-text-muted" : "text-text-primary",
              )}
            >
              {formatEur(measuredBalance(account), "exact", account.currency)}
            </button>
          ) : (
            /* The synced twin of the button above, and the same rung for the same reason: the two
              differ only in whether a reader may type into them. */
            <span
              className={cn(
                "num whitespace-nowrap font-serif text-[30px] leading-none tabular [font-weight:var(--num-weight)]",
                closed || leftOut ? "text-text-muted" : "text-text-primary",
              )}
            >
              {formatEur(measuredBalance(account), "exact", account.currency)}
            </span>
          )}
          {account.is_manual && editingBalance && balanceRefused && (
            <FieldRefusal id={balanceRefusalId}>{t(balanceRefused)}</FieldRefusal>
          )}
          {noRate && (
            <span className="block text-right text-[11.5px] leading-[1.4] text-text-secondary">
              {t("accountsPanel.noRateLine", { currency: account.currency })}
            </span>
          )}
          {noRateFrom.map((code) => (
            <span
              key={code}
              className="block text-right text-[11.5px] leading-[1.4] text-text-secondary"
            >
              {t("accountsPanel.noRateFromLine", { currency: code })}
            </span>
          ))}

          {/* The settlement line used to stand HERE, inside this column, and #601 is what that cost.
            It has moved to its own row below the header — see the block after this one closes. */}

          {/* THE MARK FOLLOWS THE NUMBER, and it did not: the dot was green whenever a sync had
            ever happened, so a two-month-old account said "fresh" in one screen while the bank
            table said "64 dgn terug" about the same row. Both now read `lib/freshness`, and when
            a linked account is behind, this line carries the SAME triangle in the same ink the
            table uses — one fact, one appearance. A manual account is never behind: nothing
            syncs it, so its stamp is only a record of the last edit. */}
          {/* IT WRAPS, right-aligned under the balance, instead of truncating: the column gives way
            to the name, and a caption cut to "VERSCHOVEN DOOR OVE…" would say nothing. A block
            with its mark INLINE, so the dot stays against the first word when the line breaks
            (as a flex row it stood at the far left of a two-line block). */}
          <span
            className={cn("label-micro block text-right", (stale || failure) && "text-warn")}
            title={balanceWhy}
          >
            {stale || failure ? (
              <AlertTriangle
                size={9}
                strokeWidth={2}
                aria-hidden
                className="mr-[5px] inline-block align-[-1px]"
              />
            ) : (
              <i
                className={cn(
                  "mr-[5px] inline-block h-[5px] w-[5px] rounded-full align-middle",
                  account.is_manual || account.last_synced ? "bg-income" : "bg-border-strong",
                )}
              />
            )}
            {updatedLabel}
            {/* THE LINE IS THE DOOR — the settlement-line precedent, one row down from it. No
              fourth entry in the head, no button on the tile: the row that says the age is the
              way to fix the age, and the stand it opens is already a button on a manual account.
              10.5px in the muted ink, underlined on hover, exactly the settlement line. */}
            {valueStale && (
              <button
                type="button"
                onClick={() => setEditingBalance(true)}
                className="ml-[5px] text-[10.5px] lowercase text-text-muted underline-offset-2 hover:underline"
              >
                · {t("accountsPanel.updateValue")}
              </button>
            )}
          </span>
        </div>
      </div>

      {failure?.detail && (
        /* The provider's own words, under the sentence — the owner's ruling of 5 September 2026:
          the real error is always shown, and it reads as a quotation from elsewhere. */
        <p
          role="note"
          className="mt-[6px] break-words font-mono text-[10.5px] leading-[1.5] text-text-muted"
        >
          {failure.detail}
        </p>
      )}

      {/* A manual account has no movement to draw: its "trend" is the same figure repeated,
        so the flat line claims data that does not exist — the same class as a clamped net
        worth or an empty heat cell reading as the lowest value. It says so in words instead
        (v3.5 open-punten §1, owner-approved). */}
      {account.is_manual && movesWithoutTransaction(account.manual_account_kind) ? (
        /* POINTS, NOT A LINE — her ruling that lifts the manualNoTrend brake for this kind
          only. The stands are real movement (revaluations), but nobody measured the days
          between two entries, so nothing connects them: not even dotted — a dotted stroke
          already means FUTURE here (Prognose), and a second meaning on one stroke is how such
          things drift. The axis runs to the end of the period — TODAY while it runs (#1078,
          F6) — not to the last stand: the emptiness on the right is the time nobody knows
          anything about, which makes the ageing a measure rather than only a line in the head.
          And no delta since the first stand: broker cash moves by deposits, withdrawals,
          dividend and fees at once — a plus sign would read as return, and return lives on
          Investments with its own denominator. */
        stands.length >= 2 ? (
          <div className="mt-[14px] flex flex-col gap-[5px]">
            {/* A STICK FROM EACH POINT TO THE BASELINE — her ruling of 23 August. The points hung
              loose above a rule, which reads as a chart that broke rather than as five separate
              measurements. A stem plot is the existing shape for exactly this: single readings
              that have a value, with nothing claimed about the space between them. The emptiness
              between the sticks stays empty; that is the truth, not a gap.
              And the axis steps back to `--c-border-strong`, so it is lighter than everything
              standing on it. Still no line between the points — not solid and not dotted; a dotted
              stroke already means FUTURE here, and it would claim we know the course between
              27 May and 19 August, which nobody measured. */}
            <div className="relative h-[44px] text-text-primary">
              <div className="absolute inset-x-0 bottom-0 h-px bg-border-strong" />
              {(() => {
                const first = Date.parse(stands[0]!.date);
                // Now while the period runs, the end of its last day once it is over.
                const end = Math.min(Date.now(), Date.parse(trendTo) + 86_399_999);
                const spanX = Math.max(1, end - first);
                const values = stands.map((stand) => stand.balance);
                const lo = Math.min(...values);
                const hi = Math.max(...values);
                const spanY = hi - lo;
                return stands.map((stand) => {
                  const frac = (Date.parse(stand.date) - first) / spanX;
                  const y = spanY === 0 ? 22 : 38 - ((stand.balance - lo) / spanY) * 32;
                  const left = `calc(6px + ${frac} * (100% - 12px))`;
                  return (
                    <Fragment key={stand.date}>
                      <i
                        aria-hidden
                        /* --c-text-muted, her correction of 24 August: the drawing was right and
                          her prose was the typo. It was built on the prose because that is the
                          instruction document, and put back to her with both values measured. */
                        className="absolute w-[1.1px] -translate-x-1/2 bg-text-muted"
                        style={{ left, top: `${y}px`, bottom: "1px" }}
                      />
                      <i
                        /* 5,2px — her ruling of 24 August. Her drawing had `r="4"` and her prose
                          proposed `r="3.4"`, which read as widths and would have made the point
                          BIGGER than the 6px the app draws; measured and put back to her, she
                          answered `r="2.6"`. Smaller, which is what her reason said all along:
                          with a stem underneath it, the point does not have to do all the work. */
                        className="absolute h-[5.2px] w-[5.2px] -translate-x-1/2 -translate-y-1/2 rounded-full bg-current"
                        style={{ left, top: `${y}px` }}
                      />
                    </Fragment>
                  );
                });
              })()}
            </div>
            <div className="flex items-baseline justify-between gap-[10px] text-[10.5px] text-text-muted">
              {/* The window IS the input here, so the count is the honest thing to say about it. */}
              <span>
                {t("accountsPanel.standsSince", {
                  count: stands.length,
                  date: formatDate(stands[0]!.date),
                })}
              </span>
              {/* Same words, same rounding as the linked line — but these are MEASURED points,
                not extremes of a course; the count beside them is what keeps that readable. */}
              <Emphasised
                className="tabular text-right"
                text={t("accountsPanel.trendLowHigh", {
                  low: formatEur(
                    Math.min(...stands.map((stand) => stand.balance)),
                    "row",
                    account.currency,
                  ),
                  high: formatEur(
                    Math.max(...stands.map((stand) => stand.balance)),
                    "row",
                    account.currency,
                  ),
                })}
                strongClassName="font-semibold text-text-secondary"
              />
            </div>
          </div>
        ) : (
          /* ONE STAND IS NOT A GAP AND NOT A ONE-POINT LINE — an invitation: a promise that the
            block will work, not the announcement that it does not exist. And since the live
            measurement showed six of six manual accounts standing on ONE stand, this is not the
            edge case but the first card anyone sees — so the sentence CARRIES THE DOOR: "werk
            hem bij" opens the same edit state as pressing the stand itself. ONE DOOR PER CARD,
            her rule and the D3 lesson: when the value is already stale, the head line says
            "value as of 12 Jun · update" and owns the door — this stays a plain sentence, never
            a second road to the same place. */
          <p className="mt-[14px] text-[11.5px] text-text-muted">
            {(() => {
              const SLOT = "\u0000";
              // The same day the head line says: `updated_at` is naive UTC (#1534).
              const date = formatDate(
                stands[0]?.date.slice(0, 10) ??
                  instantIsoDate(new Date(utcStamp(account.updated_at))),
              );
              if (valueStale) {
                return t("accountsPanel.singleStand", {
                  date,
                  door: t("accountsPanel.singleStandDoor"),
                });
              }
              const parts = t("accountsPanel.singleStand", { date, door: SLOT }).split(SLOT);
              return (
                <>
                  {parts[0]}
                  <button
                    type="button"
                    onClick={() => setEditingBalance(true)}
                    className="text-text-muted underline decoration-border-strong underline-offset-2 hover:text-text-primary"
                  >
                    {t("accountsPanel.singleStandDoor")}
                  </button>
                  {parts[1]}
                </>
              );
            })()}
          </p>
        )
      ) : account.is_manual ? (
        <p className="mt-[14px] text-[11.5px] text-text-muted">
          {account.balance_source === "transfers"
            ? t("accountsPanel.manualFollowsTransfers")
            : t("accountsPanel.manualNoTrend")}
        </p>
      ) : (
        trendSeries.length >= 2 && (
          <div className="mt-[14px] flex flex-col gap-[5px]">
            {/* HER LINE: 44 high, and in --spark, which is ink3 in both themes — not the accent.
              A trend line is not a thing you can press, and accent is the colour of the things
              you can. Ours drew it in accent at 24, so it read as the loudest object on a card
              whose answer is the balance. */}
            <div className="text-text-muted">
              {/* DATED, not index-spaced (#429). A day with no snapshot was simply absent from
                the array, so the line joined the days either side of it and drew a slope nobody
                measured — the line's one justification is that every intermediate day was
                observed, and over a gap that is exactly as untrue as it is for the flat stretch of
                a manual account. Her ruling: place it on time and let it break. */}
              <Sparkline points={trendPoints} height={44} strokeWidth={1.4} zeroLine />
            </div>
            {/* THE TWO CAPTIONS SIT ON ONE BASELINE, hers: the window on the left, the range on
              the right. An unnamed axis makes the line decoration — 30 days? 12 months? — and a
              line without a scale is a shape, so one says WHEN and the other says WHAT. Both are
              read off the same series the line is drawn from, so they cannot disagree with it.
              In ordinary type, not the micro-label: a tracked, uppercased clause is a sentence
              wearing a label's clothes, and it wrapped on the longest card. */}
            <div className="flex items-baseline justify-between gap-[10px] text-[10.5px] text-text-muted">
              <span>{trendLabel}</span>
              {/* The two FIGURES carry the weight, not the words around them: "laagste **€ 118**
                · hoogste **€ 690**". They are what makes the line readable; "laagste" is only
                which one you are looking at. */}
              {trendRange && (
                <Emphasised
                  className="tabular text-right"
                  text={trendRange}
                  strongClassName="font-semibold text-text-secondary"
                />
              )}
            </div>
          </div>
        )
      )}

      {/* THE SETTLEMENT LINE, ON ITS OWN ROW (#601). It stood in the right-hand column beside the
        balance, where `shrink-[99]` makes that column give way first — a priority calibrated for the
        caption it used to hold ("BIJGEWERKT 12 JUN"), not for a sentence. Measured on a hand-kept
        card: the account's NAME rendered at 0px against 135px of content and the IBAN with it, so the
        row showed an amount and a chevron and no identity at all. Widening the sentence in #606 took
        it from `A.` to nothing.

        Both things have to be readable and they do not fit on one line, so each gets a line: the
        sentence carries a claim about money, and the name is the account's identity. An ellipsis
        would leave the name half-there and the sentence still fighting for width; an icon with a
        tooltip would hide the very sentence #606 made true. The precedent is directly below — the
        #594 clause has stood on its own row under the amount since it shipped.

        THE QUALIFICATION STILL SITS AGAINST THE OBJECT IT QUALIFIES (#413): one row down is still
        this card, not a bar at the top. And it is still THE DOOR — her part 3, "de card is de plek
        waar hij het kan oplossen" — so it stays a button, and after #600 it is the only route to
        this dialog a hand-kept card is offered. */}
      {/* A hand-kept card whose payee is named (#2507) is paid once: the sentence would be false. */}
      {account.manual_account_kind === "card" &&
        !account.settlement_iban &&
        !(account.is_manual && account.settlement_payee) && (
          <button
            type="button"
            onClick={() => setSettlementOpen(true)}
            className="mt-[11px] block text-left text-[10.5px] leading-[1.5] text-text-muted underline-offset-2 hover:underline"
          >
            {/* THE SENTENCE FOLLOWS THE KIND (#606). "This spending counts twice" is false on a
             hand-kept card: nothing syncs it, so the purchases that would be counted the first time
             never arrive, and #600 removed the same claim from the notification. It stayed here
             because this condition is a SECOND copy of that query's — measured after the deploy:
             the endpoint returned `[]` while this line still said it. What IS true here is measured
             too: without a settlement account the payment to the card counts as spending ONCE
             (€ 2.500 against € 0), which is the reader's actual reason to fill the field in. */}
            {t(
              account.is_manual
                ? "accountsPanel.settlementUnknownManual"
                : "accountsPanel.settlementUnknown",
            )}
          </button>
        )}

      {/* UNDER THE FIGURE IT IS ABOUT, not in the details drawer: a limitation a reader has to open
        something to find is the same as one only the help mentions, which is the defect (#550). */}
      {cashMayBeCountedTwice && <CardCaveat limit="brokerCashCountedTwice" className="mt-[11px]" />}
      {/* A HAND-KEPT CARD WHOSE BALANCE IS ONLY ITS REPAYMENTS (#550 instance 5, #594). The free
        half of the condition is tested here so the request behind the other half is only made for
        a card that could possibly be in this state — `useTransactions` has no `enabled`, so the
        mount IS the gate. */}
      {couldBeOnlyRepayments(account, measuredBalance(account)) && (
        <CardRepaymentsCaveat account={account} />
      )}

      {showDetails && (
        <div className="mt-[14px] flex flex-col gap-[14px]">
          {/* WHY THE BALANCE MOVED, and it comes first because it is the ANSWER — everything below
            it in this drawer is a setting.
            EVERY ACCOUNT, INCLUDING A HAND-KEPT ONE (#596). Her prompt said linked only, on the
            premise that "for a hand-kept account the corrections ARE the causes" — and the
            measurement falsified it: on a manual card with thirteen typed rows the balance had
            moved € 29.960 and the correction table showed ZERO rows. A typed transaction moves the
            stored balance and writes no `AccountBalanceAdjustment`, so the two panels are
            complementary rather than alternative: the table below says when someone OVERWROTE the
            balance, this block says what MOVED it. An account with no rows this month still
            renders nothing, so there is no empty-panel case. */}
          <WhyItMoved account={account} />
          {/* WHICH TRANSFERS MOVED A POT (#1196): the same question as the block above for an
            account whose movement is booked elsewhere — on the linked account the transfer left
            from. Renders nothing for every account the pass has not moved. */}
          <MovedByTransfers account={account} />
          {/* WHEN SOMEONE STATED WHAT IT HOLDS — her second place, and the pair with the block
            above is exactly the complement those comments already describe: `WhyItMoved` says what
            MOVED the balance, this says when someone OVERWROTE it. It has been recorded since the
            beginning and was on no screen until 10 September 2026. Renders nothing where nothing
            was ever restated, which is most accounts. */}
          <BalanceRestatements account={account} />
          {/* HER OWN-ACCOUNT BLOCK. The whole block is the target — 11/12 inside a --tint panel
            on --line at 11 — and the line underneath says what the current setting COSTS, in
            words that change with it. Ours was a label, a switch and the same two words again,
            which told you the name of the setting three times and its effect never. */}
          <button
            onClick={() => !isUpdating && toggleOwnAccount(!account.is_own_account)}
            role="switch"
            aria-checked={account.is_own_account}
            disabled={isUpdating}
            className="flex items-center gap-[11px] rounded-[11px] border border-border bg-bg-tint px-[12px] py-[11px] text-left disabled:opacity-[var(--disabled-opacity)]"
          >
            <ToggleTrack checked={account.is_own_account} />
            <span className="flex flex-1 flex-col gap-[2px]">
              <span className="text-[11.5px] text-text-primary">
                {t("accountsPanel.ownAccountShort")}
              </span>
              <span className="text-[10.5px] leading-[1.45] text-text-muted">
                {account.is_own_account
                  ? t("accountsPanel.ownAccountOn")
                  : t("accountsPanel.ownAccountOff")}
              </span>
            </span>
          </button>
          {/* COUNTED IN (#1078, F41): the own-account block's shape, and the line says what it costs. */}
          <button
            onClick={() =>
              !isUpdating && updateAccount({ id: account.id, body: { counts_in: leftOut } })
            }
            role="switch"
            aria-checked={!leftOut}
            disabled={isUpdating}
            className="flex items-center gap-[11px] rounded-[11px] border border-border bg-bg-tint px-[12px] py-[11px] text-left disabled:opacity-[var(--disabled-opacity)]"
          >
            <ToggleTrack checked={!leftOut} />
            <span className="flex flex-1 flex-col gap-[2px]">
              <span className="text-[11.5px] text-text-primary">
                {t("accountsPanel.countsInShort")}
              </span>
              <span className="text-[10.5px] leading-[1.45] text-text-muted">
                {leftOut ? t("accountsPanel.countsInOff") : t("accountsPanel.countsInOn")}
              </span>
            </span>
          </button>

          {/* THE KIND, one control up from everything it governs — the settlement line, the
            repayment caveat and the balance field all read it, so it sits above them the way the
            picker sits above the settlement line in the create form. The provenance sentence is
            the one settings showed: silent when the kind was never recorded, because an account
            typed before provenance existed cannot have it reconstructed, and a line on every row
            would hide the one that matters. */}
          <div className="flex flex-col gap-[7px]">
            <span className="text-[11.5px] font-semibold text-text-secondary">
              {t("accountsPanel.accountType")}
            </span>
            {/* A LINKED ACCOUNT HAS ONE KIND MORE, the payment service (#1395): the matcher pairs
              its payments with the bank lines that funded them, and a hand-kept account's rows
              are outside the figures that pairing corrects. */}
            <KindPicker
              value={kindValue}
              onChange={saveKind}
              idPrefix={`kind-${account.id}`}
              kinds={account.is_manual ? MANUAL_ACCOUNT_KINDS : ACCOUNT_KINDS}
            />
            {!account.is_manual && account.account_kind_source === "name" && (
              <span className="text-[10.5px] leading-[1.45] text-text-muted">
                {t("settings.manualAccounts.kindFromName")}
              </span>
            )}
            {!account.is_manual && account.account_kind_source === "user" && (
              <span className="text-[10.5px] leading-[1.45] text-text-muted">
                {t("settings.manualAccounts.kindFromUser")}
              </span>
            )}
            {/* THE RECORDED ANSWER, AND ITS WAY BACK (#413): the Settings row that showed it went
              with #859, and nothing else opens the dialog once an IBAN is recorded (#2048). */}
            {account.manual_account_kind === "card" &&
              (account.settlement_iban || account.settlement_payee) && (
                <button
                  type="button"
                  onClick={() => setSettlementOpen(true)}
                  className="block text-left text-[10.5px] leading-[1.5] text-text-muted underline-offset-2 hover:underline"
                >
                  {account.settlement_iban
                    ? t("accountsPanel.settlementKnown", {
                        iban: groupIban(account.settlement_iban),
                      })
                    : t("accountsPanel.settlementPayeeKnown", {
                        payee: account.settlement_payee ?? "",
                      })}
                </button>
              )}
          </div>

          {/* THE SAVINGS GOAL, which existed in settings and nowhere near the balance it is
            measured against. Under the kind that turns it on. */}
          {kindValue === "savings" && (
            <div className="flex flex-col gap-[7px]">
              <div className="flex items-center gap-[7px]">
                <PiggyBank size={12} className="flex-none text-brand" strokeWidth={stroke16(1.3)} />
                <span className="text-[11.5px] font-semibold text-text-secondary">
                  {t("settings.manualAccounts.goal")}
                </span>
              </div>
              {/* ONE EDITOR FOR A GOAL, her answer A4 of 24 September 2026. The pair of fields that
                saved on blur here is gone; this card opens the same popover as the goal row on the
                Savings goals card. With no goal the way in is "Set a goal" and the editor opens
                empty; with one, the progress line is the way in, as the row is on the card. */}
              <SavingsGoalEditor
                accountId={account.id}
                name={account.name}
                goal={account.savings_goal ?? null}
                targetDate={account.savings_target_date ?? null}
              >
                {hasGoal ? (
                  <div
                    role="button"
                    tabIndex={0}
                    aria-label={t("savingsGoals.editor.adjust", { account: account.name })}
                    onKeyDown={(event) => {
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault();
                        event.currentTarget.click();
                      }
                    }}
                    className="row-actionable flex cursor-pointer items-center gap-[9px]"
                  >
                    <GoalProgress account={account} />
                  </div>
                ) : (
                  <button
                    type="button"
                    className="inline-flex items-center self-start rounded-[9px] border border-[color:var(--ctl-line)] bg-ctl-bg px-[10px] py-[5px] text-[11.5px] text-text-secondary transition-colors hover:bg-ctl-bg-hover"
                  >
                    {t("savingsGoals.emptyAction")}
                  </button>
                )}
              </SavingsGoalEditor>
            </div>
          )}

          <div className="flex flex-col gap-[7px]">
            <div className="flex items-center gap-[7px]">
              <Bell size={12} className="flex-none text-warn" strokeWidth={stroke16(1.3)} />
              <span className="text-[11.5px] font-semibold text-text-secondary">
                {t("accountsPanel.warnBelow")}
              </span>
            </div>
            <div className="flex items-center gap-[9px]">
              {/* Her field: 110 wide, the base's sign in it, the amount right-aligned in serif.
                The spinners are gone — a balance is typed, not stepped. */}
              <div
                className={cn(
                  "flex w-[110px] flex-none items-center gap-[2px] rounded-[10px] border border-border bg-bg-elevated px-[11px]",
                  thresholdRefused && REFUSED_RING,
                )}
              >
                {/* NO SIZE OF ITS OWN. A currency symbol never stands alone — it is read with
                  the amount beside it — so it takes that amount's size by inheriting it. Give it
                  a font-size and the two can drift apart at the next edit, which is the defect;
                  the half-pixel is not. Quieter is allowed, smaller is not (designer, 9 Sept). */}
                <span className="text-text-muted">{currencyAffix().symbol}</span>
                <input
                  type="text"
                  inputMode="decimal"
                  value={thresholdInput}
                  onChange={(e) => {
                    setThresholdInput(e.target.value);
                    setThresholdRefused(null);
                  }}
                  onBlur={saveThreshold}
                  onKeyDown={(e) => e.key === "Enter" && saveThreshold()}
                  aria-label={t("accountsPanel.warnBelow")}
                  aria-invalid={thresholdRefused ? true : undefined}
                  aria-describedby={thresholdRefused ? thresholdRefusalId : undefined}
                  className="num w-full min-w-0 border-0 bg-transparent py-[9px] text-right font-serif text-[13px] tabular text-text-primary"
                />
              </div>
              {/* THE REFUSAL TAKES THE HINT'S PLACE, her answer of 25 September 2026 (R10): it
                stands where the hint stood, in the hint's own type, so nothing under the field
                moves and the hint never sits beside the error. */}
              {thresholdRefused ? (
                <FieldRefusal
                  id={thresholdRefusalId}
                  className="flex-1 text-[10.5px] leading-[1.45]"
                >
                  {t(thresholdRefused)}
                </FieldRefusal>
              ) : (
                <span className="flex-1 text-[10.5px] leading-[1.45] text-text-muted">
                  {t("accountsPanel.lowBalanceAuto")}
                </span>
              )}
            </div>
          </div>

          {/* CLOSED (#1078, F21): the last day it was open, never after today; reopening is one press. */}
          <div className="flex flex-col gap-[7px]">
            <div className="flex items-center gap-[7px]">
              <Archive
                size={12}
                className="flex-none text-text-muted"
                strokeWidth={stroke16(1.3)}
              />
              <span className="text-[11.5px] font-semibold text-text-secondary">
                {t("accountsPanel.closeHeading")}
              </span>
            </div>
            {account.closed_on ? (
              <div className="flex items-center gap-[9px]">
                <span className="flex-1 text-[10.5px] leading-[1.45] text-text-muted">
                  {t("accountsPanel.closedLine", { when: formatDate(account.closed_on) })}
                </span>
                <button
                  type="button"
                  onClick={() => updateAccount({ id: account.id, body: { closed_on: null } })}
                  disabled={isUpdating}
                  className="rounded-pill border border-border-strong bg-bg-surface px-[12px] py-[7px] text-[11.5px] text-text-primary transition-colors hover:bg-bg-tint disabled:opacity-[var(--disabled-opacity)]"
                >
                  {t("accountsPanel.reopen")}
                </button>
              </div>
            ) : (
              <div className="flex items-center gap-[9px]">
                <span className="w-[132px] flex-none">
                  <DateInput
                    value={closeOn}
                    onChange={setCloseOn}
                    max={todayIso()}
                    aria-label={t("accountsPanel.closeDay")}
                  />
                </span>
                <button
                  type="button"
                  onClick={askClose}
                  disabled={isUpdating || !closeOn}
                  className="rounded-pill border border-border-strong bg-bg-surface px-[12px] py-[7px] text-[11.5px] text-text-primary transition-colors hover:bg-bg-tint disabled:opacity-[var(--disabled-opacity)]"
                >
                  {t("accountsPanel.closeVerb")}
                </button>
                <span className="flex-1 text-[10.5px] leading-[1.45] text-text-muted">
                  {t("accountsPanel.closeHint")}
                </span>
              </div>
            )}
          </div>

          {/* Her foot: a rule, then the one thing you can check on the left and the one thing you
            can undo on the right. Deleting came OUT of the head, where it was a 12px bin beside
            the name — she calls that "een ongeluk dat wacht" — and it is quiet here until you
            reach for it. */}
          <div className="flex items-center gap-[10px] border-t border-border-soft pt-[12px]">
            <button
              onClick={() =>
                account.is_manual ? setHistoryOpen((v) => !v) : setReconcileOpen((v) => !v)
              }
              className="flex items-center gap-[7px] rounded-pill border border-border-strong bg-bg-surface px-[12px] py-[7px] text-[11.5px] text-text-primary transition-colors hover:bg-bg-tint"
            >
              {/* HER GLYPH IS AN ARROW OVER A LINE — "↑ Saldo controleren" — not a pair of
                scales. Scales weigh two things against each other; this button asks the bank
                what the balance is and lifts ours to match, which is one direction. */}
              <ArrowUpFromLine size={12} strokeWidth={stroke16(1.3)} />
              {account.is_manual
                ? t("accountsPanel.historyTitle")
                : t("accountsPanel.reconcileTitle")}
            </button>
            <span className="flex-1" />
            {account.is_manual && (
              /* HIDE, THE REVERSIBLE VERB, FOR A MANUAL ACCOUNT TOO (#579, her third point in
                 #1073). Delete was the only way off the board and it takes the history with it;
                 hiding keeps the row and its transactions and is one Restore away under Hidden
                 accounts. Muted like Hide on a bank account, not red like Delete. */
              <button
                onClick={askHideManual}
                disabled={isUpdating}
                className="flex items-center gap-[6px] rounded-pill px-[10px] py-[7px] text-[11.5px] text-text-muted transition-colors hover:text-text-primary disabled:opacity-[var(--disabled-opacity)]"
              >
                <EyeOff size={12} strokeWidth={stroke16(1.3)} />
                {t("accountsPanel.hideVerb")}
              </button>
            )}
            <button
              onClick={askDelete}
              disabled={isPending}
              className="flex items-center gap-[6px] rounded-pill px-[10px] py-[7px] text-[11.5px] text-text-muted transition-colors hover:text-danger disabled:opacity-[var(--disabled-opacity)]"
            >
              <Trash2 size={12} strokeWidth={stroke16(1.3)} />
              {account.is_manual ? t("common.delete") : t("accountsPanel.hideVerb")}
            </button>
          </div>

          {!account.is_manual && reconcileOpen && (
            <div className="rounded-lg border border-border bg-bg-elevated p-2.5 text-[11.5px]">
              {reconcileLoading ? (
                <span className="text-text-muted">{t("common.loading")}</span>
              ) : reconcileData ? (
                <div className="space-y-1.5">
                  {/* The derived figure is summed from transactions, yet it is read against
                    the stored balance on the currency's grid (zero means zero) — so all three
                    rows of this column stay exact, and in the account's own currency: both
                    figures are, and a euro sign on a dollar account misnames them. */}
                  <div className="flex justify-between">
                    <span className="text-text-muted">{t("accountsPanel.reconcileStored")}</span>
                    <span className="font-mono">
                      {formatEur(reconcileData.stored_balance, "exact", account.currency)}
                    </span>
                  </div>
                  <div className="flex justify-between">
                    <span className="text-text-muted">{t("accountsPanel.reconcileDerived")}</span>
                    <span className="font-mono">
                      {formatEur(reconcileData.derived_balance, "exact", account.currency)}
                    </span>
                  </div>
                  <div
                    className={cn(
                      "flex justify-between border-t border-border pt-1 font-medium",
                      reconcileData.difference === 0 ? "text-income" : "text-warn",
                    )}
                  >
                    <span>{t("accountsPanel.reconcileDiff")}</span>
                    <span className="font-mono">
                      {formatEur(reconcileData.difference, "exact", account.currency)}
                    </span>
                  </div>
                  {reconcileData.difference === 0 ? (
                    <p className="pt-0.5 text-center text-[10.5px] text-income">
                      {t("accountsPanel.reconcileOk")}
                    </p>
                  ) : (
                    <p className="pt-1 text-[10.5px] text-warn">
                      {t("accountsPanel.reconcileHint")}
                    </p>
                  )}
                </div>
              ) : reconcileError ? (
                /* A 409 is a currency with no rate on file (#1727): the sum cannot be taken, and
                   an empty panel said nothing about why. */
                <p className="text-text-muted" data-reconcile-unavailable>
                  {reconcileError instanceof ApiError && reconcileError.status === 409
                    ? t("accountsPanel.reconcileNoRate")
                    : t("common.loadErrorBody")}
                </p>
              ) : null}
            </div>
          )}

          {account.is_manual && historyOpen && (
            <div className="rounded-lg border border-border bg-bg-elevated p-2.5">
              <BalanceHistoryPanel accountId={account.id} currency={account.currency} />
            </div>
          )}
        </div>
      )}
      {settlementOpen && (
        <SettlementAccountDialog account={account} onClose={() => setSettlementOpen(false)} />
      )}
    </div>
  );
}
