"use client";

/**
 * Over the years (her brief, §6): the row of six, the picker over every category, the chart that
 * lays each year over the one before it, and the grid of every month at once.
 *
 * The page owns the row, the chosen category, the view and the month. This draws them and reports
 * a choice through `onSelect`, which is where replacing in place happens: one rule for the tabs,
 * the picker, the findings, the slope and the grid.
 */
import { useRef, useState, type KeyboardEvent, type PointerEvent, type RefObject } from "react";

import { Popover, PopoverAnchor, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { useCategoryName } from "@/hooks/queries/categories";
import { useT } from "@/lib/i18n/context";
import type { InsightsCategory, InsightsCompareMode, InsightsMonth } from "@/lib/types";
import {
  NOT_MEASURED,
  cn,
  formatAxisLabel,
  formatEur,
  formatMonthLabel,
  formatPercent,
  monthLabel,
} from "@/lib/utils";

import {
  axisTicks,
  bandRect,
  hoverIndex,
  linearScale,
  pointedThinYear,
  spreadLabels,
  toPercent,
  yearsDomain,
} from "./geometry";
import { AllAtOnce } from "./all-at-once";
import { tripPlace } from "./trip-place";
import { boundDay } from "./same-days";
import { useRenderedHeight } from "./use-rendered-height";

type View = "years" | "all";
type CategoryName = (id: string, fallback: string) => string;

interface YearsProps {
  data: InsightsMonth;
  row: readonly string[];
  selected: string | null;
  view: View;
  onView: (view: View) => void;
  onSelect: (categoryId: string) => void;
  onPickMonth: (month: string) => void;
  /** The masthead's comparison: the differences in the row and in the picker follow it. */
  compare?: InsightsCompareMode;
}

/* Her viewBox: 1000 × 360, the plot from x 56 to 910 and from y 28 to 324, twelve months across. */
const W = 1000;
const H = 360;
const LEFT = 56;
const RIGHT = 910;
const TOP = 28;
const BOTTOM = 324;
const STEP = (RIGHT - LEFT) / 11;
const xOf = (month: number) => LEFT + month * STEP;

/* The row fades out at its right edge rather than cutting a name in half. */
const FADE = "linear-gradient(to right, black calc(100% - 36px), transparent)";

/* End labels: the shown year in ink, the other years muted, "normal" in the quietest ink, and a
   thin line pointed at in the ochre ink (her §3.2, #1666). */
const TONE = {
  shown: "font-semibold text-text-primary",
  other: "text-text-muted",
  normal: "text-text-subtle",
  thin: "font-semibold text-insight-mark",
} as const;

/* Her §3.2: a thin line is pointed at within 14 units of the 1000-wide viewBox. */
const POINT_WITHIN = 14;

interface YearLine {
  year: number;
  /** `gapBefore`: the month before this one was withheld (a missing rate), so the line breaks. */
  points: { month: number; value: number; gapBefore?: boolean }[];
}

interface EndLabel {
  key: string;
  text: string;
  x: number;
  y: number;
  tone: keyof typeof TONE;
  edge: boolean;
}

/** The difference against the chosen comparison, or the dash when there is nothing to compare. */
function deltaText(category: InsightsCategory, compare: InsightsCompareMode): string {
  const delta = category.delta_pct[compare];
  return typeof delta === "number" ? formatPercent(delta, true) : NOT_MEASURED;
}

/**
 * The shown year in full ink, the year before at .34 and anything older at .18: the brief's
 * weights. Her drawing gives .34 to both neighbours of the shown year.
 */
function lineInk(year: number, shownYear: number): { opacity: number; width: number } {
  if (year === shownYear) return { opacity: 1, width: 2.6 };
  return year === shownYear - 1 ? { opacity: 0.34, width: 1.4 } : { opacity: 0.18, width: 1.3 };
}

/** The picker's families (brief §6), in the order the server lists the categories. */
function familiesOf(
  categories: readonly InsightsCategory[],
  name: CategoryName,
): { id: string; name: string; items: InsightsCategory[] }[] {
  const families = new Map<string, { id: string; name: string; items: InsightsCategory[] }>();
  for (const c of categories) {
    const family = families.get(c.family_id) ?? {
      id: c.family_id,
      name: name(c.family_id, c.family_name),
      items: [],
    };
    family.items.push(c);
    families.set(c.family_id, family);
  }
  return [...families.values()];
}

/** A year's line through its months, in viewBox units. */
function pathOf(line: YearLine, y: (value: number) => number): string {
  return line.points
    .map((p, k) => `${k && !p.gapBefore ? "L" : "M"}${xOf(p.month)} ${y(p.value)}`)
    .join(" ");
}

/**
 * A year's months as points. A month a missing rate withheld is no point, and the line breaks there
 * rather than joining its neighbours across it, as the ribbon does (#1581, #1748).
 */
function pointsOf(values: readonly (number | null | undefined)[]): YearLine["points"] {
  const points: YearLine["points"] = [];
  let gap = false;
  values.forEach((value, month) => {
    if (value === null || (value !== undefined && !Number.isFinite(value))) {
      gap = points.length > 0;
      return;
    }
    if (value === undefined) return;
    points.push(gap ? { month, value, gapBefore: true } : { month, value });
    gap = false;
  });
  return points;
}

/**
 * The years drawn: the shown month's year and at most two before it ("at most three years"), each
 * from its first month on the ledger to its last — January to December, as the brief (§6) and her
 * drawing draw the shown year too; the running year simply has no months after today's.
 *
 * dates-stay-dates:not-a-timeline — each line is January to December of one known year, placed by
 * its month NUMBER: twelve slots by construction, with no gap to draw and no distance to get wrong.
 */
function yearLines(
  category: InsightsCategory,
  months: readonly string[],
  shownYear: number,
): YearLine[] {
  const index = new Map(months.map((m, i) => [m, i] as const));
  const lines: YearLine[] = [];
  for (let year = shownYear - 2; year <= shownYear; year++) {
    const points = pointsOf(
      Array.from({ length: 12 }, (_, month) => {
        const at = index.get(`${year}-${String(month + 1).padStart(2, "0")}`);
        return at === undefined ? undefined : category.values[at];
      }),
    );
    if (points.length > 0) lines.push({ year, points });
  }
  return lines;
}

export function Years({
  data,
  row,
  selected,
  view,
  onView,
  onSelect,
  onPickMonth,
  compare = "prev",
}: YearsProps) {
  const t = useT();
  const name = useCategoryName();
  const rowRef = useRef<HTMLDivElement>(null);
  const byId = new Map(data.categories.map((c) => [c.id, c] as const));
  const tabs = row.flatMap((id) => byId.get(id) ?? []);
  const chosen =
    (selected === null ? undefined : byId.get(selected)) ?? tabs[0] ?? data.categories[0];
  if (!chosen) return null;

  return (
    <section id="insights-years" className="flex flex-col gap-[22px]">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex flex-col gap-1.5">
          <h2 className="font-serif text-[30px] leading-[normal]">
            {t("insightsPage.years.title")}
          </h2>
          <p className="text-[13px] text-text-secondary">{t("insightsPage.years.sub")}</p>
        </div>
        <div
          role="group"
          aria-label={t("insightsPage.years.viewLabel")}
          className="flex gap-1 rounded-full border border-border p-1"
        >
          {(["years", "all"] as const).map((v) => (
            <button
              key={v}
              type="button"
              aria-pressed={view === v}
              onClick={() => onView(v)}
              className={cn(
                "h-[30px] rounded-full px-[14px] text-[13px] font-semibold",
                view === v ? "segmented-item-on" : "text-text-secondary hover:text-text-primary",
              )}
            >
              {v === "years" ? t("insightsPage.years.viewYears") : t("insightsPage.years.viewAll")}
            </button>
          ))}
        </div>
      </div>

      {view === "years" ? (
        <>
          <div ref={rowRef} className="relative flex items-stretch gap-5 border-b border-border">
            <div
              role="group"
              aria-label={t("insightsPage.years.rowLabel")}
              className="no-scrollbar flex min-w-0 gap-[22px] overflow-x-auto pr-[28px]"
              style={{ maskImage: FADE, WebkitMaskImage: FADE }}
            >
              {tabs.map((c) => {
                const on = c.id === chosen.id;
                return (
                  <button
                    key={c.id}
                    type="button"
                    aria-pressed={on}
                    onClick={() => onSelect(c.id)}
                    className={cn(
                      "flex flex-none flex-col items-start gap-[3px] pb-[12px] pt-[10px] text-left",
                      on && "shadow-[inset_0_-2px_0_rgb(var(--c-text-primary))]",
                    )}
                  >
                    <span
                      className={cn(
                        "whitespace-nowrap font-serif text-[17px]",
                        on ? "italic text-text-primary" : "text-text-secondary",
                      )}
                    >
                      {name(c.id, c.name)}
                    </span>
                    <span className="whitespace-nowrap text-[11.5px] tabular-nums text-text-muted">
                      {formatEur(c.value, "sum")} · {deltaText(c, compare)}
                    </span>
                  </button>
                );
              })}
            </div>
            <div className="flex-1" />
            <Picker
              data={data}
              row={row}
              chosen={chosen.id}
              compare={compare}
              onSelect={onSelect}
              anchor={rowRef}
            />
          </div>
          <YearsChart data={data} category={chosen} />
        </>
      ) : (
        <AllAtOnce data={data} onSelect={onSelect} onView={onView} onPickMonth={onPickMonth} />
      )}
    </section>
  );
}

/**
 * "All N ▾": every category by family, searchable, the chosen one ticked and those in the row
 * dotted. Enter takes the first match in the order shown; Esc and a click outside close it.
 */
function Picker({
  data,
  row,
  chosen,
  compare,
  onSelect,
  anchor,
}: {
  data: InsightsMonth;
  row: readonly string[];
  chosen: string;
  compare: InsightsCompareMode;
  onSelect: (categoryId: string) => void;
  /** The row of six: the list hangs from it, 6px under its hairline, as she draws it. */
  anchor: RefObject<HTMLDivElement | null>;
}) {
  const t = useT();
  const name = useCategoryName();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState("");
  const inputRef = useRef<HTMLInputElement>(null);

  const needle = query.trim().toLowerCase();
  const families = familiesOf(data.categories, name)
    .map((family) => ({
      ...family,
      items: family.items.filter(
        (c) => !needle || name(c.id, c.name).toLowerCase().includes(needle),
      ),
    }))
    .filter((family) => family.items.length > 0);
  // Where a choice from outside the row lands: the chosen category's slot, or the last slot when
  // the chosen category is not in the row (brief §6). The page does the replacing; this says where.
  const target = row.includes(chosen) ? chosen : row[row.length - 1];
  const landsOn = data.categories.find((c) => c.id === target);

  const close = () => {
    setOpen(false);
    setQuery("");
  };
  const pick = (id: string) => {
    close();
    onSelect(id);
  };
  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    // Enter takes the first match in the order shown; her drawing has no arrow keys here.
    if (e.key !== "Enter") return;
    e.preventDefault();
    const first = families[0]?.items[0];
    if (first) pick(first.id);
  };

  return (
    <Popover open={open} onOpenChange={(next) => (next ? setOpen(true) : close())}>
      <PopoverAnchor virtualRef={anchor as RefObject<HTMLDivElement>} />
      <PopoverTrigger asChild>
        <button
          type="button"
          className="mb-[6px] flex h-[34px] flex-none items-center gap-2 self-center whitespace-nowrap rounded-full border border-border-strong bg-bg-surface px-[14px] text-[13px] font-semibold"
        >
          {t("insightsPage.picker.button", { n: data.categories.length })}
          <span aria-hidden className="text-[10px] text-text-muted">
            ▾
          </span>
        </button>
      </PopoverTrigger>
      <PopoverContent
        bare
        align="end"
        sideOffset={6}
        aria-label={t("insightsPage.picker.label")}
        onOpenAutoFocus={(e) => {
          // The search field, not the first row: she draws the list as something you type into.
          e.preventDefault();
          inputRef.current?.focus();
        }}
        className="flex max-h-[400px] w-[330px] flex-col overflow-hidden rounded-[16px] border border-[color:rgb(var(--card-line))] bg-bg-overlay shadow-overlay"
      >
        <div className="flex flex-col gap-1.5 border-b border-border-soft px-[10px] pb-[8px] pt-[10px]">
          <input
            ref={inputRef}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={onKeyDown}
            placeholder={t("insightsPage.picker.search")}
            aria-label={t("insightsPage.picker.search")}
            className="h-9 w-full rounded-input border border-border-strong bg-bg-surface px-[12px] text-[13px] text-text-primary outline-none"
          />
          {landsOn && (
            <p className="px-[2px] text-[11.5px] leading-[1.4] text-text-muted">
              {t("insightsPage.picker.hint", { name: name(landsOn.id, landsOn.name) })}
            </p>
          )}
        </div>
        <div className="overflow-y-auto px-[6px] pb-[8px] pt-[4px]">
          {families.map((family) => (
            <div key={family.id} className="flex flex-col">
              <span className="label-micro px-[8px] pb-[3px] pt-[9px]">{family.name}</span>
              {family.items.map((c) => {
                const on = c.id === chosen;
                return (
                  <button
                    key={c.id}
                    type="button"
                    aria-current={on || undefined}
                    onClick={() => pick(c.id)}
                    className={cn(
                      "grid grid-cols-[14px_minmax(0,1fr)_auto_44px] items-baseline gap-2 rounded-input px-[8px] py-[6px] text-left hover:bg-bg-elevated",
                      on && "bg-bg-elevated",
                    )}
                  >
                    <span aria-hidden className="text-[11.5px] text-insight-mark">
                      {on ? "✓" : row.includes(c.id) ? "•" : ""}
                    </span>
                    {/* 15 in her drawing, 13 by her answer of 28 September (§3): a caption in a
                        narrow panel stays under the table's names. */}
                    <span className={cn("truncate font-serif text-[13px]", on && "font-semibold")}>
                      {name(c.id, c.name)}
                    </span>
                    <span className="text-[11.5px] tabular-nums text-text-primary">
                      {formatEur(c.value, "sum")}
                    </span>
                    <span className="text-right text-[11.5px] tabular-nums text-text-muted">
                      {deltaText(c, compare)}
                    </span>
                  </button>
                );
              })}
            </div>
          ))}
          {families.length === 0 && (
            <p className="px-[8px] py-[14px] text-[13px] text-text-muted">
              {t("insightsPage.picker.empty")}
            </p>
          )}
        </div>
      </PopoverContent>
    </Popover>
  );
}

/** The chart card: every drawn year over the one before it, the band, the shown month, pointing. */
function YearsChart({ data, category }: { data: InsightsMonth; category: InsightsCategory }) {
  const t = useT();
  const name = useCategoryName();
  const [hover, setHover] = useState<number | null>(null);
  const [hoverY, setHoverY] = useState<number | null>(null);
  const [plotRef, plotHeight] = useRenderedHeight();
  // Her spacing is in pixels; the drawing is in viewBox units that scale with the column.
  const unit = plotHeight ? H / plotHeight : 1;

  const shownYear = Number(data.month.slice(0, 4));
  const shownMonth = Number(data.month.slice(5, 7)) - 1;
  const lines = yearLines(category, data.months, shownYear);
  // THE THIN LINES (her §3.1, #1666): every year before the three marked ones, in the prices of the
  // shown year as the server converted them, drawn behind the marked years.
  const thin: YearLine[] = (category.earlier ?? [])
    .map((line) => ({
      year: line.year,
      points: pointsOf(line.values),
    }))
    .filter((line) => line.points.length > 0);
  const bandLo = category.band?.[0];
  const bandHi = category.band?.[1];
  // Over every month of the three marked years and the (converted) thin lines together, her §3.1:
  // the axis stands still while the shown month steps inside a year, and holds every line drawn.
  // The band and the normal are inside that range or widen it.
  const marked = data.months.flatMap((m, i) => {
    const year = Number(m.slice(0, 4));
    const value = category.values[i];
    return year >= shownYear - 2 && year <= shownYear && value != null ? [value] : [];
  });
  const [lo, hi] = yearsDomain(
    [
      ...marked,
      ...thin.flatMap((line) => line.points.map((p) => p.value)),
      ...(bandLo === undefined || bandHi === undefined ? [] : [bandLo, bandHi]),
      ...(category.normal === null ? [] : [category.normal]),
    ].filter(Number.isFinite),
  );
  const y = linearScale(lo, hi, BOTTOM, TOP);
  const ticks = axisTicks(lo, hi);
  const band =
    bandLo === undefined || bandHi === undefined
      ? null
      : bandRect(bandLo, bandHi, y, 6 * unit, TOP, BOTTOM);
  const shown = lines
    .find((line) => line.year === shownYear)
    ?.points.find((p) => p.month === shownMonth);
  // Her §3.3: a trip is named at the month it began, in any of the three marked years, on a
  // category it paid for; above the HIGHEST marked line in that month, on a patch of the card's
  // ground so no line runs through it. Two in one month: the one with more payments, then the
  // later year, since the labels would share a place.
  const trips = new Map<number, { place: string; top: number; payments: number; year: number }>();
  for (const trip of data.chart_trips ?? []) {
    if (!trip.category_ids.includes(category.id)) continue;
    const year = Number(trip.start.slice(0, 4));
    const month = Number(trip.start.slice(5, 7)) - 1;
    const tops = lines.flatMap((line) =>
      line.points.filter((p) => p.month === month).map((p) => y(p.value)),
    );
    if (!lines.some((line) => line.year === year) || tops.length === 0) continue;
    const held = trips.get(month);
    if (
      held &&
      (held.payments > trip.payments || (held.payments === trip.payments && held.year > year))
    )
      continue;
    trips.set(month, {
      place: tripPlace(trip),
      top: Math.min(...tops),
      payments: trip.payments,
      year,
    });
  }
  // Her §3.2: at the month under the pointer, the nearest line within 14 units — when it is thin.
  const lit =
    hover === null || hoverY === null
      ? null
      : pointedThinYear(
          [
            ...lines.map((line) => ({ line, isThin: false })),
            ...thin.map((line) => ({ line, isThin: true })),
          ].flatMap(({ line, isThin }) => {
            const point = line.points.find((p) => p.month === hover);
            return point ? [{ year: line.year, y: y(point.value), thin: isThin }] : [];
          }),
          hoverY,
          POINT_WITHIN,
        );
  const litLine = lit === null ? null : (thin.find((line) => line.year === lit) ?? null);

  // A year's label at the end of its line, "normal" at the band's height on the right edge. The
  // ones on the right edge share one x and are pushed 20px apart (brief §6); a line that stops
  // earlier (the shown year, part-way through) stands alone.
  const ends = lines.map((line): EndLabel => {
    const last = line.points[line.points.length - 1]!;
    return {
      key: String(line.year),
      text: String(line.year),
      x: xOf(last.month),
      y: y(last.value),
      tone: line.year === shownYear ? "shown" : "other",
      edge: last.month === 11,
    };
  });
  if (category.normal !== null) {
    ends.push({
      key: "normal",
      text: t("insightsPage.years.normal"),
      x: xOf(11),
      y: y(category.normal),
      tone: "normal",
      edge: true,
    });
  }
  // The thin line pointed at joins the labels on the right edge, and their pushing apart (§3.2).
  if (litLine) {
    const end =
      litLine.points.find((p) => p.month === 11) ?? litLine.points[litLine.points.length - 1]!;
    ends.push({
      key: "thin",
      text: String(litLine.year),
      x: xOf(11),
      y: y(end.value),
      tone: "thin",
      edge: true,
    });
  }
  const edge = ends.filter((label) => label.edge);
  const pushed = spreadLabels(
    edge.map((label) => label.y),
    20 * unit,
    TOP,
    BOTTOM,
  );
  const labels = ends.map((label) =>
    label.edge ? { ...label, y: pushed[edge.indexOf(label)]! } : label,
  );

  const tip =
    hover === null
      ? []
      : [...lines].reverse().flatMap((line) => {
          const point = line.points.find((p) => p.month === hover);
          return point ? [{ year: line.year, value: point.value }] : [];
        });
  const lastYear = `${shownYear - 1}-${data.month.slice(5, 7)}`;
  // ONE WAY OF COUNTING IN ONE LINE (#1568, her answer of 26 September 2026). In the running
  // month the value and the normal count to today's day, so the year earlier does too (the
  // server's `year_earlier`) and says so: "September 2025 up to the 15th". The lines stay whole
  // months.
  const upTo = boundDay(data.through_day, lastYear);
  const title = name(category.id, category.name);
  const litTip =
    hover === null || litLine === null ? undefined : litLine.points.find((p) => p.month === hover);
  const onMove = (e: PointerEvent<HTMLDivElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    setHover(hoverIndex(e.clientX - box.left, box.width, W, LEFT, STEP, 12));
    setHoverY(box.height > 0 ? ((e.clientY - box.top) / box.height) * H : null);
  };

  return (
    <div
      data-insights-chart
      className="flex flex-col gap-[14px] rounded-[22px] border border-border bg-bg-surface px-[28px] pb-[20px] pt-[28px]"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-4">
        <h3 className="font-serif text-[19px] leading-[normal]">
          {t("insightsPage.years.chartTitle", { name: title })}
        </h3>
        <p className="text-[13px] text-text-secondary">
          {t(upTo ? "insightsPage.years.chartSubUpTo" : "insightsPage.years.chartSub", {
            month: formatMonthLabel(data.month),
            value: formatEur(category.value, "sum"),
            normal: formatEur(category.normal, "sum"),
            previousMonth: formatMonthLabel(lastYear),
            previous: formatEur(category.year_earlier, "sum"),
            day: upTo ?? "",
          })}
        </p>
      </div>
      <div
        ref={plotRef}
        role="img"
        aria-label={t("insightsPage.years.chartLabel", { name: title })}
        className="relative aspect-[1000/360] w-full"
      >
        <svg
          viewBox={`0 0 ${W} ${H}`}
          aria-hidden
          className="absolute inset-0 h-full w-full overflow-visible"
        >
          {ticks.map((v) => (
            <line
              key={v}
              x1={LEFT}
              x2={RIGHT}
              y1={y(v)}
              y2={y(v)}
              stroke="rgb(var(--c-border))"
              strokeWidth={1}
            />
          ))}
          {band && (
            <rect
              x={LEFT}
              y={band.y}
              width={RIGHT - LEFT}
              height={band.height}
              rx={4}
              fill="rgb(var(--c-text-primary))"
              opacity={0.055}
            />
          )}
          <line
            x1={xOf(shownMonth)}
            x2={xOf(shownMonth)}
            y1={20}
            y2={BOTTOM}
            stroke="rgb(var(--c-insight-mark-soft))"
            strokeWidth={1}
            strokeDasharray="2 4"
          />
          {hover !== null && (
            <line
              x1={xOf(hover)}
              x2={xOf(hover)}
              y1={20}
              y2={BOTTOM}
              stroke="rgb(var(--c-text-primary))"
              strokeOpacity={0.35}
              strokeWidth={1}
            />
          )}
          {thin
            .filter((line) => line.year !== lit)
            .map((line) => (
              <path
                key={`thin-${line.year}`}
                d={pathOf(line, y)}
                fill="none"
                stroke="rgb(var(--c-text-primary))"
                strokeOpacity={0.09}
                strokeWidth={1}
                strokeLinejoin="round"
              />
            ))}
          {lines.map((line) => {
            const ink = lineInk(line.year, shownYear);
            return (
              <path
                key={line.year}
                d={pathOf(line, y)}
                fill="none"
                stroke="rgb(var(--c-text-primary))"
                strokeOpacity={ink.opacity}
                strokeWidth={ink.width}
                strokeLinejoin="round"
                strokeLinecap="round"
              />
            );
          })}
          {litLine && (
            <path
              d={pathOf(litLine, y)}
              fill="none"
              stroke="rgb(var(--c-insight-mark-soft))"
              strokeWidth={2}
              strokeLinejoin="round"
              strokeLinecap="round"
            />
          )}
          {shown && (
            <circle
              cx={xOf(shownMonth)}
              cy={y(shown.value)}
              r={5}
              fill="rgb(var(--c-bg-surface))"
              stroke="rgb(var(--c-insight-mark))"
              strokeWidth={2}
            />
          )}
        </svg>
        {ticks.map((v) => (
          <span
            key={v}
            className="absolute left-0 -translate-y-1/2 text-[11.5px] tabular-nums text-text-muted"
            style={{ top: toPercent(y(v), H) }}
          >
            {formatAxisLabel(v, ticks)}
          </span>
        ))}
        {Array.from({ length: 12 }, (_, m) => (
          <span
            key={m}
            // Twelve names do not fit a phone's width: every other one, counted from the shown month.
            className={cn(
              "absolute bottom-0 -translate-x-1/2 text-[11.5px]",
              m === shownMonth ? "font-semibold text-insight-mark" : "text-text-muted",
              Math.abs(m - shownMonth) % 2 === 1 && "max-sm:hidden",
            )}
            style={{ left: toPercent(xOf(m), W) }}
          >
            {monthLabel(m + 1)}
          </span>
        ))}
        {labels.map((label) => (
          <span
            key={label.key}
            className={cn("absolute whitespace-nowrap text-[11.5px]", TONE[label.tone])}
            style={{
              left: toPercent(label.x, W),
              top: toPercent(label.y, H),
              transform: "translate(10px, -50%)",
            }}
          >
            {label.text}
          </span>
        ))}
        {[...trips].map(([month, trip]) => (
          // 15 in her drawing, 13 by her answer of 28 September (§3): a caption inside the chart.
          <span
            key={month}
            className="absolute whitespace-nowrap rounded-[4px] bg-bg-surface px-1 font-serif text-[13px] italic text-insight-mark"
            style={{
              left: toPercent(xOf(month), W),
              top: toPercent(trip.top, H),
              transform: "translate(-50%, -140%)",
            }}
          >
            {trip.place}
          </span>
        ))}
        <div
          className="absolute inset-0 cursor-crosshair"
          onPointerMove={onMove}
          onPointerLeave={() => {
            setHover(null);
            setHoverY(null);
          }}
        />
        {hover !== null && tip.length > 0 && (
          <div
            className="pointer-events-none absolute top-[4%] flex min-w-[150px] flex-col gap-1.5 rounded-card bg-[color:rgb(var(--pill-bg))] px-[14px] py-[12px] text-[color:rgb(var(--pill-ink))] shadow-overlay"
            style={{
              left: toPercent(xOf(hover), W),
              transform: hover > 8 ? "translateX(calc(-100% - 14px))" : "translateX(14px)",
            }}
          >
            <span className="label-micro text-[color:rgb(var(--pill-ink)/0.72)]">
              {monthLabel(hover + 1, false)}
            </span>
            {tip.map((row) => (
              <div
                key={row.year}
                className={cn(
                  "flex justify-between gap-[18px] text-[13px]",
                  row.year !== shownYear && "opacity-70",
                )}
              >
                <span>{row.year}</span>
                <span className="num text-[17px] leading-none">{formatEur(row.value, "sum")}</span>
              </div>
            ))}
            {litLine && litTip && (
              <div className="flex justify-between gap-[18px] text-[13px] text-[color:rgb(var(--c-masthead-accent))]">
                <span>{litLine.year}</span>
                <span className="num text-[17px] leading-none">
                  {formatEur(litTip.value, "sum")}
                </span>
              </div>
            )}
          </div>
        )}
      </div>
      {thin.length > 0 && (
        <p className="text-[11.5px] leading-[normal] text-text-muted">
          {data.earlier_prices?.available === false
            ? t("insightsPage.years.thinFootAsSpent", {
                count: thin.length,
                // A year, not a quantity: no thousands separator.
                first: String(thin[0]!.year),
              })
            : t("insightsPage.years.thinFoot", {
                count: thin.length,
                first: String(thin[0]!.year),
                year: shownYear,
              })}
        </p>
      )}
    </div>
  );
}
