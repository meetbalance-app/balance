"use client";

import { useState } from "react";
import { cn, formatDate } from "@/lib/utils";
import { installationToday } from "@/lib/dates";
import { CalendarClock, ChevronRight } from "lucide-react";
import {
  useSystemConfig,
  useUpdateSystemConfig,
  useCategories,
  useCategoryName,
  useIncomeActiveCategories,
  useRecurringExpenses,
  useSalaryDetection,
} from "@/hooks/use-api";
import { SectionCard, Toast } from "../section-card";
import { useSettingsTopicState } from "../settings-chrome";
import { SettingsWorking } from "../settings-working";
import { useT } from "@/lib/i18n/context";
import { Toggle } from "@/components/ui/toggle";
import { CategoryMultiPickerButton } from "@/components/dashboard/category-picker";
import type { RecurringExpense } from "@/lib/types";
import { SettingsHelp } from "../settings-help";
import { useFixedSetting } from "../fixed-setting";

function Switch({
  checked,
  onChange,
  label,
  disabled,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label: string;
  disabled?: boolean;
}) {
  return <Toggle checked={checked} onChange={onChange} label={label} disabled={disabled} />;
}

/** The line under a control the operator set in the environment (#2331). */
function FixedNote({ text }: { text: string | undefined }) {
  return text ? <p className="mt-0.5 text-[11.5px] text-text-muted">{text}</p> : null;
}

const ISO_DAY = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

/**
 * The financial month as it is running right now: from this cycle's anchor to the day before the
 * next one.
 *
 * THE ANCHOR IS `effective_day`, NOT `salary_day`. The backend resolves the anchor from the
 * detected profile and only falls back to the stored day (`salary_cycle.py` → `resolve_anchor`),
 * so a panel computing the boundary from `salary_day` would draw a different month than the one
 * the dashboard groups by whenever detection is on — which is the default.
 *
 * The end is deliberately the FORWARD one. `GET /salary-periods` clamps the current period's
 * `to_date` to today, because it reports what has happened; this block says what the month IS,
 * so it runs to the day before the next anchor.
 * @internal Test seam (#1560): salary-cycle-window.test.ts reads the window without the screen.
 */
export function currentCycle(anchorDay: number, today: Date): { start: Date; end: Date } {
  const clamp = (year: number, monthIndex: number) => {
    const lastOfMonth = new Date(year, monthIndex + 1, 0).getDate();
    return new Date(year, monthIndex, Math.min(anchorDay, lastOfMonth));
  };
  const thisMonthAnchor = clamp(today.getFullYear(), today.getMonth());
  const start =
    today >= thisMonthAnchor ? thisMonthAnchor : clamp(today.getFullYear(), today.getMonth() - 1);
  const nextAnchor = clamp(start.getFullYear(), start.getMonth() + 1);
  const end = new Date(nextAnchor);
  end.setDate(end.getDate() - 1);
  return { start, end };
}

/**
 * THE UITWERKING — the fourth shape, and the one that says what the setting above it MEANS in
 * the reader's own month: the financial month as it is running now, with the fixed costs that
 * land inside it.
 *
 * It renders only when the cycle is on. With it off there is no financial month to draw — the
 * dashboard groups by calendar month — and a bar drawn anyway would describe a state the reader
 * has switched off.
 */
function SalaryCycleWorking({
  enabled,
  cycle,
  recurring,
}: {
  enabled: boolean;
  /* THE PERIOD ARRIVES WORKED OUT, rather than the anchor day it is worked out from. The card's
     own state line says the same months at the top of the panel, and two calls to `currentCycle`
     with two `new Date()`s can straddle local midnight and disagree — a block contradicting the
     line 600px above it is worse than either being slightly stale. */
  cycle: { start: Date; end: Date } | null;
  recurring: RecurringExpense[];
}) {
  const t = useT();
  if (!enabled || !cycle) return null;

  const { start, end } = cycle;

  // The bar spans whole calendar months either side, so the cycle reads as the band it is —
  // straddling two months is the entire point of the setting.
  const barStart = new Date(start.getFullYear(), start.getMonth(), 1);
  const barEnd = new Date(end.getFullYear(), end.getMonth() + 1, 0);
  const span = barEnd.getTime() - barStart.getTime();
  const pct = (d: Date) => ((d.getTime() - barStart.getTime()) / span) * 100;

  // `is_fixed_cost` is the flag the recurring set already carries for "vaste last"; a charge with
  // no next date cannot be placed on a bar, so it is counted in neither total.
  const fixed = recurring.filter((r) => r.is_active && r.is_fixed_cost && r.next_expected_date);
  const dated = fixed
    .map((r) => ({ label: r.label, date: new Date(`${r.next_expected_date}T00:00:00`) }))
    .filter((r) => !Number.isNaN(r.date.getTime()) && r.date >= barStart && r.date <= barEnd);
  const inside = dated.filter((r) => r.date >= start && r.date <= end);
  /* THE SECOND HALF OF HER LEAD — *"Drie van je vijf vaste lasten vallen er samen in; de huur valt
     net in de volgende."* The bar has drawn the dots since it was built and the sentence beside it
     stopped after four words, so the reader had to count circles to learn what the sentence was
     about. Both numbers are already here; the only thing added is the first charge that falls
     AFTER the cycle, which is the one her clause names — and it is named only when there is one. */
  const justAfter = dated
    .filter((r) => r.date > end)
    .sort((a, b) => a.date.getTime() - b.date.getTime())[0];

  return (
    <SettingsWorking
      className="mt-4"
      control={<p className="label-micro">{t("settings.workingTitle")}</p>}
      answer={`${formatDate(ISO_DAY(start), "row")} – ${formatDate(ISO_DAY(end), "row")}`}
      aside={
        /* HER PANEL 4 DRAWS A MONTH, NOT A PROGRESS BAR, and the difference is what the figure is
          for. It stood under the sentence as a 6px pill washed with `bg-accent/30` — thirty per
          cent of the INK token, so the cycle rendered DARKER than the trough it lay in and the
          whole drawing read as a flat grey stripe. Hers is a 36px plate with a hairline, and the
          cycle inside it is LIGHTER with a stronger hairline: figure over ground, the way round
          a month reads.

          Every value she names already existed as a token, which is why this is a class swap and
          not a palette decision: `--c-accent-soft` is #EDE7DC in light and #2A2721 in dark — her
          two plate values to the byte — and `--c-border-strong` is her #D1CBBC and #313B47.

          It also moves out of `children` and into `aside`, which is the prop built for exactly
          this: her markup puts answer and lead in a left column and the bar and its axis in a
          right one, bottom-aligned, 34px apart. `sync-settings.tsx:341` already does it. */
        <div>
          <div className="relative h-9 rounded-input border border-border bg-bg-elevated">
            <div
              className="absolute -inset-y-px rounded-input border border-border-strong bg-accent-soft"
              style={{ left: `${pct(start)}%`, right: `${100 - pct(end)}%` }}
            />
            {dated.map((r) => (
              <span
                key={`${r.label}-${r.date.getTime()}`}
                title={r.label}
                className={cn(
                  "absolute top-1/2 h-2 w-2 -translate-x-1/2 -translate-y-1/2 rounded-full",
                  /* `bg-meter-neutral` stood here and is not a class this repo has — it is in
                    neither `tailwind.config.js` nor `globals.css`, so the dots for a charge
                    OUTSIDE the cycle were painting no ground at all and were invisible. The two
                    other call sites of this token spell it out the long way (`mobile-ui.tsx:142`,
                    `kpi-hero.tsx:556`) because that is the only form that works. Nothing reported
                    it: an unknown utility is not an error, it is simply no CSS. */
                  r.date >= start && r.date <= end
                    ? "bg-accent"
                    : "bg-[color:rgb(var(--c-meter-neutral))]",
                )}
                style={{ left: `${pct(r.date)}%` }}
              />
            ))}
          </div>
          {/* Her axis is a micro-label — 9px, uppercase, muted — where this read as ordinary
            11.5px prose. `check-micro-label.mjs` names this exact case in its own "what it
            cannot see": whether an eyebrow in sentence case IS a micro-label is a design
            question, not a fact in a class list. Her panel answers it. */}
          <div className="mt-1.5 flex items-baseline justify-between gap-3">
            <span className="label-micro-9">{formatDate(ISO_DAY(barStart), "row")}</span>
            {dated.length > 0 ? (
              <span className="label-micro-9 text-text-secondary">
                {t("settings.salary.cycleFixedCosts", {
                  inside: inside.length,
                  total: dated.length,
                })}
              </span>
            ) : null}
            <span className="label-micro-9">{formatDate(ISO_DAY(barEnd), "row")}</span>
          </div>
        </div>
      }
    >
      {t("settings.salary.cycleLead")}
      {fixed.length > 0 ? (
        <>
          {" "}
          {t("settings.salary.cycleFixed", { count: inside.length, total: fixed.length })}
          {justAfter ? <> {t("settings.salary.cycleNext", { name: justAfter.label })}</> : null}
        </>
      ) : null}
    </SettingsWorking>
  );
}

export function SalaryCycleSection() {
  const t = useT();
  /* ABOVE `if (!config) return null;` — every hook in this component must be, and that early
     return sits between this block and both call sites. */
  const catName = useCategoryName();
  const { data: config } = useSystemConfig();
  const { data: categories } = useCategories();
  const { data: incomeCats } = useIncomeActiveCategories(12);
  const { data: detection } = useSalaryDetection();
  const { data: recurring } = useRecurringExpenses();
  const update = useUpdateSystemConfig();
  const fixedBy = useFixedSetting();
  const [draft, setDraft] = useState<{
    salary_cycle_enabled?: boolean;
    salary_day_auto?: boolean;
    salary_day?: number;
    salary_detect_window_days?: number;
    forecast_income_category_ids?: string;
    forecast_income_auto?: boolean;
  }>({});
  // `{kind, text}`, not a bare string: this card drew the FAILURE text inside a green
  // success toast, so "something went wrong" arrived in the colour that means it did not.
  // `enable-banking.tsx` has carried the two-field shape since it was written.
  const [msg, setMsg] = useState<{ kind: "ok" | "error"; text: string } | null>(null);

  /* THE MONTH AS IT IS RUNNING — her panels 28c and 30, and it is worked out ONCE, here, then
     handed both to the state and to the uitwerking at the foot of the panel.

     THE ANCHOR IS `effective_day` FIRST. With detection on — the default — the backend resolves
     the anchor from the detected profile and only then falls back to the stored day, so a period
     computed from `salary_day` would draw a different month than the dashboard does.
     ABOVE THE EARLY RETURN, because every hook must be. */
  const cycleEnabled = draft.salary_cycle_enabled ?? config?.salary_cycle_enabled ?? false;
  const cycleAnchor = detection?.effective_day ?? draft.salary_day ?? config?.salary_day ?? 0;
  const cycle = cycleEnabled && cycleAnchor ? currentCycle(cycleAnchor, installationToday()) : null;
  useSettingsTopicState(
    cycle
      ? {
          value: `${formatDate(ISO_DAY(cycle.start), "row")} – ${formatDate(ISO_DAY(cycle.end), "row")}`,
          line: t("settings.salary.stateThisMonth"),
        }
      : null,
  );

  if (!config) return null;

  const enabled = draft.salary_cycle_enabled ?? config.salary_cycle_enabled;
  const auto = draft.salary_day_auto ?? config.salary_day_auto;
  const salaryDay = draft.salary_day ?? config.salary_day;
  const forecastIncomeCatIds =
    draft.forecast_income_category_ids ?? config.forecast_income_category_ids ?? "";
  /* `?? true` matches the backend default (`config.py` FORECAST_INCOME_AUTO = True) and only
     bites on a config cached from before the field existed. Defaulting the other way would
     show live chips over a backend that is in fact choosing the set itself. */
  const forecastAuto = draft.forecast_income_auto ?? config.forecast_income_auto ?? true;
  const detectWindow = draft.salary_detect_window_days ?? config.salary_detect_window_days;
  const dirty = Object.entries(draft).some(
    ([k, val]) =>
      val !== undefined && val !== (config[k as keyof typeof config] as number | boolean | string),
  );

  const detectedDay = detection?.detected ? detection.detected_day : null;

  const selectedIds = new Set(
    forecastIncomeCatIds
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean),
  );

  // Only categories that actually received money (positive, non-internal) in the
  // last 12 months — plus any already-selected category, so it can still be
  // unticked even if it had no recent income.
  const incomeActive = (incomeCats ?? []).filter(
    (c) => !c.is_archived && !c.is_excluded_from_cashflow,
  );
  const activeIds = new Set(incomeActive.map((c) => c.id));
  const selectedExtra = (categories ?? []).filter(
    (c) => selectedIds.has(c.id) && !activeIds.has(c.id) && !c.is_archived,
  );
  /* SORTED ON WHAT THE READER SEES. The labels below are resolved by id, so ordering on the raw
     database name would put a Dutch list in English alphabetical order — the same list, sorted by
     words nobody is reading. */
  const visibleCats = [...incomeActive, ...selectedExtra].sort((a, b) =>
    catName(a.id, a.name).localeCompare(catName(b.id, b.name)),
  );

  async function save() {
    setMsg(null);
    try {
      await update.mutateAsync(draft);
      setDraft({});
      setMsg({ kind: "ok", text: t("settings.salary.saved") });
    } catch {
      setMsg({ kind: "error", text: t("common.actionFailed") });
    }
  }

  return (
    <SectionCard
      help={<SettingsHelp topic="salary-cycle" />}
      icon={CalendarClock}
      title={t("settings.salary.title")}
      description={t("settings.salary.explainer")}
    >
      {/* Enable the salary cycle — the one genuine preference (it reshapes every period). */}
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-sm font-medium text-text-primary">
            {t("settings.salary.enableLabel")}
          </p>
          <p className="text-[11.5px] text-text-muted mt-0.5">{t("settings.salary.enableHint")}</p>
          <FixedNote text={fixedBy("salary_cycle_enabled")} />
        </div>
        <Switch
          checked={enabled}
          onChange={(v) => setDraft((d) => ({ ...d, salary_cycle_enabled: v }))}
          label={t("settings.salary.enableLabel")}
          disabled={!!fixedBy("salary_cycle_enabled")}
        />
      </div>

      {/* Salary day — auto-detected from history, with a tucked-away manual override. */}
      <div className="mt-4 pt-4 border-t border-border">
        <div className="flex items-center justify-between gap-3">
          <label className="text-xs font-medium text-text-secondary">
            {t("settings.salary.dayLabel")}
          </label>
          <div className="flex items-center gap-2">
            <span className="text-[11.5px] text-text-muted">
              {t("settings.salary.autoDetectLabel")}
            </span>
            <Switch
              checked={auto}
              onChange={(v) =>
                setDraft((d) => ({
                  ...d,
                  salary_day_auto: v,
                  ...(v === false && detectedDay != null ? { salary_day: detectedDay } : {}),
                }))
              }
              label={t("settings.salary.autoDetectLabel")}
              disabled={!!fixedBy("salary_day_auto", "salary_day")}
            />
          </div>
        </div>
        <FixedNote text={fixedBy("salary_day_auto", "salary_day")} />
        {auto ? (
          detectedDay != null ? (
            <div className="mt-2 flex items-baseline gap-2">
              <span className="tabular text-2xl font-semibold text-text-primary">
                {detectedDay}
              </span>
              <span className="text-[11.5px] text-text-muted">
                {t("settings.salary.detectedFrom", { months: detection?.months_observed ?? 0 })}
              </span>
            </div>
          ) : (
            <p className="mt-2 text-[11.5px] text-text-muted">
              {t("settings.salary.notDetectedYet", { day: detection?.effective_day ?? salaryDay })}
            </p>
          )
        ) : (
          <input
            type="number"
            min={1}
            max={31}
            disabled={!!fixedBy("salary_day")}
            value={salaryDay}
            onChange={(e) =>
              setDraft((d) => ({ ...d, salary_day: Number.parseInt(e.target.value || "0", 10) }))
            }
            className="mt-2 w-full text-sm bg-bg-elevated border border-border rounded-input px-3 py-2 focus:border-brand focus:outline-none tabular"
          />
        )}
      </div>

      <div className="mt-4 pt-4 border-t border-border">
        <div className="flex items-start justify-between gap-3">
          <label className="text-xs font-medium text-text-secondary">
            {t("settings.salary.forecastIncomeCatLabel")}
          </label>
          {/* FORECAST_INCOME_AUTO. It was in DB_MANAGED_KEYS with no control and no API path at
            all, so the behaviour it governs could only be reached by editing .env. With it on the
            backend picks the set and the chips below say nothing the reader can act on — so they
            dim and stop responding rather than pretending to be a choice. That also makes the
            empty selection a VISIBLE state instead of a hidden side effect, which is what
            `forecastIncomeCatHint` has always described in words. */}
          <div className="flex shrink-0 items-center gap-2">
            <span className="text-[11.5px] text-text-muted">
              {t("settings.salary.forecastIncomeAutoLabel")}
            </span>
            <Switch
              checked={forecastAuto}
              onChange={(v) => setDraft((d) => ({ ...d, forecast_income_auto: v }))}
              label={t("settings.salary.forecastIncomeAutoLabel")}
              disabled={!!fixedBy("forecast_income_auto", "forecast_income_category_ids")}
            />
          </div>
        </div>
        <FixedNote text={fixedBy("forecast_income_auto", "forecast_income_category_ids")} />
        <p className="text-[11.5px] text-text-muted mb-3 mt-1">
          {t("settings.salary.forecastIncomeCatHint")}
        </p>
        {/* HER MULTI-SELECT — answer A2 of 24 September 2026: the one category picker with ticks,
          where a grid of toggle chips stood. Klaar only fills the draft; Save still commits it.
          A parent's tick is the parent alone (the owner, 24 September 2026): a family ticked in
          one go would move the forecast's income without the reader seeing which categories. */}
        {visibleCats.length > 0 && (
          <CategoryMultiPickerButton
            categories={visibleCats}
            family={false}
            value={[...selectedIds]}
            onChange={(ids) =>
              setDraft((d) => ({ ...d, forecast_income_category_ids: ids.join(",") }))
            }
            placeholder={t("categorize.pickerTitle")}
            disabled={forecastAuto || !!fixedBy("forecast_income_category_ids")}
            className="flex h-9 w-full max-w-[320px] items-center justify-between gap-2 rounded-input border border-border bg-bg-elevated px-3 text-xs text-text-primary transition-colors hover:border-border-strong disabled:opacity-[var(--disabled-opacity)]"
          />
        )}
      </div>

      {/* SALARY_DETECT_WINDOW_DAYS — 0..15, the bounds the backend already enforces on write
        (`SystemConfigUpdate`, ge=0/le=15). It is a TOLERANCE either side of the expected salary
        day, used to find the actual deposit — not a look-back period, which is what the first
        draft of this panel called it. While auto-detect is on it does nothing at all: the
        detected profile brings its own window, so the field dims rather than promising a
        setting that has no effect. */}
      <details className="group mt-4 pt-4 border-t border-border">
        <summary className="flex cursor-pointer select-none items-center gap-1 text-xs font-medium text-text-secondary list-none [&::-webkit-details-marker]:hidden">
          <ChevronRight size={13} className="transition-transform group-open:rotate-90" />
          {t("common.advanced")}
          <span className="text-text-muted font-normal">
            {" — "}
            {t("settings.salary.detectWindowLabel")}
          </span>
        </summary>
        <div className={cn("mt-3", auto && "opacity-[var(--disabled-opacity)]")}>
          <label className="text-xs font-medium text-text-secondary mb-1 block">
            {t("settings.salary.detectWindowLabel")}
          </label>
          <input
            type="number"
            min={0}
            max={15}
            disabled={auto || !!fixedBy("salary_detect_window_days")}
            value={detectWindow}
            onChange={(e) =>
              setDraft((d) => ({
                ...d,
                salary_detect_window_days: Number.parseInt(e.target.value || "0", 10),
              }))
            }
            className="w-full text-sm bg-bg-elevated border border-border rounded-input px-3 py-2 focus:border-brand focus:outline-none tabular"
          />
          <p className="text-[11.5px] text-text-muted mt-1">
            {auto
              ? t("settings.salary.detectWindowAutoHint")
              : t("settings.salary.detectWindowHint")}
          </p>
          <FixedNote text={fixedBy("salary_detect_window_days")} />
        </div>
      </details>

      <SalaryCycleWorking enabled={cycleEnabled} cycle={cycle} recurring={recurring ?? []} />

      {msg && (
        <div className="mt-3">
          <Toast kind={msg.kind}>{msg.text}</Toast>
        </div>
      )}
      <div className="flex justify-end pt-3 mt-3 border-t border-border">
        <button
          onClick={save}
          disabled={!dirty || update.isPending}
          className={cn(
            "btn-primary text-sm disabled:opacity-[var(--disabled-opacity)] w-full sm:w-auto",
            update.isPending && "is-waiting",
          )}
        >
          {/* Her house rule B of 17 September: no diskette on a settings button. */}
          {t("settings.save")}
        </button>
      </div>
    </SectionCard>
  );
}
