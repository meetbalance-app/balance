"use client";

/**
 * WHERE YOUR MONEY GOES (#1663; her answer to #1662, §4, drawn in `Balance - Insights v2`): every
 * expense category per year, per month of one year, or as a share of income, each cell coloured
 * against its own row.
 *
 * Every figure and every colour step comes from `GET /insights/years`: the comparison is always in
 * prices of now, whatever the button shows, and the server has made it. This picks which of the two
 * figures to show, formats it, and places it.
 */
import { useState } from "react";

import { ErrorState } from "@/components/dashboard/error-state";
import { useCategoryName } from "@/hooks/queries/categories";
import { useInsightsYears } from "@/hooks/use-api";
import { useT } from "@/lib/i18n/context";
import type {
  InsightsYears,
  InsightsYearsCell,
  InsightsYearsLens,
  InsightsYearsRow,
} from "@/lib/types";
import {
  NOT_MEASURED,
  cn,
  formatDecimal,
  formatEur,
  formatMonthLabel,
  monthLabel,
} from "@/lib/utils";

/**
 * The table's controls, every one optional: the Insights page passes them all, and a report block
 * (#1668) passes none and gets the same table as a still page — plain names, plain year heads, no
 * arrows and no link to every category.
 */
interface YearsTableProps {
  data: InsightsYears;
  /** Show each figure in prices of now; the colour compares in them whatever this says. */
  pricesOn?: boolean;
  /** The list behind "All N categories", open or closed, and its toggle. */
  more?: boolean;
  onMore?: (open: boolean) => void;
  /** The category open in Over the years (its name in 600), and the click that opens one. */
  selected?: string | null;
  onOpen?: (categoryId: string) => void;
  /** The two years How it shifts compares, and the click on a year head. */
  ends?: [number, number] | null;
  onPickYear?: (year: number) => void;
  /** The row pointed at here or in How it shifts, and the pointer on a row. */
  pointed?: string | null;
  onPoint?: (categoryId: string | null) => void;
  /** The arrows beside the range: the year (month lens) or window end to show next. */
  onStep?: (to: number) => void;
  /** Inside a report block, which is its own frame: no card of the table's own. */
  bare?: boolean;
}

interface WhereMoneyGoesProps {
  /** The category open in Over the years: its name stands in 600. */
  selected: string | null;
  /** A name was clicked: open it in Over the years. */
  onOpen: (categoryId: string) => void;
  /** The two years How it shifts compares (#1664): their heads carry a dot. */
  ends: [number, number] | null;
  /** A year head was clicked: the page moves one end of How it shifts to it. */
  onPickYear: (year: number) => void;
  /** The category pointed at here or in How it shifts: its row is lit. */
  pointed: string | null;
  onPoint: (categoryId: string | null) => void;
}

/* Her §4.4 steps: ochre above, ink below, none within 3 %. */
const GROUND: Record<number, string> = {
  2: "bg-insight-mark-soft/[0.42]",
  1: "bg-insight-mark-soft/20",
  [-1]: "bg-text-primary/[0.06]",
  [-2]: "bg-text-primary/[0.14]",
};
const LEGEND = [GROUND[-2], GROUND[-1], GROUND[1], GROUND[2]];

const LENSES: readonly InsightsYearsLens[] = ["year", "month", "income"];
const REST_ID = "rest";

/* Her §4.2 grids, and the width under which the card scrolls instead of squeezing. */
function gridOf(lens: InsightsYearsLens, columns: number): { cols: string; minWidth: string } {
  return lens === "month"
    ? { cols: "minmax(140px,1.3fr) repeat(12,minmax(44px,1fr)) 88px", minWidth: "780px" }
    : { cols: `minmax(160px,1.5fr) repeat(${columns},minmax(58px,1fr)) 88px`, minWidth: "740px" };
}

/** The sparkline of §4.5: every full year, the part in view darker; in the month lens a dot on the
 *  year shown. Positions only — the values are the server's. */
function Spark({ row, data }: { row: InsightsYearsRow; data: InsightsYears }) {
  const points = row.spark;
  if (points.length === 0) return <span />;
  const full = data.full_years;
  const first = full[0] ?? points[0]!.year;
  const span = Math.max(1, (full[full.length - 1] ?? first) - first);
  const values = points.map((p) => p.value);
  const lo = Math.min(...values);
  const range = Math.max(...values) - lo || 1;
  const x = (year: number) => 1 + ((year - first) / span) * 86;
  const y = (value: number) => 20 - ((value - lo) / range) * 18;
  const path = (list: typeof points) =>
    list
      .map((p, i) => `${i ? "L" : "M"}${x(p.year).toFixed(1)} ${y(p.value).toFixed(1)}`)
      .join(" ");
  const inView = data.lens === "month" ? [] : points.filter((p) => data.window.includes(p.year));
  const dot =
    data.lens === "month" && data.shown_year !== null
      ? points.find((p) => p.year === Math.min(data.shown_year!, full[full.length - 1] ?? 0))
      : undefined;
  return (
    <svg
      viewBox="0 0 88 22"
      aria-hidden
      className="block h-[22px] w-[88px] justify-self-end overflow-visible"
    >
      <path
        d={path(points)}
        fill="none"
        stroke="rgb(var(--c-text-primary))"
        strokeOpacity={0.25}
        strokeWidth={1.2}
        strokeLinejoin="round"
      />
      {inView.length > 0 ? (
        <path
          d={path(inView)}
          fill="none"
          stroke="rgb(var(--c-text-primary))"
          strokeOpacity={0.75}
          strokeWidth={1.4}
          strokeLinejoin="round"
          strokeLinecap="round"
        />
      ) : null}
      {dot ? (
        <circle cx={x(dot.year)} cy={y(dot.value)} r={2.5} fill="rgb(var(--c-insight-mark-soft))" />
      ) : null}
    </svg>
  );
}

export function WhereMoneyGoes({
  selected,
  onOpen,
  ends,
  onPickYear,
  pointed,
  onPoint,
}: WhereMoneyGoesProps) {
  const t = useT();
  const [lens, setLens] = useState<InsightsYearsLens>("year");
  // The year and income lenses share one window; the month lens steps through years of its own.
  const [windowEnd, setWindowEnd] = useState<number | undefined>(undefined);
  const [monthYear, setMonthYear] = useState<number | undefined>(undefined);
  const [prices, setPrices] = useState(false);
  const [more, setMore] = useState(false);
  const query = useInsightsYears(lens, lens === "month" ? monthYear : windowEnd);
  const data = query.data;

  if (!data) {
    return query.isError ? (
      <ErrorState onRetry={() => void query.refetch()} />
    ) : (
      <div className="h-[420px] animate-pulse rounded-[22px] bg-bg-elevated" />
    );
  }
  if (data.all_rows.length === 0) return null;

  const isShare = data.lens === "income";
  const pricesOn = prices && !isShare && data.prices.available;
  const pricesTitle = isShare
    ? t("insightsPage.table.pricesShare")
    : !data.prices.available
      ? t("insightsPage.table.pricesNone")
      : data.prices.through
        ? t("insightsPage.table.pricesThrough", { month: formatMonthLabel(data.prices.through) })
        : undefined;

  return (
    <section id="insights-where" className="flex flex-col gap-[22px]">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex flex-col gap-1.5">
          <h2 className="font-serif text-[30px] leading-[normal]">
            {t("insightsPage.table.title")}
          </h2>
          <p className="text-[13px] leading-[normal] text-text-secondary">
            {yearsSentence(data, t)}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-[10px]">
          <div
            role="group"
            aria-label={t("insightsPage.table.lensLabel")}
            className="flex gap-1 rounded-full border border-border p-1"
          >
            {LENSES.map((l) => (
              <button
                key={l}
                type="button"
                aria-pressed={lens === l}
                onClick={() => setLens(l)}
                className={cn(
                  "h-[30px] rounded-full px-[14px] text-[13px] font-semibold",
                  lens === l ? "segmented-item-on" : "text-text-primary",
                )}
              >
                {l === "year"
                  ? t("insightsPage.table.lensYear")
                  : l === "month"
                    ? t("insightsPage.table.lensMonth")
                    : t("insightsPage.table.lensIncome")}
              </button>
            ))}
          </div>
          <button
            type="button"
            aria-pressed={pricesOn}
            disabled={isShare || !data.prices.available}
            title={pricesTitle}
            onClick={() => setPrices((on) => !on)}
            className={cn(
              "h-10 rounded-full border px-4 text-[13px] font-semibold",
              pricesOn
                ? "segmented-item-on border-transparent"
                : "border-border-strong text-text-primary disabled:cursor-default disabled:text-text-subtle",
            )}
          >
            {data.prices.through
              ? t("insightsPage.table.pricesMonth", {
                  month: formatMonthLabel(data.prices.through),
                })
              : t("insightsPage.table.prices", { year: data.prices.year })}
          </button>
        </div>
      </div>

      <YearsTable
        data={data}
        pricesOn={pricesOn}
        more={more}
        onMore={setMore}
        selected={selected}
        onOpen={onOpen}
        ends={ends}
        onPickYear={onPickYear}
        pointed={pointed}
        onPoint={onPoint}
        onStep={(to) => (data.lens === "month" ? setMonthYear(to) : setWindowEnd(to))}
      />
    </section>
  );
}

/** The sentence under the table's title: what the figures are, and in which unit. */
export function yearsSentence(
  data: InsightsYears,
  t: (key: string, vars?: Record<string, string | number>) => string,
): string {
  if (data.lens === "month") {
    return t("insightsPage.table.subMonth", { year: data.shown_year ?? data.running_year });
  }
  return data.lens === "income"
    ? t("insightsPage.table.subIncome")
    : t("insightsPage.table.subYear");
}

export function YearsTable({
  data,
  pricesOn = false,
  more = false,
  onMore,
  selected = null,
  onOpen,
  ends = null,
  onPickYear,
  pointed = null,
  onPoint,
  onStep,
  bare = false,
}: YearsTableProps) {
  const t = useT();
  const name = useCategoryName();
  const isMonth = data.lens === "month";
  const isShare = data.lens === "income";
  const { cols, minWidth } = gridOf(data.lens, data.columns.length);
  const runningMonth = monthLabel(data.through_month, false);
  const hasRest = data.rows.some((r) => r.id === REST_ID);
  const rows = more ? data.all_rows : data.rows;
  // The lit row (her answer of 28 September, §7): the one pointed at, and at rest the category
  // chosen in Over the years; Other when the chosen one is summed into it.
  const litId = pointed ?? selected;
  const lit =
    litId === null
      ? null
      : rows.some((r) => r.id === litId)
        ? litId
        : hasRest && !more
          ? REST_ID
          : null;
  const lastFull = data.full_years[data.full_years.length - 1];

  const rowName = (row: InsightsYearsRow) =>
    row.id === REST_ID ? t("insightsPage.table.rest") : name(row.id, row.name ?? row.id);
  const figure = (value: number | null) =>
    value === null ? NOT_MEASURED : formatDecimal(value, isShare ? 1 : 0);
  const shownOf = (cell: { shown: number | null; real: number | null }) =>
    pricesOn ? cell.real : cell.shown;
  const whenOf = (column: number) =>
    isMonth
      ? `${monthLabel(column, false)} ${data.shown_year}`
      : column === data.running_year
        ? t("insightsPage.table.runningWhen", { year: column, month: runningMonth })
        : column === data.partial_year && data.partial_from !== null
          ? t("insightsPage.table.firstWhen", {
              year: column,
              month: monthLabel(data.partial_from, false),
            })
          : String(column);
  // Her answers of 28 September: the half first year (§1a) and the running month (§2) are muted
  // like the running year, their foot included.
  const mutedFoot = (column: number) =>
    isMonth
      ? data.shown_year === data.partial_year ||
        (data.shown_year === data.running_year && column === data.through_month)
      : column === data.running_year || column === data.partial_year;

  const versusOf = (cell: InsightsYearsCell, column: number): string | null => {
    if (cell.step === null || cell.deviation === null) return null;
    const pct = `${Math.round(Math.abs(cell.deviation) * 100)}%`;
    if (isMonth) {
      const month = monthLabel(column, false);
      if (cell.step === 0) return t("insightsPage.table.asUsualIn", { month });
      return cell.step > 0
        ? t("insightsPage.table.aboveOthersIn", { pct, month })
        : t("insightsPage.table.belowOthersIn", { pct, month });
    }
    if (cell.step === 0) return t("insightsPage.table.asAverage");
    return cell.step > 0
      ? t("insightsPage.table.aboveAverage", { pct })
      : t("insightsPage.table.belowAverage", { pct });
  };

  const labelOf = (row: InsightsYearsRow, cell: InsightsYearsCell, column: number): string => {
    const params = { name: rowName(row), when: whenOf(column) };
    if (cell.empty) return t("insightsPage.table.cellEmpty", params);
    const value = shownOf(cell);
    const versus = versusOf(cell, column);
    if (isShare) {
      const share = t("insightsPage.table.ofIncome", {
        value: value === null ? NOT_MEASURED : `${formatDecimal(value, 1)}%`,
      });
      return versus
        ? t("insightsPage.table.cellVersus", { ...params, value: share, versus })
        : t("insightsPage.table.cell", { ...params, value: share });
    }
    // The amount goes into a sentence (a title and an aria-label), where columns do not exist.
    return versus
      ? t("insightsPage.table.cellVersus", { ...params, value: formatEur(value, "sum"), versus })
      : t("insightsPage.table.cell", { ...params, value: formatEur(value, "sum") });
  };

  const legend = !data.colour
    ? t("insightsPage.table.legendFew")
    : isMonth
      ? t("insightsPage.table.legendMonth")
      : t("insightsPage.table.legendYear");
  const range = isMonth
    ? String(data.shown_year)
    : `${data.window[0]}–${data.window[data.window.length - 1]}`;
  const step = (to: number | null) => {
    if (to !== null) onStep?.(to);
  };

  const footRows: { key: "spent" | "income" | "over" | "savings_rate"; strong: boolean }[] = isShare
    ? [
        { key: "spent", strong: true },
        { key: "over", strong: true },
      ]
    : [
        { key: "spent", strong: true },
        { key: "income", strong: false },
        { key: "over", strong: true },
        { key: "savings_rate", strong: false },
      ];
  const footLabel = {
    spent: t("insightsPage.table.spent"),
    income: t("insightsPage.table.income"),
    over: t("insightsPage.table.kept"),
    savings_rate: t("insightsPage.table.savingsRate"),
  };

  return (
    <div
      className={cn(
        "flex flex-col gap-[3px] overflow-x-auto",
        !bare && "rounded-[22px] border border-border bg-bg-surface px-[28px] pb-[22px] pt-[24px]",
      )}
    >
      {/* A table to a screen reader, so a cell's label is read with its row and column (§4.7);
          the legend is outside it. */}
      <div role="table" aria-label={yearsSentence(data, t)} className="flex flex-col gap-[3px]">
        <div
          role="row"
          className="grid items-end gap-[3px] pb-[6px]"
          style={{ gridTemplateColumns: cols, minWidth }}
        >
          <div role="columnheader" className="flex items-center gap-1.5 pb-[2px]">
            {onStep ? (
              <button
                type="button"
                onClick={() => step(data.nav.prev)}
                disabled={data.nav.prev === null}
                aria-label={
                  isMonth ? t("insightsPage.table.prevYear") : t("insightsPage.table.earlier")
                }
                className="grid h-7 w-7 place-items-center rounded-full border border-border disabled:opacity-30"
              >
                <span aria-hidden className="text-[15px] leading-none">
                  ‹
                </span>
              </button>
            ) : null}
            <span
              className={cn(
                "text-center tabular-nums",
                isMonth
                  ? "min-w-[44px] text-[13px] font-semibold leading-[normal] text-text-primary"
                  : "min-w-[76px] text-[11.5px] leading-[normal] text-text-muted",
              )}
            >
              {range}
            </span>
            {onStep ? (
              <button
                type="button"
                onClick={() => step(data.nav.next)}
                disabled={data.nav.next === null}
                aria-label={
                  isMonth ? t("insightsPage.table.nextYear") : t("insightsPage.table.later")
                }
                className="grid h-7 w-7 place-items-center rounded-full border border-border disabled:opacity-30"
              >
                <span aria-hidden className="text-[15px] leading-none">
                  ›
                </span>
              </button>
            ) : null}
          </div>
          {data.columns.map((column) => {
            const note = (
              <span className="min-h-[12px] text-[10.5px] font-normal leading-[normal] text-text-muted">
                {isMonth
                  ? ""
                  : column === data.running_year
                    ? t("insightsPage.table.upTo", { month: monthLabel(data.through_month) })
                    : column === data.partial_year && data.partial_from !== null
                      ? t("insightsPage.table.fromMonth", { month: monthLabel(data.partial_from) })
                      : ""}
              </span>
            );
            if (isMonth || !onPickYear) {
              return (
                <span
                  key={column}
                  role="columnheader"
                  className="flex flex-col items-end gap-[2px] pb-[2px] pr-2 text-[11.5px] leading-[normal] text-text-muted"
                >
                  <span className="tabular-nums">{isMonth ? monthLabel(column) : column}</span>
                  {note}
                </span>
              );
            }
            // Her §4.7 and §5: a year head sends that year to How it shifts; its two years dotted.
            const on = ends !== null && ends.includes(column);
            return (
              <span key={column} role="columnheader" className="flex flex-col items-end">
                <button
                  type="button"
                  onClick={() => onPickYear(column)}
                  aria-pressed={on}
                  title={
                    on ? t("insightsPage.table.yearInSlope") : t("insightsPage.table.yearToSlope")
                  }
                  className={cn(
                    "flex flex-col items-end gap-[2px] pb-[2px] pr-2 text-[11.5px] leading-[normal]",
                    on ? "font-semibold text-text-primary" : "text-text-muted",
                  )}
                >
                  <span className="flex items-center gap-[5px] tabular-nums">
                    <i
                      aria-hidden
                      className={cn(
                        "h-[5px] w-[5px] rounded-full bg-insight-mark-soft",
                        !on && "opacity-0",
                      )}
                    />
                    {column}
                  </span>
                  {note}
                </button>
              </span>
            );
          })}
          <span
            role="columnheader"
            className="min-h-[12px] pb-[2px] text-right text-[10.5px] leading-[normal] tabular-nums text-text-muted"
          >
            {data.full_years.length > 0 ? `${data.full_years[0]}–${lastFull}` : ""}
          </span>
        </div>

        {rows.map((row) => (
          <div
            key={row.id}
            role="row"
            onMouseEnter={onPoint ? () => onPoint(row.id) : undefined}
            onMouseLeave={onPoint ? () => onPoint(null) : undefined}
            className={cn(
              "grid items-center gap-[3px] rounded-[6px]",
              onPoint && row.id === lit && "bg-bg-elevated",
            )}
            style={{ gridTemplateColumns: cols, minWidth }}
          >
            {(row.id === REST_ID ? onMore : onOpen) ? (
              <span role="rowheader" className="flex min-w-0 overflow-hidden">
                <button
                  type="button"
                  onClick={() => (row.id === REST_ID ? onMore?.(true) : onOpen?.(row.id))}
                  title={
                    row.id === REST_ID
                      ? t("insightsPage.table.restTitle")
                      : t("insightsPage.table.openTitle")
                  }
                  className={cn(
                    "flex h-[30px] min-w-0 items-center overflow-hidden text-ellipsis whitespace-nowrap text-left font-serif text-[17px]",
                    row.id === selected && "font-semibold",
                  )}
                >
                  {rowName(row)}
                </button>
              </span>
            ) : (
              <span
                role="rowheader"
                className="flex h-[30px] items-center overflow-hidden text-ellipsis whitespace-nowrap font-serif text-[17px]"
              >
                {rowName(row)}
              </span>
            )}
            {row.cells.map((cell, i) => {
              const column = data.columns[i]!;
              if (!cell.exists) return <span key={column} role="cell" className="h-[30px]" />;
              const label = labelOf(row, cell, column);
              return (
                <span
                  key={column}
                  role="cell"
                  tabIndex={0}
                  title={label}
                  aria-label={label}
                  className={cn(
                    "flex h-[30px] items-center justify-end rounded-[5px] pr-2 text-[13px] tabular-nums focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-text-primary",
                    cell.empty || cell.running || cell.partial
                      ? "text-text-muted"
                      : "text-text-primary",
                    cell.step !== null && GROUND[cell.step],
                  )}
                >
                  {cell.empty ? "–" : figure(shownOf(cell))}
                </span>
              );
            })}
            <span role="cell" className="flex justify-end">
              <Spark row={row} data={data} />
            </span>
          </div>
        ))}

        {onMore && (hasRest || more) ? (
          <div role="row" className="pb-[10px] pt-[6px]" style={{ minWidth }}>
            <span role="cell">
              <button
                type="button"
                onClick={() => onMore(!more)}
                className="border-b border-border-strong text-[13px] leading-[normal] text-text-secondary"
              >
                {more
                  ? t("insightsPage.table.less")
                  : t("insightsPage.table.more", { count: data.all_rows.length })}
              </button>
            </span>
          </div>
        ) : null}

        {footRows.map(({ key, strong }, index) => {
          const cells = data.foot[key] ?? [];
          return (
            <div
              key={key}
              role="row"
              className={cn(
                "grid items-center gap-[3px]",
                index === 0 && "border-t border-border-strong",
              )}
              style={{ gridTemplateColumns: cols, minWidth }}
            >
              <span
                role="rowheader"
                className="flex h-[30px] items-center text-[13px] font-semibold"
              >
                {footLabel[key]}
              </span>
              {cells.map((cell, i) => {
                const column = data.columns[i]!;
                const value = key === "savings_rate" ? cell.shown : shownOf(cell);
                return (
                  <span
                    key={column}
                    role="cell"
                    className={cn(
                      "flex h-[30px] items-center justify-end pr-2 text-[13px] tabular-nums",
                      strong ? "font-semibold" : "font-normal",
                      mutedFoot(column) ? "text-text-muted" : "text-text-primary",
                    )}
                  >
                    {value === null
                      ? isMonth
                        ? ""
                        : NOT_MEASURED
                      : key === "savings_rate"
                        ? `${formatDecimal(value, 1)}%`
                        : figure(value)}
                  </span>
                );
              })}
              <span role="cell" />
            </div>
          );
        })}
      </div>

      <div
        className="flex flex-wrap justify-between gap-4 pt-4 text-[11.5px] leading-[normal] text-text-muted"
        style={{ minWidth }}
      >
        <span>{legend}</span>
        <span className="flex items-center gap-1.5">
          {t("insightsPage.table.lower")}
          {LEGEND.map((ground) => (
            <i key={ground} aria-hidden className={cn("h-[10px] w-4 rounded-[3px]", ground)} />
          ))}
          {t("insightsPage.table.higher")}
        </span>
      </div>
    </div>
  );
}
