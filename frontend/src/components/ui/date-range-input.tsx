"use client";

import { useCallback, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Calendar, ChevronLeft, ChevronRight } from "lucide-react";
import {
  addMonths,
  eachDayOfInterval,
  endOfMonth,
  format,
  getDay,
  isAfter,
  isBefore,
  isSameDay,
  parseISO,
  startOfMonth,
  subMonths,
} from "date-fns";
import { cn, formatDateRange, monthLabel, toIsoDate } from "@/lib/utils";
import { useDismissable } from "@/lib/use-dismissable";
import { useT } from "@/lib/i18n/context";
import { getActiveLanguageTag, getWeekStartDay } from "@/lib/i18n/runtime";
import { todayIso as installationTodayIso } from "@/lib/dates";

export type DateRange = { from: string; to: string };

/**
 * A date range in one field — her panel 39, second version (19 September 2026): "Het veld toont
 * het bereik voluit (1 – 19 sep 2026) en opent een kalender: twee klikken voor begin en eind,
 * twee keer dezelfde dag voor één dag, met vandaag / 7 dagen / 30 dagen / alles als stille
 * snelkeuzes."
 *
 * ONE MONTH GRID, the day grid of `DateInput` with its month header, and none of its month/year
 * choosers: a log's range lives inside a thirty-day window, and a year grid for a thirty-day
 * question is a control looking for a task. `min` and `max` are the days the log actually covers
 * — the oldest and the newest row — and are what "alles" means; days outside them are drawn
 * disabled, so the picker shows the span as well as bounding it.
 *
 * TWO CLICKS. The first sets the start and clears the end; the second sets the end and closes.
 * A second click before the first swaps them — the reader meant the range, not the order. The
 * same day twice is one day. Between the clicks the field says the start alone, so the reader
 * sees the half they have chosen.
 */
export function DateRangeInput({
  value,
  onChange,
  min,
  max,
  className,
  "aria-label": ariaLabel,
}: {
  value: DateRange;
  onChange: (next: DateRange) => void;
  /** ISO day, inclusive: the earliest day the window holds. "All" reaches back to it. */
  min: string;
  /** ISO day, inclusive: today. */
  max: string;
  className?: string;
  "aria-label"?: string;
}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const [pendingFrom, setPendingFrom] = useState<string | null>(null);
  const [viewDate, setViewDate] = useState<Date>(() => startOfMonth(parseISO(value.to)));
  const [dropPos, setDropPos] = useState<{ top: number; left: number; width: number } | null>(null);
  const btnRef = useRef<HTMLButtonElement>(null);
  const calendarRef = useRef<HTMLDivElement>(null);

  const minDate = parseISO(min);
  const maxDate = parseISO(max);
  const from = parseISO(value.from);
  const to = parseISO(value.to);

  const openCalendar = useCallback(
    (e: React.MouseEvent) => {
      e.stopPropagation();
      if (!btnRef.current) return;
      const rect = btnRef.current.getBoundingClientRect();
      const edge = 8;
      const width = 260;
      const calH = 340;
      const left = Math.min(Math.max(rect.left, edge), window.innerWidth - width - edge);
      const belowTop = rect.bottom + 6;
      const top =
        belowTop + calH > window.innerHeight - edge
          ? Math.max(edge, rect.top - calH - 6)
          : belowTop;
      setDropPos({ top, left, width });
      setViewDate(startOfMonth(parseISO(value.to)));
      setPendingFrom(null);
      setOpen((v) => !v);
    },
    [value.to],
  );

  useDismissable({
    open,
    onClose: () => {
      setOpen(false);
      setPendingFrom(null);
    },
    inside: [btnRef, calendarRef],
  });

  const commit = (a: string, b: string) => {
    onChange(a <= b ? { from: a, to: b } : { from: b, to: a });
    setPendingFrom(null);
    setOpen(false);
  };

  const selectDay = (d: Date) => {
    if (isBefore(d, minDate) || isAfter(d, maxDate)) return;
    const iso = toIsoDate(d);
    if (pendingFrom === null) {
      setPendingFrom(iso);
      return;
    }
    commit(pendingFrom, iso);
  };

  /* HER QUIET QUICK PICKS: today, the last 7 days, the last 30, and everything the window holds.
     Clamped to the window — the owner, 19 September 2026: the range may reach no further than
     the oldest row, and the picker shows that. A pick that lies wholly outside the window (today,
     when nothing has happened today) is drawn disabled rather than left out, so the four words
     stay where the hand expects them. "30 dagen" and "alles" coincide at the default retention on
     a full log; both stay, because the retention is a setting and the words are what the reader
     reaches for. */
  const todayIso = installationTodayIso();
  const daysBack = (n: number): DateRange => {
    const start = new Date(maxDate);
    start.setDate(start.getDate() - (n - 1));
    return { from: toIsoDate(isBefore(start, minDate) ? minDate : start), to: max };
  };
  const quick: { key: string; range: DateRange; disabled: boolean }[] = [
    {
      key: "today",
      range: { from: todayIso, to: todayIso },
      disabled: todayIso > max || todayIso < min,
    },
    { key: "last7", range: daysBack(7), disabled: false },
    { key: "last30", range: daysBack(30), disabled: false },
    { key: "all", range: { from: min, to: max }, disabled: false },
  ];

  const label = pendingFrom
    ? `${formatDateRange(pendingFrom, pendingFrom)} –`
    : formatDateRange(value.from, value.to);

  const days = eachDayOfInterval({ start: startOfMonth(viewDate), end: endOfMonth(viewDate) });
  // The week starts on the installation's country's first day (#1799); 2024-01-07 is a Sunday.
  const weekStart = getWeekStartDay();
  const startOffset = (getDay(startOfMonth(viewDate)) - weekStart + 7) % 7;
  const weekdays = Array.from({ length: 7 }, (_, i) =>
    new Intl.DateTimeFormat(getActiveLanguageTag(), { weekday: "short" }).format(
      new Date(2024, 0, 7 + weekStart + i),
    ),
  );

  const inRange = (d: Date) => {
    if (pendingFrom) return isSameDay(d, parseISO(pendingFrom));
    return !isBefore(d, from) && !isAfter(d, to);
  };
  const isEdge = (d: Date) =>
    pendingFrom ? isSameDay(d, parseISO(pendingFrom)) : isSameDay(d, from) || isSameDay(d, to);

  return (
    <>
      <button
        ref={btnRef}
        type="button"
        onClick={openCalendar}
        aria-label={ariaLabel}
        aria-haspopup="dialog"
        aria-expanded={open}
        data-date-range
        className={cn(
          "input-base flex h-9 cursor-pointer select-none items-center gap-2 text-left",
          className,
        )}
      >
        <Calendar size={13} strokeWidth={2} className="flex-shrink-0 text-text-muted" />
        <span className="flex-1 whitespace-nowrap text-[13px] tabular">{label}</span>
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
            className="op-overlay w-[260px] rounded-card border border-border bg-bg-overlay p-3 shadow-overlay"
            role="dialog"
            aria-label={ariaLabel}
            onMouseDown={(e) => e.stopPropagation()}
          >
            <div className="mb-3 flex items-center justify-between">
              <button
                type="button"
                onClick={() => setViewDate((d) => subMonths(d, 1))}
                disabled={isBefore(endOfMonth(subMonths(viewDate, 1)), minDate)}
                className="flex h-7 w-7 items-center justify-center rounded-input text-text-muted transition-colors hover:bg-bg-tint hover:text-text-primary disabled:cursor-not-allowed disabled:opacity-[var(--disabled-opacity)]"
                aria-label={t("common.previous")}
              >
                <ChevronLeft size={14} strokeWidth={2.2} />
              </button>
              <span className="text-[13px] font-semibold capitalize text-text-primary">
                {monthLabel(viewDate, false)} {viewDate.getFullYear()}
              </span>
              <button
                type="button"
                onClick={() => setViewDate((d) => addMonths(d, 1))}
                disabled={isAfter(startOfMonth(addMonths(viewDate, 1)), maxDate)}
                className="flex h-7 w-7 items-center justify-center rounded-input text-text-muted transition-colors hover:bg-bg-tint hover:text-text-primary disabled:cursor-not-allowed disabled:opacity-[var(--disabled-opacity)]"
                aria-label={t("common.next")}
              >
                <ChevronRight size={14} strokeWidth={2.2} />
              </button>
            </div>

            <div className="mb-1 grid grid-cols-7">
              {weekdays.map((d) => (
                <div
                  key={d}
                  className="py-0.5 text-center text-[10.5px] font-medium text-text-muted"
                >
                  {d}
                </div>
              ))}
            </div>
            <div className="grid grid-cols-7 gap-y-0.5 tabular">
              {Array.from({ length: startOffset }).map((_, i) => (
                <div key={`empty-${i}`} />
              ))}
              {days.map((d) => {
                const disabled = isBefore(d, minDate) || isAfter(d, maxDate);
                const edge = isEdge(d);
                const inside = inRange(d);
                return (
                  <button
                    key={d.toISOString()}
                    type="button"
                    disabled={disabled}
                    onClick={() => selectDay(d)}
                    data-day={toIsoDate(d)}
                    className={cn(
                      "h-7 w-full text-[11.5px] transition-colors",
                      edge
                        ? "rounded-input bg-[color:rgb(var(--pill-bg))] font-semibold text-[color:rgb(var(--pill-ink))]"
                        : inside
                          ? "bg-bg-tint text-text-primary"
                          : toIsoDate(d) === todayIso
                            ? "rounded-input font-semibold text-accent hover:bg-accent/10"
                            : "rounded-input text-text-secondary hover:bg-bg-tint",
                      disabled && "opacity-[var(--disabled-opacity)]",
                    )}
                  >
                    {format(d, "d")}
                  </button>
                );
              })}
            </div>

            <div className="mt-3 flex flex-wrap gap-x-3 gap-y-1 border-t border-border-soft pt-2">
              {quick.map((q) => (
                <button
                  key={q.key}
                  type="button"
                  disabled={q.disabled}
                  onClick={() => commit(q.range.from, q.range.to)}
                  className="text-[11.5px] text-text-muted transition-colors hover:text-text-primary disabled:cursor-not-allowed disabled:opacity-[var(--disabled-opacity)]"
                >
                  {t(`settings.activity.range.${q.key}`)}
                </button>
              ))}
            </div>
          </div>,
          document.body,
        )}
    </>
  );
}
