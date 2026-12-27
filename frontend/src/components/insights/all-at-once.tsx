"use client";

/**
 * ALL AT ONCE, over every year (#1667; her answer to #1662, §3.5, drawn in `Balance - Insights
 * jaren v6`): a row per category and a square per month of the whole ledger, each shaded against
 * that month's own normal as before, the shown month ringed. The names stay put on the left and
 * only the squares scroll; a timeline of years above them says where the view is and jumps; the
 * square pointed at gets a crosshair and a tooltip. A square opens its category and month in the
 * years view.
 *
 * Every figure is the server's: the amount, the normal and the distance from it (`normal_pcts`).
 */
import { useEffect, useRef, useState, type FocusEvent, type MouseEvent } from "react";

import { useCategoryName } from "@/hooks/queries/categories";
import { useT } from "@/lib/i18n/context";
import type { InsightsMonth } from "@/lib/types";
import { cn, formatEur, formatMonthLabel, monthLabel } from "@/lib/utils";

import { gridAlpha } from "./geometry";

type View = "years" | "all";

/* Her §3.5: squares of 24 wide and 26 high, 3 apart; the names in a column of 150, 12 from them. */
const CELL = 24;
const STEP = CELL + 3;
/* The timeline abbreviates a year to 'NN past this many (her §3.5). */
const SHORT_YEARS_FROM = 15;
/* Within this distance of the normal the tooltip says "as normal" (her 3 %). */
const AS_NORMAL_WITHIN = 3;

interface Pointed {
  row: number;
  col: number;
  /** The square's centre and top, in the card's own pixels, for the tooltip. */
  x: number;
  top: number;
  flip: boolean;
}

export function AllAtOnce({
  data,
  onSelect,
  onView,
  onPickMonth,
}: {
  data: InsightsMonth;
  onSelect: (categoryId: string) => void;
  onView: (view: View) => void;
  onPickMonth: (month: string) => void;
}) {
  const t = useT();
  const name = useCategoryName();
  const cardRef = useRef<HTMLDivElement>(null);
  const rasterRef = useRef<HTMLDivElement>(null);
  const [pointed, setPointed] = useState<Pointed | null>(null);
  const [view, setView] = useState<{ left: number; width: number } | null>(null);

  // Her §3.5: it opens at now, all the way right — and only once the squares are in the DOM.
  useEffect(() => {
    const el = rasterRef.current;
    if (!el) return;
    const frame = requestAnimationFrame(() => {
      el.scrollLeft = el.scrollWidth;
      setView({ left: el.scrollLeft, width: el.clientWidth });
    });
    return () => cancelAnimationFrame(frame);
  }, []);

  const open = (categoryId: string, month?: string) => {
    onSelect(categoryId);
    // The stepper starts at the first month with three before it (her answer of 28 September,
    // §14), so an earlier cell opens that one.
    if (month !== undefined) {
      onPickMonth(month < data.first_steppable ? data.first_steppable : month);
    }
    onView("years");
  };

  // The years on the timeline: each as wide as the months it has.
  const years: { year: number; first: number; count: number }[] = [];
  data.months.forEach((m, i) => {
    const year = Number(m.slice(0, 4));
    const last = years[years.length - 1];
    if (last && last.year === year) last.count += 1;
    else years.push({ year, first: i, count: 1 });
  });
  const pointedMonth = pointed === null ? undefined : data.months[pointed.col];
  // Her drawing ranks the grid's rows by the last full year, largest first; the server says the
  // order. The picker keeps its families.
  const byId = new Map(data.categories.map((c) => [c.id, c] as const));
  const ranked = data.grid_order
    ? data.grid_order.flatMap((id) => byId.get(id) ?? [])
    : data.categories;
  const columns = { gridTemplateColumns: `repeat(${data.months.length}, ${CELL}px)` };

  const point = (row: number, col: number) => (e: MouseEvent | FocusEvent) => {
    const card = cardRef.current?.getBoundingClientRect();
    const cell = (e.currentTarget as HTMLElement).getBoundingClientRect();
    if (!card) return;
    const x = Math.max(24, Math.min(card.width - 24, cell.left - card.left + cell.width / 2));
    setPointed({ row, col, x, top: cell.top - card.top, flip: x > card.width - 240 });
  };

  const tip = (() => {
    if (pointed === null || pointedMonth === undefined) return null;
    const c = ranked[pointed.row];
    if (!c) return null;
    const value = c.values[pointed.col];
    const normal = c.normals[pointed.col] ?? null;
    const pct = c.normal_pcts?.[pointed.col] ?? null;
    const before = pointed.col >= 12 ? data.months[pointed.col - 12] : undefined;
    const previous = before === undefined ? undefined : c.values[pointed.col - 12];
    let versus: string | null = null;
    if (pct !== null && normal !== null) {
      if (Math.abs(pct) <= AS_NORMAL_WITHIN) {
        versus = t("insightsPage.grid.tipAsNormal", { normal: formatEur(normal, "sum") });
      } else {
        const size = `${Math.round(Math.abs(pct))}%`;
        versus =
          pct > 0
            ? t("insightsPage.grid.tipAbove", { pct: size, normal: formatEur(normal, "sum") })
            : t("insightsPage.grid.tipBelow", { pct: size, normal: formatEur(normal, "sum") });
      }
    }
    return {
      month: formatMonthLabel(pointedMonth),
      name: name(c.id, c.name),
      value,
      versus,
      previous:
        before === undefined
          ? null
          : t("insightsPage.grid.tipYearBefore", {
              month: formatMonthLabel(before),
              value: formatEur(previous, "sum"),
            }),
    };
  })();

  return (
    <div
      ref={cardRef}
      onMouseLeave={() => setPointed(null)}
      className="relative flex flex-col gap-[14px] rounded-[22px] border border-border bg-bg-surface px-[28px] pb-[22px] pt-[24px]"
    >
      <div className="flex gap-[2px] pl-[162px]">
        {years.map(({ year, first, count }, i) => {
          const x0 = first * STEP;
          const x1 = (first + count) * STEP;
          const inView = view
            ? x1 > view.left + 4 && x0 < view.left + view.width - 4
            : i >= years.length - 3;
          const pointedYear =
            pointedMonth !== undefined && Number(pointedMonth.slice(0, 4)) === year;
          return (
            <button
              key={year}
              type="button"
              title={String(year)}
              onClick={() => rasterRef.current?.scrollTo({ left: x0, behavior: "smooth" })}
              className={cn(
                "h-6 min-w-0 overflow-hidden whitespace-nowrap rounded-[5px] text-[10.5px] hover:bg-bg-elevated",
                inView && "bg-text-primary/10",
                pointedYear
                  ? "font-semibold text-insight-mark"
                  : inView
                    ? "font-semibold text-text-primary"
                    : "text-text-muted",
              )}
              style={{ flex: count }}
            >
              {years.length >= SHORT_YEARS_FROM ? `'${String(year).slice(2)}` : year}
            </button>
          );
        })}
      </div>

      <div className="flex gap-3">
        <div className="flex w-[150px] flex-none flex-col gap-[3px]">
          <span className="h-4" />
          {ranked.map((c, row) => {
            const label = name(c.id, c.name);
            return (
              <button
                key={c.id}
                type="button"
                title={label}
                onClick={() => open(c.id)}
                className={cn(
                  "h-[26px] truncate text-left font-serif text-[17px]",
                  pointed?.row === row && "font-semibold",
                  pointed !== null && pointed.row !== row && "text-text-muted",
                )}
              >
                {label}
              </button>
            );
          })}
        </div>

        <div
          ref={rasterRef}
          onScroll={(e) =>
            setView({ left: e.currentTarget.scrollLeft, width: e.currentTarget.clientWidth })
          }
          className="flex min-w-0 flex-1 flex-col gap-[3px] overflow-x-auto pb-2"
        >
          <div className="grid h-4 items-end gap-[3px]" style={columns}>
            {data.months.map((m, col) => {
              const calendarMonth = Number(m.slice(5, 7));
              const here = pointed?.col === col;
              return (
                <span
                  key={m}
                  className={cn(
                    "whitespace-nowrap text-[10.5px]",
                    here
                      ? "font-semibold text-insight-mark"
                      : calendarMonth === 1
                        ? "font-semibold text-text-muted"
                        : "text-text-muted",
                  )}
                >
                  {here
                    ? monthLabel(calendarMonth)
                    : calendarMonth === 1
                      ? m.slice(0, 4)
                      : calendarMonth % 3 === 1
                        ? monthLabel(calendarMonth)
                        : ""}
                </span>
              );
            })}
          </div>
          {ranked.map((c, row) => {
            const label = name(c.id, c.name);
            return (
              <div key={c.id} className="grid gap-[3px]" style={columns}>
                {c.values.map((v, col) => {
                  const m = data.months[col];
                  if (m === undefined) return null;
                  // Before the category's first spending the month is empty, not "nothing spent":
                  // no ground, no label, nothing to click (her drawing).
                  if (c.since === null || (c.since !== undefined && m < c.since)) {
                    return (
                      <span
                        key={m}
                        aria-hidden
                        className="h-[26px]"
                        onMouseEnter={() => setPointed(null)}
                      />
                    );
                  }
                  const title = t("insightsPage.grid.cellLabel", {
                    name: label,
                    month: formatMonthLabel(m),
                    value: formatEur(v, "sum"),
                  });
                  const onCross = pointed === null || pointed.row === row || pointed.col === col;
                  const here = pointed?.row === row && pointed.col === col;
                  const alpha = gridAlpha(v, c.normals[col] ?? null);
                  return (
                    <button
                      key={m}
                      type="button"
                      aria-label={title}
                      onClick={() => open(c.id, m)}
                      onMouseEnter={point(row, col)}
                      onFocus={point(row, col)}
                      data-unmeasured={alpha === null ? "true" : undefined}
                      className="h-[26px] rounded-[5px] focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-text-primary"
                      style={{
                        // Not measured (#1748): no ground, only the cell's outline.
                        backgroundColor:
                          alpha === null ? "transparent" : `rgb(var(--c-text-primary) / ${alpha})`,
                        opacity: onCross ? 1 : 0.4,
                        boxShadow: here
                          ? "inset 0 0 0 2px rgb(var(--c-text-primary))"
                          : m === data.month
                            ? "inset 0 0 0 2px rgb(var(--c-insight-mark-soft))"
                            : alpha === null
                              ? "inset 0 0 0 1px rgb(var(--c-border))"
                              : undefined,
                      }}
                    />
                  );
                })}
              </div>
            );
          })}
        </div>
      </div>

      {pointed !== null && tip && (
        <div
          role="tooltip"
          className="pointer-events-none absolute z-[5] flex min-w-[200px] flex-col gap-[5px] rounded-card bg-[color:rgb(var(--pill-bg))] px-[14px] py-[12px] text-[color:rgb(var(--pill-ink))] shadow-overlay"
          style={{
            left: pointed.x,
            top: pointed.top,
            transform: `translate(${pointed.flip ? "calc(-100% + 12px)" : "-12px"}, calc(-100% - 10px))`,
          }}
        >
          <span className="label-micro text-[color:rgb(var(--pill-ink)/0.72)]">{tip.month}</span>
          <div className="flex items-baseline justify-between gap-[18px]">
            <span className="text-[13px]">{tip.name}</span>
            <span className="num font-serif text-[17px]">{formatEur(tip.value, "sum")}</span>
          </div>
          {tip.versus && (
            <span className="text-[11.5px] text-[color:rgb(var(--c-masthead-accent))]">
              {tip.versus}
            </span>
          )}
          {tip.previous && (
            <span className="text-[11.5px] text-[color:rgb(var(--pill-ink)/0.72)]">
              {tip.previous}
            </span>
          )}
        </div>
      )}

      <div className="flex flex-wrap justify-between gap-4 text-[11.5px] leading-[normal] text-text-muted">
        <span>{t("insightsPage.grid.legendScroll")}</span>
        <span className="flex items-center gap-1.5">
          {t("insightsPage.grid.less")}
          {[0.03, 0.1, 0.3, 0.6].map((alpha) => (
            <span
              key={alpha}
              className="h-[10px] w-4 rounded-[3px]"
              style={{ backgroundColor: `rgb(var(--c-text-primary) / ${alpha})` }}
            />
          ))}
          {t("insightsPage.grid.more")}
        </span>
      </div>
    </div>
  );
}
