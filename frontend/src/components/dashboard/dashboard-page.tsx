"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import dynamic from "next/dynamic";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { KpiHero } from "./kpi-hero";
import { BudgetOverview } from "./budget-overview";
import { CashflowWaterfall } from "./cashflow-waterfall";
import { SpendPulse } from "./spend-pulse";
import { AccountsBar } from "./accounts-bar";

import { AssistantOrb } from "./assistant-orb";
import { SafeToSpendCard } from "./safe-to-spend-card";
import { ForecastCard } from "./forecast-card";
import { CurrencyExposureCard } from "./currency-exposure-card";
import { SubscriptionsCard } from "./subscriptions-card";
import { SavingsGoalsCard } from "./savings-goals-card";
import { InvestmentsWidget } from "./investments-widget";
import { BoxNotices, InsightsPills } from "./insights-pills";
import { TransactionTable } from "./transaction-table";
import { IncomeSources } from "./income-sources";
import { OnboardingCard } from "./onboarding-card";
import { AccountsPanel } from "./accounts-panel";
import { AccountsPanelDoorProvider } from "./accounts-panel-door";
import { PeriodPickerFlyout } from "./period-picker-flyout";
import { PageHead } from "@/components/ui/page-head";

import { CardIdProvider, CompactCardsProvider, RestModeProvider } from "@/hooks/use-rest-mode";
import { CardDrawerProvider } from "@/components/ui/card-drawer";
import type { PeriodMode } from "./period-picker-flyout";
import { useT } from "@/lib/i18n/context";
import { useBankLinkReturn } from "@/hooks/use-bank-link-return";
import { cn, formatMonthLabel, formatRangeDates, lastWholeMonths, toIsoDate } from "@/lib/utils";
import {
  useAccounts,
  useSalaryPeriods,
  useSystemConfig,
  useTransactionsDateRange,
} from "@/hooks/use-api";
import { useDashboardConfig, type CardId } from "@/hooks/use-dashboard-config";
import { useCardLabels } from "@/hooks/use-card-labels";
import { CardActionsProvider } from "@/hooks/use-card-actions";
import { useUndoToast } from "@/components/ui/undo-toast";
import { DashboardMasonryBoard } from "./dashboard-masonry-board";
import { DeferUntilNear } from "./defer-until-near";
import { firstScreenRendered } from "@/lib/first-screen";
import { CardSkeleton } from "@/components/dashboard/card-states";
import { ErrorBoundary } from "@/components/ui/error-boundary";
import { RowLayout } from "@/components/ui/row-icons";
import { AppLockInvitation } from "@/components/auth/app-lock-invitation";
import { ledgerBounds } from "@/lib/ledger-bounds";
import { usePublishScreenPeriod } from "@/lib/screen-period";
import type { DashboardPeriodFilter } from "@/lib/types";
import { RestModeSwitch } from "./rest-mode-switch";
import { QuestionsPill } from "./questions-pill";
import { installationToday } from "@/lib/dates";

const ISO_DATE = /^\d{4}-\d{2}-\d{2}$/;

// Below-the-fold, config-toggleable widgets that pull in recharts (the second
// biggest dashboard chunk). Lazy-loading every recharts consumer on this route
// keeps the library out of the initial bundle; ssr:false because recharts'
// ResponsiveContainer needs real DOM sizing (server render would mismatch).
/**
 * The chunk-load placeholder, gated on HER threshold — `tonenNa: 200`.
 *
 * It used to be `<div className="card h-72 animate-pulse …" />` returned on frame 1: an empty
 * 288px rectangle that appeared instantly and was yanked away the moment the chunk arrived. On a
 * warm cache that is a grey block flashing for under a tenth of a second, which is a flash of
 * layout carrying no information — the exact case her 200ms exists to remove.
 *
 * MEASURED LIMIT, stated because a gate that hides its blind spot is worse than none: her second
 * number, `minimaalZichtbaar: 400`, CANNOT be honoured here. `useSkeletonGate` can hold a
 * skeleton up because the card outlives it; a `dynamic()` fallback is unmounted by React the
 * instant the chunk resolves, so nothing it does can keep it on screen. Past 200ms this draws
 * `CardSkeleton` — the same bars every other card uses, on the real measures — and it leaves
 * whenever the chunk says so.
 */
const WidgetSkeleton = () => {
  const [show, setShow] = useState(false);
  useEffect(() => {
    const timer = window.setTimeout(() => setShow(true), 200);
    return () => window.clearTimeout(timer);
  }, []);
  if (!show) return null;
  return (
    <div className="card">
      <CardSkeleton />
    </div>
  );
};
const IncomeExpenseTrend = dynamic(
  () => import("./income-expense-trend").then((m) => m.IncomeExpenseTrend),
  { ssr: false, loading: WidgetSkeleton },
);
const CategoryTrendCard = dynamic(
  () => import("./category-trend-card").then((m) => m.CategoryTrendCard),
  { ssr: false, loading: WidgetSkeleton },
);
// The customize modal pulls in @dnd-kit; defer its chunk until first opened.
const DashboardCustomizeModal = dynamic(
  () => import("./dashboard-customize-modal").then((m) => m.DashboardCustomizeModal),
  { ssr: false },
);

function toMonthValue(value: Date): string {
  const yyyy = value.getFullYear();
  const mm = String(value.getMonth() + 1).padStart(2, "0");
  return `${yyyy}-${mm}`;
}

function shiftMonthValue(month: string, delta: number): string {
  const [yearRaw, monthRaw] = month.split("-");
  const year = Number.parseInt(yearRaw ?? "", 10);
  const monthIndex = Number.parseInt(monthRaw ?? "", 10) - 1;

  if (!Number.isFinite(year) || !Number.isFinite(monthIndex)) {
    return month;
  }

  const shifted = new Date(year, monthIndex + delta, 1);
  return toMonthValue(shifted);
}

function monthValueToRange(month: string, today: Date): { fromDate: string; toDate: string } {
  const [yearRaw, monthRaw] = month.split("-");
  const year = Number.parseInt(yearRaw ?? "", 10);
  const monthIndex = Number.parseInt(monthRaw ?? "", 10) - 1;

  if (!Number.isFinite(year) || !Number.isFinite(monthIndex)) {
    return {
      fromDate: toIsoDate(new Date(today.getFullYear(), today.getMonth(), 1)),
      toDate: toIsoDate(today),
    };
  }

  const from = new Date(year, monthIndex, 1);
  const endOfMonth = new Date(year, monthIndex + 1, 0);
  const isCurrentMonth = year === today.getFullYear() && monthIndex === today.getMonth();

  return {
    fromDate: toIsoDate(from),
    toDate: toIsoDate(isCurrentMonth ? today : endOfMonth),
  };
}

/** The width at which the board turns from one column into pairs. Every row on the board splits
 *  here — the KPI pair, Money flow beside Spending pulse, and the masonry's second column — so a
 *  wide, short screen (a foldable opened flat and held sideways, about 890-950 CSS px) gets the
 *  same layout in every section instead of a pair above a single 460px column with an empty half
 *  beside it. Below it a portrait tablet keeps full-width cards. Keep it in step with the
 *  `min-[860px]:` classes in this file; e2e/wide-short-layout.spec.ts measures both sides. */
const BOARD_PAIR_MIN = 860;

/** Number of masonry columns for the current viewport: one below BOARD_PAIR_MIN, two up to xl,
 *  three from xl (1280). Defaults to 3 for SSR + first client render (desktop-first) so hydration
 *  matches, then adjusts. */
function useColumnCount(): number {
  const [cols, setCols] = useState(3);
  useEffect(() => {
    const compute = () => {
      const w = window.innerWidth;
      setCols(w >= 1280 ? 3 : w >= BOARD_PAIR_MIN ? 2 : 1);
    };
    compute();
    window.addEventListener("resize", compute);
    return () => window.removeEventListener("resize", compute);
  }, []);
  return cols;
}

export function DashboardPage() {
  // After the cards' own effects: every figure read they make on mount has started (#2696).
  useEffect(() => firstScreenRendered(), []);
  const columnCount = useColumnCount();
  const t = useT();
  const [showConnectedToast, setShowConnectedToast] = useState(false);
  const [connectedToastMessage, setConnectedToastMessage] = useState("");
  const [showCustomize, setShowCustomize] = useState(false);

  // Keep the customize modal mounted once it has been opened: its lazy chunk
  // loads on first use, and staying mounted lets its exit animation still play.
  const [customizeMounted, setCustomizeMounted] = useState(false);
  useEffect(() => {
    if (showCustomize) setCustomizeMounted(true);
  }, [showCustomize]);
  const {
    config,
    setVisible,
    setCompact,
    setColumns,
    setGround,
    reset,
    restore,
    isVisible,
    isDefault,
  } = useDashboardConfig();

  /**
   * R14, widened to 18 actions in v4.11 — "de studie had gelijk en regels.json liep achter".
   *
   * Hiding a card and moving a card are both reversible and cheap to reverse, so both get a
   * toast rather than nothing at all. Without one, switching a card off is a silent
   * disappearance: the reader looks for what they just lost and the only way back is the modal
   * they have already closed.
   *
   * The previous value is captured BEFORE the change, per action — that is the sequencing half
   * of R14 and the reason these wrap the setters instead of living inside them: the hook has no
   * card labels and no way to say what happened.
   */
  const cardLabels = useCardLabels();
  const showUndo = useUndoToast();

  /**
   * SAY IT WHEN THE CHANGE WILL NOT SURVIVE A RELOAD.
   *
   * The setters now report whether storage took the value; before this they could not, and the
   * bar said "{card} hidden" in a private window or on a full quota just the same. That is worse
   * than silence: the reader is told it worked, and finds the board back the way it was on the
   * next load with nothing to explain it. The change still happens on screen and the Undo still
   * works — only the sentence changes.
   */
  const saidUnsaved = useCallback(
    (message: string, saved: boolean) =>
      saved ? message : `${message} · ${t("dashboard.customize.notRemembered")}`,
    [t],
  );

  const handleSetVisible = useCallback(
    async (id: CardId, visible: boolean) => {
      // Awaited: the change now goes to the server as well, and "did it land" is the answer both
      // sides give together — see `lib/reader-prefs.ts`.
      const saved = await setVisible(id, visible);
      showUndo({
        message: saidUnsaved(
          t(visible ? "dashboard.customize.cardShown" : "dashboard.customize.cardHidden", {
            card: cardLabels[id],
          }),
          saved,
        ),
        onUndo: () => setVisible(id, !visible),
        /* MERGE, her v4.11 ruling — and hiding cards is the case it was written for: the menu
           item sits on every card, so three in a row is the normal way to use it, and without
           this the second bar replaced the first and took its Undo with it. Keyed per DIRECTION,
           because hiding one card and showing another are two different offers and merging them
           would leave one sentence that can undo both. */
        mergeKey: visible ? "card-shown" : "card-hidden",
        mergedMessage: (count) =>
          t(visible ? "dashboard.customize.cardsShown" : "dashboard.customize.cardsHidden", {
            count: String(count),
          }),
      });
    },
    [setVisible, showUndo, t, cardLabels, saidUnsaved],
  );

  /* Her A6: one menu, the same two standing items on every card. Provided here because both
     live on this page — the config setter and the modal's open state — and a card four levels
     down cannot reach either without every component in between forwarding a callback it has no
     use for. */
  const cardActions = useMemo(
    () => ({
      hide: (id: CardId) => handleSetVisible(id, false),
      customise: () => setShowCustomize(true),
    }),
    [handleSetVisible],
  );

  const handleColumnsChange = useCallback(
    async (columns: CardId[][]): Promise<boolean> => {
      const previous = config.columns;
      const saved = await setColumns(columns);
      showUndo({
        message: saidUnsaved(t("dashboard.customize.cardMoved", { card: "" }).trim(), saved),
        onUndo: () => setColumns(previous),
      });
      // Handed back so the board's own bar, which follows this one on a drag, does not confirm
      // what this one just reported as unsaved.
      return saved;
    },
    [config.columns, setColumns, showUndo, t, saidUnsaved],
  );

  /**
   * R14 AT ITS LARGEST SIZE. Hiding one card gets a bar with an Undo; putting the WHOLE board
   * back to the default got nothing — no bar, no Undo, and the modal does not even close. The
   * only sign it happened was the reset button unmounting because `isDefault` flipped.
   *
   * The Undo needs the previous config whole, because reset replaces three things in one tick;
   * that is what `restore` is for.
   */
  const handleReset = useCallback(async () => {
    const previous = config;
    const saved = await reset();
    showUndo({
      message: saidUnsaved(t("dashboard.customize.resetDone"), saved),
      onUndo: () => restore(previous),
    });
  }, [config, reset, restore, showUndo, t, saidUnsaved]);
  // B5: compute today on every render cycle so long-running tabs (e.g. left
  // open overnight) use the correct date. Memoised with no deps to prevent
  // needless re-renders while still being recalculated on each mount.
  const today = useMemo(() => installationToday(), []);
  const searchParams = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();

  const txnDrilldownType = searchParams.get("txn_type") as "credit" | "debit" | null;
  const txnDrilldownCat = searchParams.get("txn_cat");
  const txnDrilldownSearch = searchParams.get("txn_search");
  /* THE MONTH A CARD COUNTED (#2825, DRL-4): the Budgets card reads today's board month whatever
     the dashboard's period, so the list its row opens is that month's, not the period's. */
  const txnDrilldownMonth = searchParams.get("txn_month");
  const drilldown = useCallback(
    (params: Record<string, string>) => {
      const next = new URLSearchParams(searchParams.toString());
      next.delete("txn_type");
      next.delete("txn_cat");
      next.delete("txn_search");
      next.delete("txn_month");
      Object.entries(params).forEach(([k, v]) => next.set(k, v));
      router.push(`?${next.toString()}`);
    },
    [router, searchParams],
  );

  // Scroll to the transactions once React has re-rendered with the new params.
  const drilldownKey = [txnDrilldownType, txnDrilldownCat, txnDrilldownSearch]
    .filter(Boolean)
    .join(",");
  const prevDrilldownKeyRef = useRef("");
  useEffect(() => {
    if (drilldownKey && drilldownKey !== prevDrilldownKeyRef.current) {
      document
        .getElementById("transactions")
        ?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
    prevDrilldownKeyRef.current = drilldownKey;
  }, [drilldownKey]);

  const clearDrilldown = useCallback(() => {
    const next = new URLSearchParams(searchParams.toString());
    next.delete("txn_type");
    next.delete("txn_cat");
    next.delete("txn_search");
    next.delete("txn_month");
    const qs = next.toString();
    router.replace(qs ? `${pathname}?${qs}` : pathname);
  }, [router, searchParams, pathname]);
  const currentMonth = toMonthValue(today);
  const currentMonthRange = monthValueToRange(currentMonth, today);
  const txnDrilldownPeriod = useMemo<DashboardPeriodFilter | null>(() => {
    if (!txnDrilldownMonth || !/^\d{4}-(0[1-9]|1[0-2])$/.test(txnDrilldownMonth)) return null;
    const range = monthValueToRange(txnDrilldownMonth, today);
    return { from_date: range.fromDate, to_date: range.toDate };
  }, [txnDrilldownMonth, today]);

  /* THE PERIOD IS SEEDED FROM THE URL (#773, point 2 — the owner's decision of 19 September 2026:
     the dashboard's period travels in the address the way /reports' does). This screen has THREE
     standings where the reports have one, so `from`/`to` alone would bring a month back as a range
     after a reload: `?month=2026-08` is a month, `?from=…&to=…` a range, `?salary=<key>` a salary
     month. A key that does not parse is ignored and the screen opens on today's month as before.
     The salary key is taken on trust here and checked by the effect below that keeps it valid —
     the periods it is checked against have not loaded yet at this point. */
  const [seed] = useState(() => {
    // Read once, as a lazy initial state: the seed is the address the reader ARRIVED on, not
    // every address written since.
    const month = searchParams.get("month");
    const from = searchParams.get("from");
    const to = searchParams.get("to");
    const salary = searchParams.get("salary");
    if (month && /^\d{4}-\d{2}$/.test(month)) return { mode: "month" as const, month };
    if (from && to && ISO_DATE.test(from) && ISO_DATE.test(to)) {
      return { mode: "range" as const, from, to };
    }
    if (salary) return { mode: "salary" as const, salary };
    return null;
  });

  const [periodMode, setPeriodMode] = useState<PeriodMode>(seed?.mode ?? "month");
  const [selectedMonth, setSelectedMonth] = useState(
    seed?.mode === "month" ? seed.month : currentMonth,
  );
  const [customFrom, setCustomFrom] = useState(
    seed?.mode === "range" ? seed.from : currentMonthRange.fromDate,
  );
  const [customTo, setCustomTo] = useState(
    seed?.mode === "range" ? seed.to : currentMonthRange.toDate,
  );
  const [selectedSalaryKey, setSelectedSalaryKey] = useState<string | null>(
    seed?.mode === "salary" ? seed.salary : null,
  );

  const { data: systemConfig, isPending: configPending } = useSystemConfig();
  const salaryEnabled = systemConfig?.salary_cycle_enabled ?? false;
  const { data: salaryPeriods } = useSalaryPeriods(salaryEnabled);

  // U9 — Onboarding: detect first-use state
  const { data: accountsData, isPending: accountsPending } = useAccounts();
  /* Whether there are any transactions is read off the ledger's date range, which the period
     bounds below need anyway (#1526). A page of one transaction was a request of its own for a
     yes or a no. */
  const { data: dateRange, isPending: dateRangePending } = useTransactionsDateRange();
  const [showConnectPanel, setShowConnectPanel] = useState(false);
  // The door a notification takes to the panel (#1182); stable, so the provider's value is too.
  const openAccountsPanel = useCallback(() => setShowConnectPanel(true), []);
  const hasAccounts = (accountsData ?? []).some((a) => a.is_active);
  const hasTransactions = dateRange?.earliest != null;
  // Enable Banking is set up when the two things its settings topic calls "set up" are there.
  const bankReady = Boolean(
    systemConfig?.enable_banking_app_id_set && systemConfig?.enable_banking_cert_uploaded,
  );

  // Keep the selected salary month valid; default = most recent.
  useEffect(() => {
    if (!salaryEnabled || !salaryPeriods?.length) return;
    if (!selectedSalaryKey || !salaryPeriods.some((p) => p.key === selectedSalaryKey)) {
      // Non-null: the `salaryPeriods?.length` guard above ensures index 0 exists.
      setSelectedSalaryKey(salaryPeriods[0]!.key);
    }
  }, [salaryEnabled, salaryPeriods, selectedSalaryKey]);

  // Fall back to the calendar month when the salary cycle is disabled.
  useEffect(() => {
    if (!salaryEnabled && periodMode === "salary") {
      setPeriodMode("month");
    }
  }, [salaryEnabled, periodMode]);

  const salaryIndex = useMemo(() => {
    if (!salaryPeriods?.length || !selectedSalaryKey) return -1;
    return salaryPeriods.findIndex((p) => p.key === selectedSalaryKey);
  }, [salaryPeriods, selectedSalaryKey]);

  const activePeriod = useMemo<{
    filter: DashboardPeriodFilter;
    label: string;
  }>(() => {
    if (periodMode === "salary" && salaryPeriods?.length) {
      const period =
        // Non-null: the `salaryPeriods?.length` guard above ensures index 0 exists.
        salaryPeriods.find((p) => p.key === selectedSalaryKey) ?? salaryPeriods[0]!;
      return {
        filter: {
          from_date: period.from_date,
          to_date: period.to_date,
        },
        label: t("period.salaryMonthLabel", { month: formatMonthLabel(period.key) }),
      };
    }

    if (periodMode === "month") {
      const range = monthValueToRange(selectedMonth, today);
      return {
        filter: {
          from_date: range.fromDate,
          to_date: range.toDate,
        },
        label: formatMonthLabel(selectedMonth),
      };
    }

    const fallback = monthValueToRange(currentMonth, today);
    const rawFrom = customFrom || fallback.fromDate;
    const rawTo = customTo || fallback.toDate;
    const [fromDate, toDate] = rawFrom <= rawTo ? [rawFrom, rawTo] : [rawTo, rawFrom];
    const ranged = formatRangeDates(fromDate, toDate);

    return {
      filter: {
        from_date: fromDate,
        to_date: toDate,
      },
      label: t("period.rangeLabel", { from: ranged.from, to: ranged.to }),
    };
  }, [
    currentMonth,
    customFrom,
    customTo,
    periodMode,
    selectedMonth,
    today,
    salaryPeriods,
    selectedSalaryKey,
    t,
  ]);

  // The accounts panel opens over this board, and one account's balance line follows its period
  // rather than keeping one of its own (#1078, F6).
  usePublishScreenPeriod({ ...activePeriod.filter, label: activePeriod.label });

  /* THE SCREEN HANDS BACK THE PERIOD IT IS SHOWING (#773, point 2), the shape /reports uses:
     silent until the first change, so a bare `/` stays a bare URL; one key per standing, and the
     other two standings' keys are removed so the address never names two periods at once. It
     starts from the address as it is, so the `txn_*` drilldown keys and `connected=1` survive —
     the reports write a fresh query string because nothing else writes theirs; here three other
     writers share it. */
  const periodWroteOnce = useRef(false);
  const searchParamsRef = useRef(searchParams);
  useEffect(() => {
    searchParamsRef.current = searchParams;
  }, [searchParams]);
  /* THE SALARY KEY COUNTS ONLY IN SALARY MODE. The effect above fills it in with the most recent
     period the moment the periods load, in every mode — a fetch resolving, not the reader
     choosing — and a writer that listened to it would turn a bare `/` into `/?month=…` on load. */
  const salaryAxis = periodMode === "salary" ? selectedSalaryKey : null;
  useEffect(() => {
    if (!periodWroteOnce.current) {
      periodWroteOnce.current = true;
      return;
    }
    const next = new URLSearchParams(searchParamsRef.current.toString());
    next.delete("month");
    next.delete("from");
    next.delete("to");
    next.delete("salary");
    if (periodMode === "month") next.set("month", selectedMonth);
    else if (periodMode === "range") {
      // The same normalisation `activePeriod` applies — empty falls back to this month, and the
      // two dates are written in order — without depending on `activePeriod` itself, which also
      // changes when the salary periods load, and a fetch resolving is not the reader choosing.
      const rawFrom = customFrom || currentMonthRange.fromDate;
      const rawTo = customTo || currentMonthRange.toDate;
      const [from, to] = rawFrom <= rawTo ? [rawFrom, rawTo] : [rawTo, rawFrom];
      next.set("from", from);
      next.set("to", to);
    } else if (salaryAxis) next.set("salary", salaryAxis);
    const qs = next.toString();
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  }, [
    periodMode,
    selectedMonth,
    customFrom,
    customTo,
    salaryAxis,
    currentMonthRange.fromDate,
    currentMonthRange.toDate,
    pathname,
    router,
  ]);

  /**
   * Her day-standing, beside the period in the trigger: "day 25 of 31" while the period runs,
   * "closed · 31 days" once it is over.
   *
   * It is the one figure that says whether the numbers under it are FINAL — a month at day 25
   * and a month that closed look identical otherwise, and half the cards read very differently
   * depending on which one you are looking at. The span is the period's own calendar length, not
   * the query window: in month mode the window stops at today, so measuring the span from it
   * would report every running month as finished on its first day.
   */
  const dayStanding = useMemo(() => {
    const DAY = 86_400_000;
    let first: Date;
    let last: Date;
    if (periodMode === "month") {
      const [y, m] = selectedMonth.split("-").map(Number);
      if (!y || !m) return null;
      first = new Date(y, m - 1, 1);
      last = new Date(y, m, 0);
    } else {
      const f = activePeriod.filter.from_date;
      const l = activePeriod.filter.to_date;
      if (!f || !l) return null;
      first = new Date(`${f}T00:00:00`);
      last = new Date(`${l}T00:00:00`);
    }
    if (!Number.isFinite(first.getTime()) || !Number.isFinite(last.getTime())) return null;
    const days = Math.round((last.getTime() - first.getTime()) / DAY) + 1;
    if (days < 1) return null;
    const now = new Date(today.getFullYear(), today.getMonth(), today.getDate()).getTime();
    const elapsed = Math.round((now - first.getTime()) / DAY) + 1;
    if (elapsed >= days) return t("dashboard.periodClosed", { days });
    if (elapsed < 1) return null; // a period that has not started says nothing yet
    return t("dashboard.periodDay", { day: elapsed, days });
  }, [periodMode, selectedMonth, activePeriod, today, t]);

  const canGoNextMonth = selectedMonth < currentMonth;

  /* An empty ledger begins today (#765 §4) — one reading, shared with the period hook and the
     report preview, in `ledger-bounds.ts`. */
  const { earliestMonth, earliestDate, canGoPrevMonth } = ledgerBounds(
    dateRange,
    selectedMonth,
    toIsoDate(today),
  );

  const applyCurrentMonth = () => {
    setPeriodMode("month");
    setSelectedMonth(currentMonth);
  };

  const applyPreviousMonth = () => {
    setPeriodMode("month");
    const prev = shiftMonthValue(currentMonth, -1);
    setSelectedMonth(earliestMonth && prev < earliestMonth ? earliestMonth : prev);
  };

  const applyLastMonths = (months: number) => {
    setPeriodMode("range");
    setCustomFrom(lastWholeMonths(months, today));
    setCustomTo(toIsoDate(today));
  };

  const applyThisWeek = () => {
    const day = today.getDay(); // 0=Sun, 1=Mon
    const diff = day === 0 ? -6 : 1 - day; // Monday of this week
    const monday = new Date(today);
    monday.setDate(today.getDate() + diff);
    setPeriodMode("range");
    setCustomFrom(toIsoDate(monday));
    setCustomTo(toIsoDate(today));
  };

  useEffect(() => {
    if (searchParams.get("connected") !== "1") {
      return;
    }

    const isBatch = searchParams.get("batch") === "1";
    const remainingParam = searchParams.get("remaining");
    const remaining = remainingParam ? Number.parseInt(remainingParam, 10) : Number.NaN;

    if (isBatch && Number.isFinite(remaining)) {
      if (remaining > 0) {
        setConnectedToastMessage(t("dashboard.linkRestoredRemaining", { count: remaining }));
      } else {
        setConnectedToastMessage(t("dashboard.allLinksRestored"));
      }
    } else {
      setConnectedToastMessage(t("dashboard.accountConnected"));
    }

    setShowConnectedToast(true);

    // Remove the URL flag so the toast is shown only once after redirect.
    const nextParams = new URLSearchParams(searchParams.toString());
    nextParams.delete("connected");
    nextParams.delete("batch");
    nextParams.delete("remaining");
    const nextUrl = nextParams.toString() ? `${pathname}?${nextParams.toString()}` : pathname;
    router.replace(nextUrl);

    // Broadcast to the PWA parent window so it can refresh without relying
    // on visibilitychange (which never fires when OAuth opens in a separate tab).
    try {
      const bc = new BroadcastChannel("balance-connect");
      bc.postMessage({
        type: "connected",
        batch: isBatch,
        remaining: Number.isFinite(remaining) ? remaining : null,
      });
      bc.close();
    } catch {
      // BroadcastChannel not available — noop
    }
    // Auto-close this tab if it was opened as a popup by the PWA.
    try {
      window.close();
    } catch {
      /* noop */
    }

    const timer = window.setTimeout(() => {
      setShowConnectedToast(false);
    }, 4000);

    return () => window.clearTimeout(timer);
  }, [pathname, router, searchParams, t]);

  // The return page's "connected", and its fallback for browsers without BroadcastChannel.
  const showConnected = useCallback((message: string) => {
    setConnectedToastMessage(message);
    setShowConnectedToast(true);
    window.setTimeout(() => setShowConnectedToast(false), 4000);
  }, []);
  useBankLinkReturn(showConnected);

  /* THE UNPROMPTED PERMISSION ASK IS GONE — removed 30 August 2026, owner's ruling, from the
     fresh-install measurement.
   *
   * What stood here fired `Notification.requestPermission()` on a `setTimeout` 900 ms after the
   * dashboard first mounted. On a fresh install that is the second thing that happens to a new
   * reader, before they have connected a bank, and nothing on screen had said what would be
   * notified or why.
   *
   * IT ALSO COULD NOT BE ANSWERED TWICE. The "already asked" flag was written to localStorage
   * INSIDE the timer, immediately BEFORE the request — so a reader who dismissed the browser chip
   * without choosing left `Notification.permission` at "default" and the flag at "1", and this
   * path never asked again. The flag recorded that we had asked, which is not the same fact as
   * the reader having answered, and the two were used interchangeably.
   *
   * Both halves are the same mistake — asking without a reason, and then treating silence as an
   * answer — so the block goes rather than being resequenced. Nothing is stranded: the deliberate
   * route is Settings → Notifications, where `useWebPush().subscribe()` asks in response to a
   * press, with the explanation beside it. WHEN the app should offer this by itself is a design
   * question and it is collected, not guessed at here.
   *
   * `balance.push-permission-onboarding.v1` is now written by nothing. It is deliberately not
   * cleaned up: a stale "1" in an existing browser costs nothing now that no code reads it.
   *
   * THE PASSKEY INVITATION that stood beside it moved to `components/auth/app-lock-invitation.tsx`
   * (#765 §2): its ≤1024px test never reached a phone, because the phone shell mounts instead of
   * this page below 768px. One card now, rendered by both shells. */

  // Keyboard shortcuts: ←/→ navigate prev/next month
  useEffect(() => {
    function onPrev() {
      if (!canGoPrevMonth) return;
      setPeriodMode("month");
      setSelectedMonth((m) => {
        const prev = shiftMonthValue(m, -1);
        return earliestMonth && prev < earliestMonth ? earliestMonth : prev;
      });
    }
    function onNext() {
      if (!canGoNextMonth) return;
      setPeriodMode("month");
      setSelectedMonth((m) => shiftMonthValue(m, 1));
    }
    window.addEventListener("kb:prevMonth", onPrev);
    window.addEventListener("kb:nextMonth", onNext);
    return () => {
      window.removeEventListener("kb:prevMonth", onPrev);
      window.removeEventListener("kb:nextMonth", onNext);
    };
  }, [canGoPrevMonth, canGoNextMonth, earliestMonth]);

  // `a` — toggle the accounts panel (#466). The overlay advertised this key and
  // `use-keyboard-shortcuts.ts` dispatched the event, but nothing ever listened for it, so the
  // overlay was documentation of a shortcut that had never worked. The panel's open state lives
  // here, which is why the listener does too.
  useEffect(() => {
    function onToggleAccounts() {
      setShowConnectPanel((open) => !open);
    }
    window.addEventListener("kb:toggleAccounts", onToggleAccounts);
    return () => window.removeEventListener("kb:toggleAccounts", onToggleAccounts);
  }, []);

  // Stable widget callbacks: the masonry widgets are rebuilt every render, so
  // inline arrows here would hand a fresh prop to memo()'d charts (e.g.
  // IncomeExpenseTrend) on every parent render and defeat their memoization.
  // The Budgets card's rows: the category in the card's own month, today's board (DRL-4).
  const handleDrilldownCategory = useCallback(
    (categoryId: string, monthKey: string) =>
      drilldown({ txn_cat: categoryId, txn_month: monthKey }),
    [drilldown],
  );
  const handleDrilldownSearch = useCallback(
    (search: string) => drilldown({ txn_search: search }),
    [drilldown],
  );
  const handleDrilldownType = useCallback(
    (type: string) => drilldown({ txn_type: type }),
    [drilldown],
  );

  return (
    /* R17 LIVES HERE, and it stayed here after a detour worth recording. Her sentence "Zen staat
      nu bij het bord — rechts in de kop" was read as the brand bar, so the switch was moved into
      the chrome row and this provider was hoisted to `auth-gate.tsx` to reach it. Her drawing
      shows the opposite: the switch stands on the PAGE HEAD, beside the board's own notices, and
      the chrome row ends at the language and the avatar. It belongs to the board, so its state
      does too — which is what the paragraph that stood here said all along:

        the resting state is a property of the dashboard, and the exception list (which cards stay
        full) is part of the dashboard's own config. An app-level provider would have to read that
        config a second time, and two readers of the same localStorage key drift the moment one of
        them writes. */
    <AccountsPanelDoorProvider open={openAccountsPanel}>
      <RestModeProvider>
        {/* The sizes the reader chose, handed down once. A card asks `useCardRest()` and gets one
        answer for two questions — the board is resting, or this card is compact — because a card
        asking twice in two places is how the two drift apart. */}
        <CompactCardsProvider value={config.compact}>
          <CardActionsProvider value={cardActions}>
            {/* One open drawer for the whole board — INTERACTIES: opening one closes the last. */}
            <CardDrawerProvider>
              {/* 88px of gutter under the page: the copilot orb is fixed to the bottom-right, and
        without it the last transaction row sits underneath it. Her orb README calls this out
        as the one thing that was missed the first time. */}
              <div className="space-y-3 pb-[88px] sm:space-y-4 animate-fade-up">
                {/* THE PAGE HEAD, and the period is still the title (R29). What changed in deel 1 is
                where it is drawn: it used to be portalled UP into the header, because the header
                was a level above and the title lived in it. The head is in the page now, so the
                portal had nothing left to do — the dashboard renders its own and hands the same
                three things over as props.

                THE STANDING SWAPPED PLACES WITH THE TITLE. "DAG 25 VAN 31" sat under the month;
                it is the eyebrow now. It says where in the period you are, which is the kind of
                thing an eyebrow says, and under a 34px title it read as part of the title.

                AND THE SENTENCE ABOUT LAST MONTH MOVED DOWN, not up. It stood ABOVE the chrome
                row, which put page content over app chrome — her point is that the stacking ran
                the wrong way. It is one thing about this period, so it takes the single action
                slot. */}
                <PageHead
                  eyebrow={dayStanding}
                  title={
                    <PeriodPickerFlyout
                      triggerVariant="title"
                      triggerClassName={cn(
                        // R29: no border and no fill at rest — the reach is bigger than the letters
                        // and the ground only appears while its drawer is open. The negative margin
                        // cancels the padding, so the title's ink still starts on the same left line
                        // as the eyebrow above it and the first card below it — which is the whole
                        // point of the head sitting in the page container rather than in the bar.
                        "-mx-[8px] -my-[4px] gap-[2px] rounded-[var(--radius-2)] px-[8px] py-[4px]",
                        "text-text-primary",
                      )}
                      periodMode={periodMode}
                      selectedMonth={selectedMonth}
                      customFrom={customFrom}
                      customTo={customTo}
                      selectedSalaryKey={selectedSalaryKey}
                      activeLabel={activePeriod.label}
                      canGoPrevMonth={canGoPrevMonth}
                      canGoNextMonth={canGoNextMonth}
                      earliestMonth={earliestMonth}
                      currentMonth={currentMonth}
                      earliestDate={earliestDate}
                      today={toIsoDate(today)}
                      salaryEnabled={salaryEnabled}
                      salaryPeriods={salaryPeriods}
                      salaryIndex={salaryIndex}
                      setPeriodMode={setPeriodMode}
                      setSelectedMonth={setSelectedMonth}
                      setCustomFrom={setCustomFrom}
                      setCustomTo={setCustomTo}
                      setSelectedSalaryKey={setSelectedSalaryKey}
                      applyCurrentMonth={applyCurrentMonth}
                      applyPreviousMonth={applyPreviousMonth}
                      applyLastMonths={applyLastMonths}
                      applyThisWeek={applyThisWeek}
                      formatMonthLabel={formatMonthLabel}
                      shiftMonthValue={shiftMonthValue}
                    />
                  }
                  action={
                    /* ONE GROUP, and her own §2 reading of the action slot allows exactly that:
                    "een groep, niet een element". Left of the first rule is what the app is
                    telling you about this board — the notices, the acknowledge check, the counter.
                    Her line: "links de meldingen, rechts de stand van het bord."
                    THE RULE IS THE SAME OBJECT AS THE ONE IN THE CHROME ROW: 1px by 22px on
                    `border-strong`, no margin of its own, the row's 14px on both sides.

                    AND THE CARDS BUTTON JOINED IT ON 11 SEPTEMBER 2026 — the owner's ruling, and
                    it takes the last page-dependent thing out of the chrome row. It used to be
                    portalled up there through `HeaderPortal slot="tool"`, which meant the row
                    held six glyphs on the dashboard and five everywhere else: leave the board and
                    the links close up, so the whole right-hand side of the header shifted on
                    every navigation. Her own sentence about that row — *"de kopbalk zelf is nu op
                    elk scherm gelijk"* — was true of everything in it except this one control.
                    Now the row is genuinely the same on every screen, and the button is on the
                    only screen it does anything on.
                    His arrangement, which is the group's grammar one band lower: *"links de
                    handeling, rechts de twee standen"* — the action that changes the board, then
                    the rule, then the state the board is in. Three bands, one rule between each,
                    and the same rule object throughout. */
                    <div className="flex min-w-0 items-center gap-[14px]">
                      {/* THE QUESTIONS PILL, left of the check and the counter (her brief of 23
                          September 2026): the strip that stood above the board is gone, and what
                          it offered is one pill in the month row. It draws nothing with nothing to
                          ask. */}
                      <QuestionsPill />
                      <ErrorBoundary>
                        <InsightsPills />
                      </ErrorBoundary>
                      <span
                        aria-hidden="true"
                        className="h-[22px] w-px flex-none bg-border-strong"
                      />
                      {/* INSIDE THE CAPSULE, NOT BESIDE IT — her answer of 11 September, and it
                      corrects how this landed two days earlier. It arrived here as a 24px button
                      with the row's 14px on both sides and a second rule of its own; her drawing
                      puts it in the switch's own capsule at the capsule's own size, with a 1x21
                      rule between the handling and the two states.
                      WHAT IT DOES, NOT HOW BIG IT IS: the capsule draws the button, because her
                      note says the three come from one size source and hardcoding one of them is
                      the very fault this arrangement removed.
                      Two unequal panes, not four equal squares — four say "four things"; two
                      unequal say "arrangement", which is what this opens. */}
                      <RestModeSwitch
                        action={{
                          label: t("dashboard.customize.button"),
                          onClick: () => setShowCustomize(true),
                          icon: RowLayout,
                        }}
                      />
                    </div>
                  }
                />
                {showConnectedToast && (
                  <div className="card !p-2.5 flex items-center gap-2 border-income/30 bg-income-soft/60 text-income">
                    <span className="w-2 h-2 rounded-full bg-income animate-pulse" />
                    <p className="text-body font-medium">{connectedToastMessage}</p>
                  </div>
                )}

                {/* THE PASSKEY INVITATION, one card for both shells (#765 §2): it used to live
                    inline here behind a ≤1024px test, which the phone never reaches. */}
                <AppLockInvitation />

                {/* THE BOX'S OWN ROW (#765 §5): disk space and backup health, out of the money
                    line above and into a notice of their own — drawn only while there is one. */}
                <BoxNotices />

                {/* Kaarten aanpassen modal */}
                {customizeMounted && (
                  <DashboardCustomizeModal
                    open={showCustomize}
                    config={config}
                    onSetVisible={handleSetVisible}
                    onSetCompact={setCompact}
                    onSetGround={setGround}
                    isDefault={isDefault}
                    onReset={handleReset}
                    onClose={() => setShowCustomize(false)}
                  />
                )}

                {/* U9 — THE WELCOME CARD (#1276). Mounted once the facts it reads have loaded,
                    and it decides for itself what to draw: four steps before the first board,
                    one line above it after, nothing once the month is set or it was closed. The
                    old gate unmounted it the moment accounts and transactions existed, which left
                    her step 4, the month after the first board, nowhere to stand. */}
                {!accountsPending && !dateRangePending && !configPending && (
                  <OnboardingCard
                    hasAccounts={hasAccounts}
                    hasTransactions={hasTransactions}
                    bankReady={bankReady}
                    monthSet={salaryEnabled}
                    onConnectBank={() => setShowConnectPanel(true)}
                  />
                )}
                <AccountsPanel open={showConnectPanel} onClose={() => setShowConnectPanel(false)} />

                {/* KPI zone 2 + 3 (handoff v3.2): the insights bar spans the full width with its
          "+N" chip at the far right, and the period row sits BELOW it — chip on the left,
          directly above the numbers it filters, controls on the right. They used to share
          one row, which pinned the insights bar to ~1.35fr and pulled its chip inward.
          Container gap is her 13px.

          The bottom rule is STATE-DEPENDENT, and both states matter. At rest the handoff
          has no line here, so there is none. Once the zone is stuck, cards pass beneath a
          blurred ground and their tops read as cut off without an edge — removing the rule
          outright regressed exactly that. A static mock cannot describe scrolling, so it
          settles the resting state only. */}

                {/* THE CARDS BUTTON USED TO BE PORTALLED INTO THE CHROME ROW FROM HERE, and it is
          in the page head's action group now — see there for the owner's reasoning. With it went
          the last user of `HeaderPortal`, and the portal with it: a slot machine for one control
          that no longer travels. `HEADER_PANEL_DROP` stays where it was; four surfaces read it. */}

                {/* THE STICKY KPI STRIP IS GONE WITH ITS CONTENTS. It existed to carry the insight
              line above the first card and to grow a hairline once that line stuck under the
              header; her header v2 took the line up into the head, and what was left was an empty
              10px box with 9px of padding still pushing the board down. Measured: 43px between
              the header's last ink and the first card where her board has 13. The scenario
              switcher, the only other thing it held, left with scenario planning (#1392). */}

                {/* THE GLOBAL FX LINE IS GONE, and its premise with it. It said "figures that still
          show a number are 1:1 estimates" — true while the server estimated, and false now that
          it withholds instead. There is no figure still showing a number to qualify, so the pair
          that was held to one claim on 13 August collapses to the card's own line beside the
          em-dash, exactly as both files predicted it would. */}

                {/* KPI hero */}
                {/* KPI zone 4 — the hero row (handoff v3.2): net worth at 1.18fr beside
          Veilig-om-uit-te-geven at 1fr, gap 11px. Both remain independently hideable, so
          the grid COLLAPSES: with one of them hidden the survivor spans the full width
          rather than leaving a 1fr hole. Four states, no matrix — `net_worth` and
          `safe_to_spend` are the only toggles that reach this row. */}
                {(isVisible("net_worth") || isVisible("safe_to_spend")) && (
                  <div
                    data-board-row="kpi"
                    className={cn(
                      // 22, and this one is the owner's over hers. Her board leaves 13 between the
                      // head's last ink and the first card; he wants the head to breathe, and 22 is
                      // the value she uses herself for the air above the board, so the deviation stays
                      // inside her spacing vocabulary instead of inventing a number. Rendered at
                      // 13/18/22/26 side by side and chosen by looking. The number that lands on it is
                      // not one arithmetic gives you: the stack's own space-y is in play here too.
                      "mt-[22px] grid gap-[11px]",
                      // BOARD_PAIR_MIN (860), not lg's 1024: a wide, short screen (a foldable opened
                      // flat and held sideways, about 890-950 CSS px) has the room for both cards and
                      // not the height to stack them. Below 860 the pair stays stacked, so a portrait
                      // tablet keeps its full-width cards (e2e/wide-short-layout.spec.ts measures both sides).
                      isVisible("net_worth") && isVisible("safe_to_spend")
                        ? "min-[860px]:grid-cols-[1.18fr_1fr]"
                        : "grid-cols-1",
                    )}
                  >
                    {isVisible("net_worth") && (
                      <ErrorBoundary>
                        <CardIdProvider value="net_worth">
                          <KpiHero
                            slot="networth"
                            period={activePeriod.filter}
                            periodLabel={activePeriod.label}
                            onDrilldownType={handleDrilldownType}
                          />
                        </CardIdProvider>
                      </ErrorBoundary>
                    )}
                    {isVisible("safe_to_spend") && (
                      <ErrorBoundary>
                        <CardIdProvider value="safe_to_spend">
                          <SafeToSpendCard />
                        </CardIdProvider>
                      </ErrorBoundary>
                    )}
                  </div>
                )}

                {/* KPI zone 5 — the stat row: Inkomen · Kosten · Cashflow · Welzijn as ONE card. */}
                {isVisible("kpi_bar") && (
                  <ErrorBoundary>
                    <CardIdProvider value="kpi_bar">
                      <KpiHero
                        slot="stats"
                        period={activePeriod.filter}
                        periodLabel={activePeriod.label}
                        onDrilldownType={handleDrilldownType}
                      />
                    </CardIdProvider>
                  </ErrorBoundary>
                )}
                {/* NO visibility gate — the ORB is not a card and never becomes one. Her `kaarten.json`
            gives the assistant CARD an entry of its own (10 August) and `toestanden.json` gives the
            orb a top-level key: two objects, one permanent. Her rule when she put the card back:
            "wie de kaart verbergt houdt de ORB — die is nooit verbergbaar", which is what makes the
            card safe to switch off in the customise modal. */}
                <ErrorBoundary>
                  <AssistantOrb />
                </ErrorBoundary>

                {/* HER ORDER, from the cards modal's fixed list: KPI's · Veilig · Meldingen ·
              INZICHTEN · Snelle inzichten · dan de kaarten. Meldingen sits inside the KPI zone
              above, so these two belong here — directly under it, above everything else.
              They used to sit further down, just above the masonry, which put the whole
              transactions table between Meldingen and the card that continues its sentence. */}

                {/* Geldstroom + Uitgaveritme naast elkaar */}
                {(isVisible("cashflow") || isVisible("spend_pulse")) && (
                  <div
                    // Her measure for this row: 1.04fr beside 1fr with an 11px gutter, not two equal
                    // columns with 16. Geldstroom is the wider of the two because eight columns of names
                    // need the room; Uitgavenpatroon's strip shrinks without losing anything.
                    //
                    // They are two cards and two switches now, so the grid collapses the same way the
                    // KPI row above it does: with one of them off the survivor spans the width instead
                    // of leaving a hole where a card the reader turned off used to be.
                    //
                    // It pairs at BOARD_PAIR_MIN like the KPI row, not at xl: at 860 each card is
                    // still about 400px wide, where Money flow's names truncate inside their own
                    // columns rather than spill, and a stacked pair on a wide, short screen buried
                    // the board below the fold.
                    data-board-row="flow"
                    className={cn(
                      "grid grid-cols-1 items-stretch gap-[11px]",
                      isVisible("cashflow") &&
                        isVisible("spend_pulse") &&
                        "min-[860px]:grid-cols-[1.04fr_1fr]",
                    )}
                  >
                    {isVisible("cashflow") && (
                      <ErrorBoundary>
                        <CardIdProvider value="cashflow">
                          <CashflowWaterfall
                            period={activePeriod.filter}
                            periodLabel={activePeriod.label}
                          />
                        </CardIdProvider>
                      </ErrorBoundary>
                    )}
                    {isVisible("spend_pulse") && (
                      <ErrorBoundary>
                        <CardIdProvider value="spend_pulse">
                          <SpendPulse
                            period={activePeriod.filter}
                            periodLabel={activePeriod.label}
                          />
                        </CardIdProvider>
                      </ErrorBoundary>
                    )}
                  </div>
                )}

                {/* Transaction table — directly after cashflow */}
                {isVisible("transactions") && (
                  <>
                    <AccountsBar />
                    {/* Below the fold: its reads wait until it comes near (#2696). The placeholder
                        carries the table's id, so a drilldown still scrolls to its place. */}
                    <DeferUntilNear minHeight={480} placeholderId="transactions">
                      <CardIdProvider value="transactions">
                        <TransactionTable
                          period={txnDrilldownPeriod ?? activePeriod.filter}
                          periodLabel={activePeriod.label}
                          drilldownType={txnDrilldownType ?? undefined}
                          drilldownCategoryId={txnDrilldownCat ?? undefined}
                          drilldownSearch={txnDrilldownSearch ?? undefined}
                          onClearDrilldown={clearDrilldown}
                        />
                      </CardIdProvider>
                    </DeferUntilNear>
                  </>
                )}

                {/* Widget masonry: cards flow into 2 columns with no gaps, ordered by the config */}
                {(() => {
                  const MASONRY_WIDGETS: Record<string, React.ReactNode> = {
                    budget: (
                      <ErrorBoundary>
                        {/* No period: the card shows today's board whatever the picker says (#1255). */}
                        <BudgetOverview onDrilldownCategory={handleDrilldownCategory} />
                      </ErrorBoundary>
                    ),
                    income_sources: (
                      <ErrorBoundary>
                        <IncomeSources
                          period={activePeriod.filter}
                          periodLabel={activePeriod.label}
                        />
                      </ErrorBoundary>
                    ),
                    forecast: (
                      <ErrorBoundary>
                        <ForecastCard />
                      </ErrorBoundary>
                    ),
                    goals: (
                      <ErrorBoundary>
                        <SavingsGoalsCard />
                      </ErrorBoundary>
                    ),
                    currency: (
                      <ErrorBoundary>
                        <CurrencyExposureCard />
                      </ErrorBoundary>
                    ),
                    income_trend: (
                      <ErrorBoundary>
                        {/* The period is read for ONE thing on both of these: which month to mark on
                      the axis. Neither card follows it — a twelve-point line and a calendar-year
                      ribbon asked to show one month lose the very thing they are for — but with
                      the header on March, nothing on either card said where March was. */}
                        <IncomeExpenseTrend period={activePeriod.filter} />
                      </ErrorBoundary>
                    ),
                    subscriptions: (
                      <ErrorBoundary>
                        <SubscriptionsCard onDrilldownSearch={handleDrilldownSearch} />
                      </ErrorBoundary>
                    ),
                    category_trend: (
                      <ErrorBoundary>
                        <CategoryTrendCard period={activePeriod.filter} />
                      </ErrorBoundary>
                    ),
                    investments: (
                      <ErrorBoundary>
                        <InvestmentsWidget period={activePeriod.filter} />
                      </ErrorBoundary>
                    ),
                  };
                  const hasVisible = config.columns.flat().some((id) => isVisible(id));
                  if (!hasVisible)
                    return (
                      <div className="flex flex-col items-center justify-center py-20 text-text-muted gap-3.5">
                        <span className="text-[40px] opacity-30">⊞</span>
                        <p className="text-body">{t("dashboard.noWidgets")}</p>
                        <button
                          onClick={() => setShowCustomize(true)}
                          className="text-caption text-accent hover:underline"
                        >
                          {t("dashboard.customize.button")}
                        </button>
                      </div>
                    );
                  return (
                    <DashboardMasonryBoard
                      columns={config.columns}
                      columnCount={columnCount}
                      isVisible={isVisible}
                      // A card mounts when it comes near (#2696): at 1440x900 the board starts below the fold.
                      renderCard={(id) => (
                        <DeferUntilNear card={id}>{MASONRY_WIDGETS[id]}</DeferUntilNear>
                      )}
                      isCompact={(id) => config.compact.includes(id)}
                      onColumnsChange={handleColumnsChange}
                    />
                  );
                })()}
              </div>
            </CardDrawerProvider>
          </CardActionsProvider>
        </CompactCardsProvider>
      </RestModeProvider>
    </AccountsPanelDoorProvider>
  );
}
