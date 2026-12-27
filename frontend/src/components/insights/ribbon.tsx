"use client";

/**
 * In and out (her brief, §8): twelve months of income and spending as two lines, and the area
 * between them split where they cross — ink where the month kept money, ochre where it fell short.
 * No red and green bars: which line is on top, and the words under it, carry the sign.
 *
 * dates-stay-dates:not-a-timeline — the server sends the consecutive calendar months ending at the
 * shown one, twelve by construction, so a slot is a month and there is no gap to draw.
 */
import { useState, type PointerEvent } from "react";

import { useT } from "@/lib/i18n/context";
import { getBaseCurrency } from "@/lib/installation-region";
import type { InsightsMonth } from "@/lib/types";
import { cn, formatEur, formatMonthLabel, monthLabel } from "@/lib/utils";

import {
  hoverIndex,
  linearScale,
  proportionalDomain,
  splitAtCrossings,
  spreadLabels,
  toPercent,
} from "./geometry";

/* Her viewBox: 600 × 400, the months from x 20 to 520 and the values from y 364 up to 24. */
const W = 600;
const H = 400;
const LEFT = 20;
const WIDTH = 500;
const TOP = 24;
const BOTTOM = 364;
const GRID = [109, 194, 279];
const TIP_ROW = "flex justify-between gap-4 text-[13px]";

export function Ribbon({ data, opened = 0 }: { data: InsightsMonth; opened?: number }) {
  const t = useT();
  const [hover, setHover] = useState<number | null>(null);
  const points = data.cashflow;
  const n = points.length;
  /* ASKED OPEN FROM 03 — her answer of 25 September (evening): the share kept leads here, and the
     shown month's tooltip (the last slot) stands open until the pointer leaves the chart. Adjusted
     while rendering, React's way for state that follows a prop. */
  const [lastOpened, setLastOpened] = useState(opened);
  if (opened !== lastOpened) {
    setLastOpened(opened);
    setHover(n - 1);
  }
  // Two months are the fewest a line can be drawn between.
  if (n < 2) return null;

  const income = points.map((p) => p.income);
  const spent = points.map((p) => p.spent);
  /* A MONTH A MISSING RATE WITHHELD IS NOT € 0 (#1581). It arrives as null, and it was drawn as a
     month with nothing in and the ochre of a shortfall. Now it sets no part of the scale, both
     lines break there, and no area touches it (`splitAtCrossings`); the note below counts it. */
  const [lo, hi] = proportionalDomain(
    [...income, ...spent].filter((v): v is number => v !== null),
    0.15,
    0.04,
  );
  const y = linearScale(lo, hi, BOTTOM, TOP);
  const step = WIDTH / (n - 1);
  const x = (i: number) => LEFT + i * step;
  // Each run of measured months opens with a move of its own.
  const trace = (values: readonly (number | null)[]) =>
    values
      .map((v, i) => (v === null ? "" : `${values[i - 1] == null ? "M" : "L"}${x(i)} ${y(v)}`))
      .join(" ");
  const pieces = splitAtCrossings(income, spent);
  const fill = (surplus: boolean) =>
    pieces
      .filter((piece) => piece.surplus === surplus)
      .map((piece) => `M${piece.points.map(([i, v]) => `${x(i)} ${y(v)}`).join(" L")} Z`)
      .join(" ");
  // "in" and "out" at the end of their own lines, inside the box, and apart when the lines meet:
  // at the last month both were measured in, and nowhere when none was.
  const last = points.findLastIndex((p) => p.income !== null && p.spent !== null);
  const ends = last < 0 ? null : spreadLabels([y(income[last]!), y(spent[last]!)], 22, 16, BOTTOM);
  // What each month kept, how many kept anything and which kept the most: the server's sums.
  const summary = data.cashflow_summary;
  // A withheld month neither kept nor fell short; the note says how many there are (#1581).
  const withheld = points.filter((p) => p.income === null || p.spent === null).length;
  const widest = points.find((p) => p.month === summary.widest_month);
  // Holiday pay or a year-end bonus only when the income row itself said so (her brief, §8).
  const widestKey =
    widest?.income_extra === "holiday_pay"
      ? "insightsPage.ribbon.widestHolidayPay"
      : widest?.income_extra === "year_end"
        ? "insightsPage.ribbon.widestYearEnd"
        : "insightsPage.ribbon.widest";
  const tip = hover === null ? undefined : points[hover];
  const through = formatMonthLabel(data.month);
  const onMove = (e: PointerEvent<HTMLDivElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    setHover(hoverIndex(e.clientX - box.left, box.width, W, LEFT, step, n));
  };

  return (
    <section className="flex flex-col gap-[18px]">
      <div className="flex flex-col gap-1.5">
        <h2 className="font-serif text-[30px] leading-[normal]">
          {t("insightsPage.ribbon.title")}
        </h2>
        <p className="text-[13px] text-text-secondary">
          {n === 12
            ? t("insightsPage.ribbon.sub", { month: through })
            : t("insightsPage.ribbon.subShort", { count: n, month: through })}
        </p>
      </div>
      <div
        role="img"
        aria-label={t("insightsPage.ribbon.label", { month: through })}
        className="relative aspect-[600/400] w-full"
      >
        <svg
          viewBox={`0 0 ${W} ${H}`}
          aria-hidden
          className="absolute inset-0 h-full w-full overflow-visible"
        >
          <path
            d={GRID.map((g) => `M${LEFT} ${g} L${LEFT + WIDTH} ${g}`).join(" ")}
            stroke="rgb(var(--c-border))"
            fill="none"
          />
          <path d={fill(true)} fill="rgb(var(--c-text-primary))" opacity={0.08} />
          <path d={fill(false)} fill="rgb(var(--c-insight-mark-soft))" opacity={0.45} />
          <path
            d={trace(income)}
            fill="none"
            stroke="rgb(var(--c-text-primary))"
            strokeWidth={2.2}
            strokeLinejoin="round"
          />
          <path
            d={trace(spent)}
            fill="none"
            stroke="rgb(var(--c-text-subtle))"
            strokeWidth={1.5}
            strokeLinejoin="round"
          />
          {hover !== null && (
            <line
              x1={x(hover)}
              x2={x(hover)}
              y1={16}
              y2={BOTTOM}
              stroke="rgb(var(--c-text-primary))"
              strokeOpacity={0.35}
            />
          )}
        </svg>
        {points.map((p, i) => (
          <span
            key={p.month}
            // Twelve names do not fit a phone's width: every other one, counted back from the shown month.
            className={cn(
              "absolute bottom-0 -translate-x-1/2 text-[10.5px] text-text-muted",
              (points.length - 1 - i) % 2 === 1 && "max-sm:hidden",
            )}
            style={{ left: toPercent(x(i), W) }}
          >
            {monthLabel(p.month)}
          </span>
        ))}
        {ends && (
          <>
            <span
              className="absolute whitespace-nowrap text-[11.5px] font-semibold text-text-primary"
              style={{
                left: toPercent(x(last), W),
                top: toPercent(ends[0]!, H),
                transform: "translate(8px, -50%)",
              }}
            >
              {t("insightsPage.ribbon.in")}
            </span>
            <span
              className="absolute whitespace-nowrap text-[11.5px] text-text-muted"
              style={{
                left: toPercent(x(last), W),
                top: toPercent(ends[1]!, H),
                transform: "translate(8px, -50%)",
              }}
            >
              {t("insightsPage.ribbon.out")}
            </span>
          </>
        )}
        <div
          className="absolute inset-0 cursor-crosshair"
          onPointerMove={onMove}
          onPointerLeave={() => setHover(null)}
        />
        {tip && hover !== null && (
          <div
            className="pointer-events-none absolute top-[2%] flex min-w-[160px] flex-col gap-[5px] rounded-card bg-[color:rgb(var(--pill-bg))] px-[14px] py-[12px] text-[color:rgb(var(--pill-ink))]"
            style={{
              left: toPercent(x(hover), W),
              transform:
                hover > (n - 1) / 2 ? "translateX(calc(-100% - 12px))" : "translateX(12px)",
            }}
          >
            <span className="label-micro text-[color:rgb(var(--pill-ink)/0.72)]">
              {formatMonthLabel(tip.month)}
            </span>
            <div className={TIP_ROW}>
              <span>{t("insightsPage.ribbon.in")}</span>
              <span className="num text-[17px] leading-none">{formatEur(tip.income, "sum")}</span>
            </div>
            <div className={TIP_ROW}>
              <span>{t("insightsPage.ribbon.out")}</span>
              <span className="num text-[17px] leading-none">{formatEur(tip.spent, "sum")}</span>
            </div>
            <div
              className={cn(TIP_ROW, "border-t border-[color:rgb(var(--pill-ink)/0.18)] pt-[5px]")}
            >
              <span>{t("insightsPage.ribbon.net")}</span>
              <span className="num text-[17px] leading-none text-masthead-accent">
                {formatEur(points[hover]!.over, "sum", getBaseCurrency(), true)}
              </span>
            </div>
          </div>
        )}
      </div>
      <p className="text-[13px] leading-[1.55] text-text-secondary [text-wrap:pretty]">
        {t("insightsPage.ribbon.kept", { count: summary.kept_months, total: n })}
        {widest && <> {t(widestKey, { month: formatMonthLabel(widest.month) })}</>}
        {summary.kept_months < n - withheld && <> {t("insightsPage.ribbon.shortfall")}</>}
        {withheld > 0 && <> {t("insightsPage.ribbon.withheld", { count: withheld })}</>}
      </p>
    </section>
  );
}
