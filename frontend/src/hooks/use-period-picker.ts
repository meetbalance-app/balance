"use client";

import { useEffect, useMemo, useState } from "react";
import type {
  PeriodMode,
  PeriodPickerFlyoutProps,
} from "@/components/dashboard/period-picker-flyout";
import { useSalaryPeriods, useSystemConfig, useTransactionsDateRange } from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import { ledgerBounds } from "@/lib/ledger-bounds";
import type { DashboardPeriodFilter } from "@/lib/types";
import {
  formatDate,
  formatMonthLabel,
  formatRangeDates,
  lastWholeMonths,
  toIsoDate,
} from "@/lib/utils";
import { installationToday } from "@/lib/dates";

// ── Pure month/range helpers ────────────────────────────────────────────────
// Canonical home for the "YYYY-MM" ↔ date-range conversion the period picker
// needs. The dashboard page currently keeps an equivalent inline copy (its
// period state is entangled with unrelated widgets); it can migrate to this
// hook in a follow-up so both surfaces share one implementation.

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

// ── Range stepper helpers ───────────────────────────────────────────────────
// The reports picker's «/‹/›/» stepper shifts a whole {from,to} window through
// time: ‹/› by the window's own span (the adjacent equal period), «/» by a year.

function isoParts(iso: string): [number, number, number] {
  const parts = iso.split("-").map((x) => Number.parseInt(x, 10));
  return [parts[0] ?? 0, parts[1] ?? 1, parts[2] ?? 1];
}

function lastDayOfMonth(year: number, month1: number): number {
  return new Date(year, month1, 0).getDate();
}

/** A window is calendar-aligned when it starts on the 1st and ends on a month's
 *  last day — true for every preset (This year, Last N months, a single month). */
function isMonthAligned(from: string, to: string): boolean {
  const [, , fromDay] = isoParts(from);
  const [toYear, toMonth, toDay] = isoParts(to);
  return fromDay === 1 && toDay === lastDayOfMonth(toYear, toMonth);
}

/** Shift a date by whole months. `atMonthEnd` snaps to the last day of the
 *  resulting month (for a window's end date); otherwise the day is clamped. */
function addMonthsIso(iso: string, deltaMonths: number, atMonthEnd: boolean): string {
  const [year, month, day] = isoParts(iso);
  const total = year * 12 + (month - 1) + deltaMonths;
  const newYear = Math.floor(total / 12);
  const newMonth = (total % 12) + 1;
  const newDay = atMonthEnd
    ? lastDayOfMonth(newYear, newMonth)
    : Math.min(day, lastDayOfMonth(newYear, newMonth));
  return `${newYear}-${String(newMonth).padStart(2, "0")}-${String(newDay).padStart(2, "0")}`;
}

function addDaysIso(iso: string, deltaDays: number): string {
  const [year, month, day] = isoParts(iso);
  return toIsoDate(new Date(year, month - 1, day + deltaDays));
}

function daysInclusive(from: string, to: string): number {
  const [fromYear, fromMonth, fromDay] = isoParts(from);
  const [toYear, toMonth, toDay] = isoParts(to);
  const a = Date.UTC(fromYear, fromMonth - 1, fromDay);
  const b = Date.UTC(toYear, toMonth - 1, toDay);
  return Math.round((b - a) / 86_400_000) + 1;
}

function isLastDayOfYear(iso: string): boolean {
  const [, month, day] = isoParts(iso);
  return month === 12 && day === 31;
}

/** A "year-shaped" window is a whole calendar year (Jan 1 – Dec 31) or the
 *  current year-to-date (Jan 1 – today). Both scroll between whole calendar
 *  years so `‹` on "this year" lands on the previous *full* year. */
function isYearShaped(from: string, to: string, todayIso: string): boolean {
  const [fromYear, fromMonth, fromDay] = isoParts(from);
  if (fromMonth !== 1 || fromDay !== 1) return false;
  return isLastDayOfYear(to) || (to === todayIso && fromYear === isoParts(todayIso)[0]);
}

/** Step a year-shaped window to an adjacent calendar year, capping the current
 *  year at today (so it reads as "this year so far", never a future Dec 31). */
function stepCalendarYear(
  from: string,
  dir: 1 | -1,
  todayIso: string,
): { from: string; to: string } {
  const targetYear = isoParts(from)[0] + dir;
  const isCurrentYear = targetYear === isoParts(todayIso)[0];
  return {
    from: `${targetYear}-01-01`,
    to: isCurrentYear ? todayIso : `${targetYear}-12-31`,
  };
}

/** Shift a whole {from,to} window through time. `unit:"period"` moves it by its
 *  own span (the adjacent, equal, non-overlapping window — a year → the previous
 *  year, a quarter → the previous quarter); `unit:"year"` by ±12 months for
 *  year-over-year scrolling. Year-shaped windows step between whole calendar
 *  years; other month-aligned windows step in whole months (calendar-safe, no
 *  leap-year drift); custom day ranges step by their length. */
function shiftRange(
  from: string,
  to: string,
  unit: "period" | "year",
  dir: 1 | -1,
  todayIso: string,
): { from: string; to: string } {
  if (isYearShaped(from, to, todayIso)) {
    return stepCalendarYear(from, dir, todayIso);
  }
  const aligned = isMonthAligned(from, to);
  if (unit === "year") {
    return {
      from: addMonthsIso(from, 12 * dir, false),
      to: addMonthsIso(to, 12 * dir, aligned),
    };
  }
  if (aligned) {
    const [fromYear, fromMonth] = isoParts(from);
    const [toYear, toMonth] = isoParts(to);
    const span = (toYear - fromYear) * 12 + (toMonth - fromMonth) + 1;
    return {
      from: addMonthsIso(from, span * dir, false),
      to: addMonthsIso(to, span * dir, true),
    };
  }
  const days = daysInclusive(from, to);
  return { from: addDaysIso(from, days * dir), to: addDaysIso(to, days * dir) };
}

export interface PeriodPickerController {
  /** The `{ from_date, to_date }` range the picker currently resolves to. */
  filter: DashboardPeriodFilter;
  /** Localized human label for the active period (e.g. "May 2026"). */
  label: string;
  /** Spread straight into `<PeriodPickerFlyout {...pickerProps} />`; set
   *  `triggerClassName` separately at the call site. */
  pickerProps: Omit<PeriodPickerFlyoutProps, "triggerClassName">;
}

/**
 * The stateful "brain" behind {@link PeriodPickerFlyout}: owns the period
 * selection, derives the active `{ from_date, to_date }` range + label, and
 * bundles the props the flyout needs. Reused so every surface offers the exact
 * same period options (month scrubbing incl. year jumps, custom range, salary
 * cycle, the quick-select presets, and the Periode-mode «/‹/›/» stepper that
 * scrolls the whole selected period through time).
 */
export function usePeriodPicker(initialRange?: {
  from?: string;
  to?: string;
}): PeriodPickerController {
  const t = useT();

  // Compute today once per mount; long-lived tabs pick up the real date on
  // remount rather than drifting mid-session.
  const today = useMemo(() => installationToday(), []);
  const currentMonth = toMonthValue(today);

  // Default to the range mode ("Periode") on the current year to date (Jan 1 -> today),
  // so the picker opens on a meaningful period WITH the «/‹/›/» stepper (which
  // lives in range mode here). It's "year-shaped", so ‹ jumps to the previous
  // full calendar year. Other lengths are one click away via the presets; the
  // single-month mode ("Maand") is still there too.
  const [periodMode, setPeriodMode] = useState<PeriodMode>("range");
  const [selectedMonth, setSelectedMonth] = useState(currentMonth);
  /* Seeded from the URL when there is one, so a reloaded or shared /reports opens on the period
     it names rather than on this year to date. `periodMode` already defaults to "range", so a
     seeded range resolves through the same branch as one the reader picked by hand. */
  const [customFrom, setCustomFrom] = useState(
    initialRange?.from || `${today.getFullYear()}-01-01`,
  );
  const [customTo, setCustomTo] = useState(initialRange?.to || toIsoDate(today));
  const [selectedSalaryKey, setSelectedSalaryKey] = useState<string | null>(null);

  const { data: systemConfig } = useSystemConfig();
  const salaryEnabled = systemConfig?.salary_cycle_enabled ?? false;
  const { data: salaryPeriods } = useSalaryPeriods(salaryEnabled);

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

  const activePeriod = useMemo<{ filter: DashboardPeriodFilter; label: string }>(() => {
    if (periodMode === "salary" && salaryPeriods?.length) {
      const period =
        // Non-null: the `salaryPeriods?.length` guard above ensures index 0 exists.
        salaryPeriods.find((p) => p.key === selectedSalaryKey) ?? salaryPeriods[0]!;
      return {
        filter: { from_date: period.from_date, to_date: period.to_date },
        label: t("period.salaryMonthLabel", { month: formatMonthLabel(period.key) }),
      };
    }

    if (periodMode === "month") {
      const range = monthValueToRange(selectedMonth, today);
      return {
        filter: { from_date: range.fromDate, to_date: range.toDate },
        label: formatMonthLabel(selectedMonth),
      };
    }

    const fallback = monthValueToRange(currentMonth, today);
    const rawFrom = customFrom || fallback.fromDate;
    const rawTo = customTo || fallback.toDate;
    const [fromDate, toDate] = rawFrom <= rawTo ? [rawFrom, rawTo] : [rawTo, rawFrom];
    const ranged = formatRangeDates(fromDate, toDate);

    /* ONE DAY READS AS ONE DAY (her answer of 21 September 2026 on the day presets): a link with a
       single day in it — `?from=2026-09-20&to=2026-09-20` — lands as a custom range that says
       "20 September", written in full, not "20 Sep – 20 Sep" and not "unknown". No new control;
       the existing state writing itself down correctly. */
    return {
      filter: { from_date: fromDate, to_date: toDate },
      label:
        fromDate === toDate
          ? formatDate(fromDate, "heading")
          : t("period.rangeLabel", { from: ranged.from, to: ranged.to }),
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

  const { data: dateRange } = useTransactionsDateRange();
  // ── Range stepper (Periode mode) ──────────────────────────────────────────
  const todayIso = toIsoDate(today);
  /* An empty ledger begins today (#765 §4): no month before today to step into, no day before
     today to name — `ledger-bounds.ts` is the one reading all three period surfaces share. */
  const { earliestMonth, earliestDate, canGoPrevMonth } = ledgerBounds(
    dateRange,
    selectedMonth,
    todayIso,
  );

  const canGoNextMonth = selectedMonth < currentMonth;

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

  // The stepper acts on the ordered custom range (from ≤ to).
  const [rangeLo, rangeHi] =
    customFrom <= customTo ? [customFrom, customTo] : [customTo, customFrom];
  // Stop at the data bounds: no scrolling before the earliest transaction or
  // into the future (a period already reaching today can't step forward).
  const canRangeStepBack = rangeLo > earliestDate;
  const canRangeStepForward = rangeHi < todayIso;

  const applyRangeStep = (unit: "period" | "year", dir: 1 | -1) => {
    const next = shiftRange(rangeLo, rangeHi, unit, dir, todayIso);
    setPeriodMode("range");
    setCustomFrom(next.from);
    setCustomTo(next.to);
  };

  return {
    filter: activePeriod.filter,
    label: activePeriod.label,
    pickerProps: {
      periodMode,
      selectedMonth,
      customFrom,
      customTo,
      selectedSalaryKey,
      activeLabel: activePeriod.label,
      canGoPrevMonth,
      canGoNextMonth,
      earliestMonth,
      currentMonth,
      earliestDate,
      today: todayIso,
      salaryEnabled,
      salaryPeriods,
      salaryIndex,
      setPeriodMode,
      setSelectedMonth,
      setCustomFrom,
      setCustomTo,
      setSelectedSalaryKey,
      applyCurrentMonth,
      applyPreviousMonth,
      applyLastMonths,
      applyThisWeek,
      formatMonthLabel,
      shiftMonthValue,
      rangeStepper: {
        onStep: applyRangeStep,
        canStepBack: canRangeStepBack,
        canStepForward: canRangeStepForward,
      },
    },
  };
}
