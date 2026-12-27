"use client";

/**
 * How it shifts (her brief, §7; renamed and fed by two years in her answer to #1662, §5, #1664):
 * each category's share of a year's spending, the earlier year on the left and the later on the
 * right, on a square-root scale so a small category is not pressed flat against the axis. The two
 * years are picked at the table's year heads; the page holds them.
 *
 * The seven largest of the later year are drawn, plus the chosen or pointed-at category when it
 * falls outside them: up to eight lines, as the brief says (her drawing swaps out the seventh
 * instead). Pointing is shared with the table: a row pointed at there lights its line here.
 */
import { Fragment } from "react";

import { useCategoryName } from "@/hooks/queries/categories";
import { useT } from "@/lib/i18n/context";
import type { InsightsMonth, InsightsYearsSlope } from "@/lib/types";
import { cn, formatPercent, monthLabel } from "@/lib/utils";

import { clusterLabels, slopeMovers, slopeScale, toPercent } from "./geometry";
import { useRenderedHeight } from "./use-rendered-height";

/* Her viewBox: 600 × 400, last year's axis at x 210, this year's at 390, shares from y 384 up. */
const W = 600;
const H = 400;
const THEN = 210;
const NOW = 390;
const LARGEST = 7;
const LABEL = "absolute flex -translate-y-1/2 gap-1.5 whitespace-nowrap text-[13px]";

export function Slope({
  data,
  slope,
  selected,
  onSelect,
  pointed,
  onPoint,
}: {
  /** For the categories' names. */
  data: InsightsMonth;
  slope: InsightsYearsSlope | null;
  selected: string | null;
  onSelect: (categoryId: string) => void;
  pointed: string | null;
  onPoint: (categoryId: string | null) => void;
}) {
  const t = useT();
  const name = useCategoryName();
  const [plotRef, plotHeight] = useRenderedHeight();
  // No second year, no slope (her brief, §10): the section waits until there is one.
  if (!slope || slope.shares.length === 0) return null;

  // Her 15px per label line, in the viewBox units the plot is drawn in.
  const gap = 15 * (plotHeight ? H / plotHeight : 1);
  const focus = pointed ?? selected;
  const ranked = [...slope.shares].sort((a, b) => b.current - a.current);
  const lines = ranked.slice(0, LARGEST);
  const outside = ranked.find((share) => share.category_id === focus);
  if (outside && !lines.includes(outside)) lines.push(outside);
  const lit = lines.find((share) => share.category_id === focus) ?? lines[0]!;
  const y = slopeScale(
    lines.flatMap((share) => [share.previous, share.current]),
    16,
    384,
  );
  const before = clusterLabels(
    lines.map((share) => y(share.previous)),
    gap,
    18,
    392,
  );
  const after = clusterLabels(
    lines.map((share) => y(share.current)),
    gap,
    18,
    392,
  );
  const { grower, shrinker } = slopeMovers(slope.shares);
  const label = (id: string) => name(id, data.categories.find((c) => c.id === id)?.name ?? id);
  const years = { previousYear: String(slope.previous_year), year: String(slope.year) };

  return (
    <section className="flex flex-col gap-[18px]">
      <div className="flex flex-col gap-1.5">
        <h2 className="font-serif text-[30px] leading-[normal]">
          {t("insightsPage.slope.shiftTitle")}
        </h2>
        <p className="text-[13px] text-text-secondary">
          {/* Her answer of 28 September, §1b: a part of a year says which part, at either end. */}
          {t("insightsPage.slope.subYears", {
            previousYear:
              slope.previous_from === null
                ? years.previousYear
                : t("insightsPage.slope.yearFrom", {
                    year: years.previousYear,
                    month: monthLabel(slope.previous_from, false),
                  }),
            year: slope.running
              ? t("insightsPage.slope.yearThrough", {
                  year: years.year,
                  month: monthLabel(slope.through_month, false),
                })
              : years.year,
          })}
        </p>
      </div>
      <div ref={plotRef} className="relative aspect-[600/400] w-full">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          role="img"
          aria-label={t("insightsPage.slope.label", years)}
          className="absolute inset-0 h-full w-full overflow-visible"
        >
          <line x1={THEN} x2={THEN} y1={16} y2={384} stroke="rgb(var(--c-border))" />
          <line x1={NOW} x2={NOW} y1={16} y2={384} stroke="rgb(var(--c-border))" />
          {lines.map((share) => (
            <line
              key={share.category_id}
              x1={THEN}
              x2={NOW}
              y1={y(share.previous)}
              y2={y(share.current)}
              stroke="rgb(var(--c-text-primary))"
              strokeOpacity={0.22}
              strokeWidth={1.3}
            />
          ))}
          <line
            x1={THEN}
            x2={NOW}
            y1={y(lit.previous)}
            y2={y(lit.current)}
            stroke="rgb(var(--c-text-primary))"
            strokeWidth={2.4}
            strokeLinecap="round"
          />
          <circle cx={THEN} cy={y(lit.previous)} r={4} fill="rgb(var(--c-text-primary))" />
          <circle cx={NOW} cy={y(lit.current)} r={4} fill="rgb(var(--c-text-primary))" />
        </svg>
        <span className="absolute left-[35%] top-0 -translate-x-1/2 -translate-y-full text-[11.5px] font-semibold tracking-[0.1em] text-text-muted">
          {slope.previous_year}
        </span>
        <span className="absolute left-[65%] top-0 -translate-x-1/2 -translate-y-full text-[11.5px] font-semibold tracking-[0.1em] text-text-muted">
          {slope.year}
        </span>
        {lines.map((share, i) => {
          const tone =
            share.category_id === lit.category_id
              ? "font-semibold text-text-primary"
              : "text-text-muted";
          // Pointing at a label lights its line; a click chooses the category (her brief, §7).
          const point = {
            onClick: () => onSelect(share.category_id),
            onPointerEnter: () => onPoint(share.category_id),
            onPointerLeave: () => onPoint(null),
            onFocus: () => onPoint(share.category_id),
            onBlur: () => onPoint(null),
          };
          return (
            <Fragment key={share.category_id}>
              <button
                type="button"
                {...point}
                className={cn(LABEL, tone)}
                style={{ right: "66.5%", top: toPercent(before[i]!, H) }}
              >
                <span>{label(share.category_id)}</span>
                <span className="tabular-nums">{formatPercent(share.previous)}</span>
              </button>
              <button
                type="button"
                {...point}
                className={cn(LABEL, tone)}
                style={{ left: "66.5%", top: toPercent(after[i]!, H) }}
              >
                <span className="tabular-nums">{formatPercent(share.current)}</span>
                <span>{label(share.category_id)}</span>
              </button>
            </Fragment>
          );
        })}
      </div>
      {(grower || shrinker) && (
        <p className="text-[13px] leading-[1.55] text-text-secondary [text-wrap:pretty]">
          {grower &&
            t("insightsPage.slope.grew", {
              name: label(grower.category_id),
              from: formatPercent(grower.previous),
              to: formatPercent(grower.current),
            })}
          {grower && shrinker ? " " : null}
          {shrinker && t("insightsPage.slope.shrank", { name: label(shrinker.category_id) })}
        </p>
      )}
    </section>
  );
}
