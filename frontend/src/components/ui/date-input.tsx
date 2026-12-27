"use client";

import { useState, useRef, useCallback } from "react";
import { createPortal } from "react-dom";
import { ChevronLeft, ChevronRight, ChevronDown, Calendar } from "lucide-react";
import {
  format,
  parseISO,
  isValid,
  startOfMonth,
  endOfMonth,
  eachDayOfInterval,
  getDay,
  addMonths,
  subMonths,
  isSameDay,
  isBefore,
  isAfter,
  getMonth,
  getYear,
} from "date-fns";
import { nl, enUS, de, fr } from "date-fns/locale";
import type { Locale } from "date-fns";
import { cn, formatDate, monthLabel, toIsoDate } from "@/lib/utils";
import { installationToday } from "@/lib/dates";
import { getActiveLanguageTag, getWeekStartDay } from "@/lib/i18n/runtime";
import { useDismissable } from "@/lib/use-dismissable";

/** Map BCP-47 language tag to a date-fns locale object. Falls back to enUS. */
function getDateFnsLocale(): Locale {
  const lang = getActiveLanguageTag().slice(0, 2).toLowerCase();
  if (lang === "nl") return nl;
  if (lang === "de") return de;
  if (lang === "fr") return fr;
  return enUS;
}

/** Abbreviated weekday labels in the active locale, from `weekStart` (0 = Sunday, 1 = Monday):
 *  the installation's country decides which day a week starts on (#1799) — Monday in the
 *  Netherlands, Sunday in the United States. */
function getWeekdayLabels(locale: Locale, weekStart: number): string[] {
  // 2024-01-07 is a Sunday, day 0 of `getDay()`.
  return Array.from({ length: 7 }, (_, i) =>
    format(new Date(2024, 0, 7 + weekStart + i), "EEE", { locale }),
  );
}

/**
 * Month labels (January-December) in the active locale, WRITTEN OUT.
 *
 * `"MMM"` until 12 September 2026, which put "sep." in the chooser while the pill above it read
 * "september 2026" — the trigger was fixed on her ruling of that morning ("januari 2026, niet
 * jan") and the twelve cells behind it were not. The owner found it the same afternoon, which is
 * what a half-applied rule looks like from the outside: the control disagrees with itself.
 *
 * The grid drops from four columns to three to pay for the width. That is the whole cost — a full
 * name at 11.5px is about as wide as two abbreviated ones, so three of them come to the same panel.
 */
function getMonthLabels(locale: Locale): string[] {
  return Array.from({ length: 12 }, (_, i) => format(new Date(2000, i, 1), "MMMM", { locale }));
}

function yearGridStartFor(year: number): number {
  return year - 5;
}

interface DateInputProps {
  value: string; // ISO "YYYY-MM-DD" for mode=day, "YYYY-MM" for mode=month
  onChange: (value: string) => void;
  mode?: "day" | "month";
  min?: string;
  max?: string;
  className?: string;
  "aria-label"?: string;
  disabled?: boolean;
  /**
   * What an empty field says in place of the dash — and, when given, the way back to it: a row
   * under the day calendar that empties a set date. Her answer A4 of 24 September 2026 draws the
   * goal's date with an empty state, "Geen datum", which this field could print but never return to.
   */
  emptyLabel?: string;
  /** The trigger, for a caller that has to put the focus on it — a refused date. */
  focusRef?: React.RefObject<HTMLButtonElement | null>;
  /** The refusal under the field. A button carries no `aria-invalid`; the sentence names it. */
  "aria-describedby"?: string;
}

export function DateInput({
  value,
  onChange,
  mode = "day",
  min,
  max,
  className,
  "aria-label": ariaLabel,
  disabled,
  emptyLabel,
  focusRef,
  "aria-describedby": ariaDescribedBy,
}: DateInputProps) {
  const locale = getDateFnsLocale();
  const weekStart = getWeekStartDay();
  const weekdays = getWeekdayLabels(locale, weekStart);
  const monthLabels = getMonthLabels(locale);
  // The installation's day, not the browser's (#2118): what the picker opens on and marks as today.
  const today = installationToday();
  const initialYear = (() => {
    if (value) {
      const y = parseInt(value.slice(0, 4), 10);
      if (!isNaN(y)) return y;
    }
    return today.getFullYear();
  })();
  const [open, setOpen] = useState(false);
  const [viewYear, setViewYear] = useState<number>(initialYear);
  const [viewDate, setViewDate] = useState<Date>(() => {
    const parsed = value ? parseISO(mode === "month" ? `${value}-01` : value) : null;
    return parsed && isValid(parsed) ? startOfMonth(parsed) : startOfMonth(today);
  });
  const [dayViewMode, setDayViewMode] = useState<"calendar" | "year" | "month">("calendar");
  const [yearGridStart, setYearGridStart] = useState<number>(() => yearGridStartFor(initialYear));
  const [dropPos, setDropPos] = useState<{
    top: number;
    left: number;
    width: number;
    mobile: boolean;
  } | null>(null);
  const ownBtnRef = useRef<HTMLButtonElement>(null);
  const btnRef = focusRef ?? ownBtnRef;
  const calendarRef = useRef<HTMLDivElement>(null);

  // For day mode: selected = full date; for month mode: selected = first day of selected month
  const selected = value ? parseISO(mode === "month" ? `${value}-01` : value) : null;
  const selectedValid = selected && isValid(selected) ? selected : null;

  const minDate = min ? parseISO(mode === "month" ? `${min}-01` : min) : null;
  const maxDate = max ? parseISO(mode === "month" ? `${max}-01` : max) : null;

  const isYearDisabled = useCallback(
    (year: number) => {
      if (minDate && year < getYear(minDate)) return true;
      if (maxDate && year > getYear(maxDate)) return true;
      return false;
    },
    [minDate, maxDate],
  );

  const isMonthDisabledInDayMode = useCallback(
    (year: number, monthIdx: number) => {
      const start = new Date(year, monthIdx, 1);
      const end = endOfMonth(start);
      if (minDate && isBefore(end, minDate)) return true;
      if (maxDate && isAfter(start, maxDate)) return true;
      return false;
    },
    [minDate, maxDate],
  );

  // Reposition on open
  const openCalendar = useCallback(
    (e: React.MouseEvent) => {
      e.stopPropagation();
      if (disabled) return;
      if (!btnRef.current) return;
      const rect = btnRef.current.getBoundingClientRect();
      const mobile = window.innerWidth < 640;

      const calH = mode === "month" ? 260 : 360;
      const edge = 8;
      const width = mobile ? Math.max(260, Math.min(window.innerWidth - edge * 2, 420)) : 260;
      const left = Math.min(Math.max(rect.left, edge), window.innerWidth - width - edge);
      const belowTop = rect.bottom + 6;
      const top =
        belowTop + calH > window.innerHeight - edge
          ? Math.max(edge, rect.top - calH - 6)
          : belowTop;
      setDropPos({ top, left, width, mobile });

      const baseDate = selectedValid
        ? startOfMonth(selectedValid)
        : startOfMonth(installationToday());
      const baseYear = getYear(baseDate);
      setViewDate(baseDate);
      setViewYear(baseYear);
      setYearGridStart(yearGridStartFor(baseYear));
      setDayViewMode("calendar");
      setOpen((v) => !v);
    },
    [disabled, selectedValid, mode, btnRef],
  );

  /* Dismissal, shared. This calendar announces itself as `role="dialog"` and had NO key handling
     at all, so a keyboard reader could open it and not close it. */
  useDismissable({ open, onClose: () => setOpen(false), inside: [btnRef, calendarRef] });

  // ── Month-mode selection ────────────────────────────────────────────
  function selectMonth(monthIdx: number) {
    const firstDay = new Date(viewYear, monthIdx, 1);
    if (minDate && isBefore(firstDay, startOfMonth(minDate))) return;
    if (maxDate && isAfter(firstDay, startOfMonth(maxDate))) return;
    onChange(`${viewYear}-${String(monthIdx + 1).padStart(2, "0")}`);
    setOpen(false);
  }

  function selectMonthInDayMode(monthIdx: number) {
    if (isMonthDisabledInDayMode(viewYear, monthIdx)) return;
    const target = new Date(viewYear, monthIdx, 1);
    setViewDate(startOfMonth(target));
    setDayViewMode("calendar");
  }

  // ── Day-mode selection ──────────────────────────────────────────────
  const days = eachDayOfInterval({ start: startOfMonth(viewDate), end: endOfMonth(viewDate) });
  const startOffset = (getDay(startOfMonth(viewDate)) - weekStart + 7) % 7;

  function selectDay(d: Date) {
    if (minDate && isBefore(d, minDate)) return;
    if (maxDate && isAfter(d, maxDate)) return;
    onChange(format(d, "yyyy-MM-dd"));
    setOpen(false);
  }

  // ── Display label ───────────────────────────────────────────────────
  /* Through the shared formatters, not through date-fns. `getDateFnsLocale()` maps nl, de and fr
     and falls back to enUS for the other nineteen, so this field was a SECOND source of month
     names — English ones — beside an app that spells them from Intl. And "dd" pads the day to two
     digits, which nothing else here does: a picker showing "05 mei" above a table showing
     "5 mei". */
  let displayValue = emptyLabel ?? "—";
  if (selectedValid) {
    displayValue =
      mode === "month"
        ? /* IN FULL, NOT ABBREVIATED — hers, 12 September 2026: "maandnaam voluit met jaartal
             (januari 2026, niet jan)". The second argument is `short`, and it defaulted to true,
             so every month picker in this app read "sep 2026" while the screens around it spell
             the month out. */
          monthLabel(selectedValid, false) + " " + selectedValid.getFullYear()
        : formatDate(toIsoDate(selectedValid));
  }

  /* THE SLOT'S WIDTH, MEASURED RATHER THAN TABULATED — her instruction, and the reason is the one
     she gives: "Dan klopt hij in het Duits zonder dat iemand Dezember heeft nageteld, en er staat
     geen maat in mijn spec die bij de volgende taal verloopt."
     ALL TWELVE, not the longest by character count. Which NAME is widest depends on the glyphs,
     not the letters — "mei" and "juli" are three and four characters and the shorter one can be
     the wider. Twelve hidden copies in one grid cell let the browser answer that question, which
     is the only thing that can.
     THEY CARRY NO SIZE OF THEIR OWN, deliberately: `period-picker-flyout.tsx` restyles this label
     from outside with `[&>span]:text-[17px]`, so a size here would break that caller — and by
     inheriting, the measurement stays correct at whatever size the caller imposes. */
  const slotYear = selectedValid ? selectedValid.getFullYear() : today.getFullYear();
  const everyMonthThisYear = Array.from(
    { length: 12 },
    (_, i) => `${monthLabel(new Date(2000, i, 1), false)} ${slotYear}`,
  );

  return (
    <>
      <button
        ref={btnRef}
        type="button"
        onClick={openCalendar}
        disabled={disabled}
        aria-label={ariaLabel}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-describedby={ariaDescribedBy}
        className={cn(
          "input-base flex items-center gap-2 min-w-[130px] cursor-pointer select-none",
          /* HER UILIJNING: "icoon en tekst zijn één groep en staan gecentreerd in de sleuf, niet
             links". Month mode only — a day field is a form input and reads left. */
          mode === "month" ? "justify-center" : "flex-1 text-left",
          disabled && "opacity-50 cursor-not-allowed",
          className,
        )}
      >
        <Calendar size={13} strokeWidth={2} className="text-text-muted flex-shrink-0" />
        {mode === "month" ? (
          <span className="grid text-[13px] font-semibold">
            {everyMonthThisYear.map((name) => (
              <span
                key={name}
                aria-hidden="true"
                className="invisible col-start-1 row-start-1 h-0 whitespace-nowrap"
              >
                {name}
              </span>
            ))}
            <span className="col-start-1 row-start-1 whitespace-nowrap">{displayValue}</span>
          </span>
        ) : (
          <span className="flex-1 text-[13px]">{displayValue}</span>
        )}
      </button>

      {open &&
        dropPos &&
        typeof document !== "undefined" &&
        createPortal(
          <div
            ref={calendarRef}
            style={{
              position: "fixed",
              top: dropPos.top,
              left: dropPos.left,
              width: dropPos.width,
              zIndex: 10100,
            }}
            className={cn(
              // R26: this hangs at position:fixed above the page, so it is a floating surface.
              "op-overlay bg-bg-overlay border border-border rounded-card shadow-overlay p-3",
              dropPos.mobile ? "max-h-[min(82dvh,460px)] overflow-y-auto" : "w-[260px]",
            )}
            role="dialog"
            aria-label={ariaLabel}
            onMouseDown={(e) => e.stopPropagation()}
          >
            {mode === "month" && dayViewMode !== "year" ? (
              <>
                {/* Header: prev year / year (click → year grid) / next year */}
                <div className="flex items-center justify-between mb-3">
                  <button
                    type="button"
                    onClick={() => setViewYear((y) => y - 1)}
                    disabled={minDate ? viewYear <= getYear(minDate) : false}
                    className="w-7 h-7 flex items-center justify-center rounded-input hover:bg-bg-tint text-text-muted hover:text-text-primary transition-colors disabled:opacity-[var(--disabled-opacity)] disabled:cursor-not-allowed"
                  >
                    <ChevronLeft size={14} strokeWidth={2.2} />
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setYearGridStart(yearGridStartFor(viewYear));
                      setDayViewMode("year");
                    }}
                    className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-input text-[13px] font-semibold text-text-primary hover:bg-bg-tint hover:text-accent transition-colors"
                  >
                    {viewYear}
                    <ChevronDown size={11} strokeWidth={2.4} className="opacity-50" />
                  </button>
                  <button
                    type="button"
                    onClick={() => setViewYear((y) => y + 1)}
                    disabled={maxDate ? viewYear >= getYear(maxDate) : false}
                    className="w-7 h-7 flex items-center justify-center rounded-input hover:bg-bg-tint text-text-muted hover:text-text-primary transition-colors disabled:opacity-[var(--disabled-opacity)] disabled:cursor-not-allowed"
                  >
                    <ChevronRight size={14} strokeWidth={2.2} />
                  </button>
                </div>

                {/* Month grid 3×4 — three columns because the names are written out. */}
                <div className="grid grid-cols-3 gap-1">
                  {monthLabels.map((name, idx) => {
                    const firstDay = new Date(viewYear, idx, 1);
                    const isSelected =
                      selectedValid &&
                      getMonth(selectedValid) === idx &&
                      getYear(selectedValid) === viewYear;
                    const isDisabled =
                      (minDate && isBefore(firstDay, startOfMonth(minDate))) ||
                      (maxDate && isAfter(firstDay, startOfMonth(maxDate)));
                    const isCurrent = getMonth(today) === idx && getYear(today) === viewYear;
                    return (
                      <button
                        key={name}
                        type="button"
                        disabled={!!isDisabled}
                        onClick={() => selectMonth(idx)}
                        className={cn(
                          "py-1.5 text-[11.5px] rounded-input transition-colors",
                          isSelected
                            ? "bg-[color:rgb(var(--pill-bg))] text-[color:rgb(var(--pill-ink))] font-semibold"
                            : isCurrent
                              ? "text-accent font-semibold hover:bg-accent/10"
                              : "text-text-secondary hover:bg-bg-tint",
                          isDisabled && "opacity-[var(--disabled-opacity)]",
                        )}
                      >
                        {name}
                      </button>
                    );
                  })}
                </div>
              </>
            ) : dayViewMode === "year" ? (
              <>
                <div className="flex items-center justify-between mb-3">
                  <button
                    type="button"
                    onClick={() => setYearGridStart((y) => y - 12)}
                    disabled={minDate ? yearGridStart <= getYear(minDate) : false}
                    className="w-7 h-7 flex items-center justify-center rounded-input hover:bg-bg-tint text-text-muted hover:text-text-primary transition-colors disabled:opacity-[var(--disabled-opacity)] disabled:cursor-not-allowed"
                  >
                    <ChevronLeft size={14} strokeWidth={2.2} />
                  </button>
                  <span className="text-[13px] font-semibold text-text-primary">
                    {yearGridStart} - {yearGridStart + 11}
                  </span>
                  <button
                    type="button"
                    onClick={() => setYearGridStart((y) => y + 12)}
                    disabled={maxDate ? yearGridStart + 11 >= getYear(maxDate) : false}
                    className="w-7 h-7 flex items-center justify-center rounded-input hover:bg-bg-tint text-text-muted hover:text-text-primary transition-colors disabled:opacity-[var(--disabled-opacity)] disabled:cursor-not-allowed"
                  >
                    <ChevronRight size={14} strokeWidth={2.2} />
                  </button>
                </div>

                <div className="grid grid-cols-4 gap-1 tabular">
                  {Array.from({ length: 12 }, (_, i) => yearGridStart + i).map((year) => {
                    const isSelected = year === getYear(viewDate);
                    const isCurrent = year === today.getFullYear();
                    const disabledYear = isYearDisabled(year);
                    return (
                      <button
                        key={year}
                        type="button"
                        disabled={disabledYear}
                        onClick={() => {
                          setViewYear(year);
                          setViewDate(new Date(year, getMonth(viewDate), 1));
                          setDayViewMode("month");
                        }}
                        className={cn(
                          "py-1.5 text-[11.5px] rounded-input transition-colors",
                          isSelected
                            ? "bg-[color:rgb(var(--pill-bg))] text-[color:rgb(var(--pill-ink))] font-semibold"
                            : isCurrent
                              ? "text-accent font-semibold hover:bg-accent/10"
                              : "text-text-secondary hover:bg-bg-tint",
                          disabledYear && "opacity-[var(--disabled-opacity)]",
                        )}
                      >
                        {year}
                      </button>
                    );
                  })}
                </div>
              </>
            ) : dayViewMode === "month" ? (
              <>
                <div className="flex items-center justify-between mb-3">
                  <button
                    type="button"
                    onClick={() => setViewYear((y) => y - 1)}
                    disabled={minDate ? viewYear <= getYear(minDate) : false}
                    className="w-7 h-7 flex items-center justify-center rounded-input hover:bg-bg-tint text-text-muted hover:text-text-primary transition-colors disabled:opacity-[var(--disabled-opacity)] disabled:cursor-not-allowed"
                  >
                    <ChevronLeft size={14} strokeWidth={2.2} />
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setYearGridStart(yearGridStartFor(viewYear));
                      setDayViewMode("year");
                    }}
                    className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-input text-[13px] font-semibold text-text-primary hover:bg-bg-tint hover:text-accent transition-colors"
                  >
                    {viewYear}
                    <ChevronDown size={11} strokeWidth={2.4} className="opacity-50" />
                  </button>
                  <button
                    type="button"
                    onClick={() => setViewYear((y) => y + 1)}
                    disabled={maxDate ? viewYear >= getYear(maxDate) : false}
                    className="w-7 h-7 flex items-center justify-center rounded-input hover:bg-bg-tint text-text-muted hover:text-text-primary transition-colors disabled:opacity-[var(--disabled-opacity)] disabled:cursor-not-allowed"
                  >
                    <ChevronRight size={14} strokeWidth={2.2} />
                  </button>
                </div>

                <div className="grid grid-cols-3 gap-1">
                  {monthLabels.map((name, idx) => {
                    const isSelected =
                      selectedValid &&
                      getMonth(selectedValid) === idx &&
                      getYear(selectedValid) === viewYear;
                    const isCurrent = getMonth(today) === idx && getYear(today) === viewYear;
                    const isViewedMonth =
                      getMonth(viewDate) === idx && getYear(viewDate) === viewYear;
                    const isDisabled = isMonthDisabledInDayMode(viewYear, idx);
                    return (
                      <button
                        key={name}
                        type="button"
                        disabled={isDisabled}
                        onClick={() => selectMonthInDayMode(idx)}
                        className={cn(
                          "py-1.5 text-[11.5px] rounded-input transition-colors",
                          isSelected
                            ? "bg-[color:rgb(var(--pill-bg))] text-[color:rgb(var(--pill-ink))] font-semibold"
                            : isViewedMonth || isCurrent
                              ? "text-accent font-semibold hover:bg-accent/10"
                              : "text-text-secondary hover:bg-bg-tint",
                          isDisabled && "opacity-[var(--disabled-opacity)]",
                        )}
                      >
                        {name}
                      </button>
                    );
                  })}
                </div>
              </>
            ) : (
              <>
                {/* Header: prev / month+year / next */}
                <div className="flex items-center justify-between mb-3">
                  <button
                    type="button"
                    onClick={() => {
                      const next = subMonths(viewDate, 1);
                      setViewDate(next);
                      setViewYear(getYear(next));
                    }}
                    className="w-7 h-7 flex items-center justify-center rounded-input hover:bg-bg-tint text-text-muted hover:text-text-primary transition-colors"
                  >
                    <ChevronLeft size={14} strokeWidth={2.2} />
                  </button>
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => setDayViewMode("month")}
                      className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-input text-[13px] font-semibold text-text-primary capitalize hover:bg-bg-tint hover:text-accent transition-colors"
                    >
                      {format(viewDate, "MMMM", { locale })}
                      <ChevronDown size={11} strokeWidth={2.4} className="opacity-50" />
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setYearGridStart(yearGridStartFor(viewYear));
                        setDayViewMode("year");
                      }}
                      className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-input text-[13px] font-semibold text-text-primary hover:bg-bg-tint hover:text-accent transition-colors"
                    >
                      {format(viewDate, "yyyy", { locale })}
                      <ChevronDown size={11} strokeWidth={2.4} className="opacity-50" />
                    </button>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      const next = addMonths(viewDate, 1);
                      setViewDate(next);
                      setViewYear(getYear(next));
                    }}
                    className="w-7 h-7 flex items-center justify-center rounded-input hover:bg-bg-tint text-text-muted hover:text-text-primary transition-colors"
                  >
                    <ChevronRight size={14} strokeWidth={2.2} />
                  </button>
                </div>

                {/* Weekday headers */}
                <div className="grid grid-cols-7 mb-1">
                  {weekdays.map((d) => (
                    <div
                      key={d}
                      className="text-[10.5px] font-medium text-text-muted text-center py-0.5"
                    >
                      {d}
                    </div>
                  ))}
                </div>

                {/* Days grid */}
                {/* A grid of digits is a column in both directions, and the body face
                    aligns none of it for free (ADR-0018). Declared on the container so
                    every cell inherits, here and on the year grid above. */}
                <div className="grid grid-cols-7 gap-y-0.5 tabular">
                  {Array.from({ length: startOffset }).map((_, i) => (
                    <div key={`empty-${i}`} />
                  ))}
                  {days.map((d) => {
                    const isSelected = selectedValid && isSameDay(d, selectedValid);
                    const isDisabled =
                      (minDate && isBefore(d, minDate)) || (maxDate && isAfter(d, maxDate));
                    return (
                      <button
                        key={d.toISOString()}
                        type="button"
                        disabled={!!isDisabled}
                        onClick={() => selectDay(d)}
                        className={cn(
                          "h-7 w-full text-[11.5px] rounded-input transition-colors",
                          isSelected
                            ? "bg-[color:rgb(var(--pill-bg))] text-[color:rgb(var(--pill-ink))] font-semibold"
                            : isSameDay(d, today)
                              ? "text-accent font-semibold hover:bg-accent/10"
                              : "text-text-secondary hover:bg-bg-tint",
                          isDisabled && "opacity-[var(--disabled-opacity)]",
                        )}
                      >
                        {format(d, "d")}
                      </button>
                    );
                  })}
                </div>

                {/* THE WAY BACK TO EMPTY, only for a caller that named the empty state. Her
                    answer A4 of 24 September 2026 gives the goal's date a "Geen datum", and a date
                    that can be set but never taken away makes that a state you can only leave. */}
                {emptyLabel && selectedValid && (
                  <button
                    type="button"
                    onClick={() => {
                      onChange("");
                      setOpen(false);
                    }}
                    className="mt-2 w-full rounded-input py-1.5 text-[11.5px] text-text-secondary transition-colors hover:bg-bg-tint"
                  >
                    {emptyLabel}
                  </button>
                )}
              </>
            )}
          </div>,
          document.body,
        )}
    </>
  );
}
