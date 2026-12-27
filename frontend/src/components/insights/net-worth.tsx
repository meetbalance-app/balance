"use client";

/**
 * Net worth (her brief, §9): the whole series as one line over a faint area, its highest point
 * marked, the shown month dashed. The figure is the value at the shown month and the line under
 * the title the change over the twelve months up to it, as her drawing has them (the brief reads
 * "the value now"; reported to her).
 *
 * Points are placed by their MONTH, not by their place in the list: the series holds only months
 * that have a snapshot, so a month without one stays a gap in time and breaks the line — the rule
 * `check-dates-stay-dates` holds recharts series to, applied by hand.
 */
import { useState, type PointerEvent } from "react";

import { useT } from "@/lib/i18n/context";
import { getBaseCurrency } from "@/lib/installation-region";
import type { InsightsMonth } from "@/lib/types";
import { formatEur, formatMonthLabel } from "@/lib/utils";

import {
  edgeAlign,
  hoverIndex,
  linearScale,
  monthOrdinal,
  pointAt,
  proportionalDomain,
  runs,
  toPercent,
} from "./geometry";

/* Her viewBox: 1000 × 220, the months from x 10 to 990 and the values from y 190 up to 20. */
const W = 1000;
const H = 220;
const LEFT = 10;
const WIDTH = 980;
const TOP = 20;
const BOTTOM = 190;
/* How far a label anchored at a point shifts left, by how near the edge the point is. */
const SHIFT = { start: "0", middle: "-50%", end: "-100%" } as const;

export function NetWorth({ data }: { data: InsightsMonth }) {
  const t = useT();
  const [hover, setHover] = useState<number | null>(null);

  const series = data.net_worth;
  if (series.length === 0) return null;

  const ords = series.map((p) => monthOrdinal(p.month));
  const first = ords[0]!;
  const span = Math.max(1, ords[ords.length - 1]! - first);
  const x = (ordinal: number) => LEFT + ((ordinal - first) / span) * WIDTH;
  const [lo, hi] = proportionalDomain(
    series.map((p) => p.value),
    0.04,
    0.02,
  );
  const y = linearScale(lo, hi, BOTTOM, TOP);
  const trace = (stretch: number[]) =>
    stretch.map((i, k) => `${k ? "L" : "M"}${x(ords[i]!)} ${y(series[i]!.value)}`).join(" ");
  const stretches = runs(ords);
  const line = stretches.map(trace).join(" ");
  const area = stretches
    .map(
      (s) => `${trace(s)} L${x(ords[s[s.length - 1]!]!)} ${BOTTOM} L${x(ords[s[0]!]!)} ${BOTTOM} Z`,
    )
    .join(" ");
  const shownAt = monthOrdinal(data.month);
  const current = pointAt(series, data.month);
  // The change over the twelve months up to the shown month is the server's subtraction.
  const change = data.net_worth_change;
  const high = data.net_worth_high;
  const highAt = high ? monthOrdinal(high.month) : null;
  const tip = hover === null ? undefined : series[hover];
  const tipAt = hover === null ? null : ords[hover]!;
  // A year's name under each January, and under the first month when the series starts early
  // enough in its year for the name to fit before the next January.
  const years = Array.from({ length: span + 1 }, (_, k) => first + k).filter(
    (o) => o % 12 === 0 || (o === first && o % 12 < 10),
  );
  const onMove = (e: PointerEvent<HTMLDivElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const slot = hoverIndex(e.clientX - box.left, box.width, W, LEFT, WIDTH / span, span + 1);
    // A month without a snapshot has nothing to point at.
    const at = slot === null ? -1 : ords.indexOf(first + slot);
    setHover(at < 0 ? null : at);
  };

  return (
    <section className="flex flex-col gap-[18px]">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex flex-col gap-1.5">
          <h2 className="font-serif text-[30px] leading-[normal]">
            {t("insightsPage.netWorth.title")}
          </h2>
          {change && (
            <p className="text-[13px] text-text-secondary">
              {change.full
                ? t("insightsPage.netWorth.sub", {
                    change: formatEur(change.value, "sum", getBaseCurrency(), true),
                    month: formatMonthLabel(data.month),
                  })
                : t("insightsPage.netWorth.subSince", {
                    change: formatEur(change.value, "sum", getBaseCurrency(), true),
                    start: formatMonthLabel(change.since),
                  })}
            </p>
          )}
        </div>
        {current && (
          <span className="num text-[34px] leading-[normal]">
            {formatEur(current.value, "sum")}
          </span>
        )}
      </div>
      <div
        role="img"
        aria-label={t("insightsPage.netWorth.label")}
        className="relative aspect-[1000/220] w-full"
      >
        <svg
          viewBox={`0 0 ${W} ${H}`}
          aria-hidden
          className="absolute inset-0 h-full w-full overflow-visible"
        >
          <path d={area} fill="rgb(var(--c-text-primary))" opacity={0.045} />
          <path
            d={line}
            fill="none"
            stroke="rgb(var(--c-text-primary))"
            strokeWidth={2}
            strokeLinejoin="round"
          />
          {shownAt >= first && shownAt <= first + span && (
            <line
              x1={x(shownAt)}
              x2={x(shownAt)}
              y1={10}
              y2={BOTTOM}
              stroke="rgb(var(--c-insight-mark-soft))"
              strokeDasharray="2 4"
            />
          )}
          {high && highAt !== null && (
            <circle cx={x(highAt)} cy={y(high.value)} r={4} fill="rgb(var(--c-text-primary))" />
          )}
          {tip && tipAt !== null && (
            <>
              <line
                x1={x(tipAt)}
                x2={x(tipAt)}
                y1={10}
                y2={BOTTOM}
                stroke="rgb(var(--c-text-primary))"
              />
              <circle
                cx={x(tipAt)}
                cy={y(tip.value)}
                r={4}
                fill="rgb(var(--c-bg-surface))"
                stroke="rgb(var(--c-text-primary))"
                strokeWidth={1.5}
              />
            </>
          )}
        </svg>
        {high && highAt !== null && (
          <span
            className="absolute whitespace-nowrap text-[11.5px] font-semibold text-text-primary"
            style={{
              left: toPercent(x(highAt), W),
              top: toPercent(y(high.value), H),
              transform: `translate(${SHIFT[edgeAlign((highAt - first) / span)]}, -170%)`,
            }}
          >
            {t("insightsPage.netWorth.high", { value: formatEur(high.value, "sum") })}
          </span>
        )}
        {years.map((o) => (
          <span
            key={o}
            className="absolute bottom-0 text-[11.5px] text-text-muted"
            style={{ left: toPercent(x(o), W) }}
          >
            {Math.floor(o / 12)}
          </span>
        ))}
        <div
          className="absolute inset-0 cursor-crosshair"
          onPointerMove={onMove}
          onPointerLeave={() => setHover(null)}
        />
        {tip && tipAt !== null && (
          <div
            className="pointer-events-none absolute whitespace-nowrap rounded-input bg-[color:rgb(var(--pill-bg))] px-3 py-2 text-[13px] text-[color:rgb(var(--pill-ink))]"
            style={{
              left: toPercent(x(tipAt), W),
              top: toPercent(y(tip.value), H),
              transform: `translate(${edgeAlign((tipAt - first) / span) === "end" ? "-100%" : "-50%"}, -130%)`,
            }}
          >
            {formatMonthLabel(tip.month)} ·{" "}
            <span className="tabular-nums">{formatEur(tip.value, "sum")}</span>
          </div>
        )}
      </div>
    </section>
  );
}
