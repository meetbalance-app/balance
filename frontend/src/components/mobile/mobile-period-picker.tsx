"use client";

import { useState } from "react";
import { Calendar, ChevronLeft, ChevronRight, Check } from "lucide-react";
import { useT } from "@/lib/i18n/context";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { installationToday } from "@/lib/dates";
import { cn, lastWholeMonths } from "@/lib/utils";
import { BottomSheet, THUMB_HEIGHT } from "@/components/mobile/mobile-ui";

type PresetKey = "this_month" | "last_month" | "last_3m" | "ytd" | "last_12m";
export type PeriodSel =
  { mode: "month"; year: number; month: number } | { mode: "preset"; key: PresetKey };

export type ResolvedPeriod = { from_date: string; to_date: string; label: string };

const iso = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const monthLabel = (year: number, month: number) =>
  new Intl.DateTimeFormat(getActiveBcp47(), { month: "long", year: "numeric" }).format(
    new Date(year, month, 1),
  );

export function defaultPeriod(): PeriodSel {
  const now = installationToday();
  return { mode: "month", year: now.getFullYear(), month: now.getMonth() };
}

function presetLabel(t: (k: string) => string, key: PresetKey): string {
  return t(`mobile.period.${key}`);
}

/**
 * The last day a month's figures may cover — TODAY when that month is the one we are in.
 *
 * THE TWO SCREENS WERE ASKING DIFFERENT QUESTIONS AND CALLING BOTH "August". The desktop has
 * capped the current month at today since it was written (`dashboard-page.tsx`,
 * `monthValueToRange`: `toDate: isCurrentMonth ? today : endOfMonth`); the phone ran to the last
 * day of the month regardless. On the 3rd that is a 31-day window of which 28 days have not
 * happened — so every per-period figure on the phone was divided by, compared against, or drawn
 * across three weeks of future, and the two screens disagreed about the same named month.
 *
 * Only the CURRENT month is capped, exactly as the desktop does it: a closed past month is
 * complete, and a month wholly ahead of today keeps its own bounds rather than collapsing to a
 * range that ends before it starts.
 */
function monthEnd(year: number, month: number, now: Date): Date {
  const endOfMonth = new Date(year, month + 1, 0);
  const isCurrentMonth = year === now.getFullYear() && month === now.getMonth();
  return isCurrentMonth ? now : endOfMonth;
}

export function resolvePeriod(sel: PeriodSel, t: (k: string) => string): ResolvedPeriod {
  const now = installationToday();
  if (sel.mode === "month") {
    const from = new Date(sel.year, sel.month, 1);
    const to = monthEnd(sel.year, sel.month, now);
    return { from_date: iso(from), to_date: iso(to), label: monthLabel(sel.year, sel.month) };
  }
  switch (sel.key) {
    case "last_month": {
      const from = new Date(now.getFullYear(), now.getMonth() - 1, 1);
      const to = new Date(now.getFullYear(), now.getMonth(), 0);
      return {
        from_date: iso(from),
        to_date: iso(to),
        label: monthLabel(from.getFullYear(), from.getMonth()),
      };
    }
    case "last_3m": {
      // Through the board's one definition of "the last N whole months". `last_month` above is
      // NOT one of these: it is a single CLOSED month with its own end date, and it builds the
      // Date it labels itself with.
      return {
        from_date: lastWholeMonths(3, now),
        to_date: iso(now),
        label: presetLabel(t, "last_3m"),
      };
    }
    case "ytd": {
      const from = new Date(now.getFullYear(), 0, 1);
      return { from_date: iso(from), to_date: iso(now), label: presetLabel(t, "ytd") };
    }
    case "last_12m": {
      return {
        from_date: lastWholeMonths(12, now),
        to_date: iso(now),
        label: presetLabel(t, "last_12m"),
      };
    }
    case "this_month":
    default: {
      const from = new Date(now.getFullYear(), now.getMonth(), 1);
      // Month-to-date, like the month stepper above and like the desktop. `last_month` a few
      // cases up is deliberately NOT capped: it is a closed month and it is already over.
      const to = monthEnd(now.getFullYear(), now.getMonth(), now);
      return {
        from_date: iso(from),
        to_date: iso(to),
        label: monthLabel(now.getFullYear(), now.getMonth()),
      };
    }
  }
}

const PRESETS: PresetKey[] = ["this_month", "last_month", "last_3m", "ytd", "last_12m"];

/** Period pill + bottom-sheet picker (month stepper + presets). */
export function MobilePeriodPill({
  sel,
  onChange,
}: {
  sel: PeriodSel;
  onChange: (s: PeriodSel) => void;
}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const resolved = resolvePeriod(sel, t);

  // The month shown in the stepper (defaults to current month when on a preset).
  const now = installationToday();
  const stepYear = sel.mode === "month" ? sel.year : now.getFullYear();
  const stepMonth = sel.mode === "month" ? sel.month : now.getMonth();
  const stepBy = (delta: number) => {
    const d = new Date(stepYear, stepMonth + delta, 1);
    onChange({ mode: "month", year: d.getFullYear(), month: d.getMonth() });
  };
  const isCurrentMonthAhead =
    stepYear > now.getFullYear() || (stepYear === now.getFullYear() && stepMonth >= now.getMonth());

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className={`flex items-center gap-1.5 bg-bg-surface border border-border rounded-full px-3 py-[7px] shadow-soft text-[11.5px] font-semibold ${THUMB_HEIGHT}`}
      >
        <Calendar size={14} strokeWidth={1.9} className="text-text-muted" />
        {resolved.label}
      </button>
      <BottomSheet open={open} onClose={() => setOpen(false)} title={t("mobile.period.title")}>
        {/* month stepper */}
        <div className="flex items-center justify-between bg-bg-surface border border-border rounded-2xl px-2 py-2 mb-3">
          <button
            type="button"
            onClick={() => stepBy(-1)}
            aria-label={t("mobile.period.prev")}
            className="w-9 h-9 rounded-full flex items-center justify-center text-text-secondary hover:bg-bg-elevated"
          >
            <ChevronLeft size={20} strokeWidth={2.1} />
          </button>
          <span className="text-[17px] font-semibold">{monthLabel(stepYear, stepMonth)}</span>
          <button
            type="button"
            disabled={isCurrentMonthAhead}
            onClick={() => stepBy(1)}
            aria-label={t("mobile.period.next")}
            className="w-9 h-9 rounded-full flex items-center justify-center text-text-secondary hover:bg-bg-elevated disabled:opacity-[var(--disabled-opacity)]"
          >
            <ChevronRight size={20} strokeWidth={2.1} />
          </button>
        </div>
        <div className="flex flex-col gap-1">
          {PRESETS.map((key) => {
            const active =
              sel.mode === "preset"
                ? sel.key === key
                : key === "this_month" &&
                  stepYear === now.getFullYear() &&
                  stepMonth === now.getMonth();
            return (
              <button
                key={key}
                type="button"
                onClick={() => {
                  // "THIS MONTH" IS A PRESET, NOT THE MONTH IT WAS PICKED IN (#529). Choosing it
                  // stored `{mode:"month", year, month}` — the month resolved once, at the moment
                  // of the tap — so a reader who picked it in August still saw August in
                  // September, under a label that said This month. `resolvePeriod` has always
                  // followed the clock for this key; only the button pinned it.
                  onChange({ mode: "preset", key });
                  setOpen(false);
                }}
                className={cn(
                  "w-full flex items-center justify-between h-[46px] px-3.5 rounded-xl text-[13px] font-semibold text-left",
                  active ? "bg-bg-elevated text-text-primary" : "text-text-secondary",
                )}
              >
                {presetLabel(t, key)}
                {active && <Check size={16} className="text-accent" />}
              </button>
            );
          })}
        </div>
      </BottomSheet>
    </>
  );
}
