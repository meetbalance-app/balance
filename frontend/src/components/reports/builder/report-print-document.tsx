"use client";

import { memo } from "react";
import type { ReactNode } from "react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  Cell,
  LabelList,
  Line,
  LineChart,
  Pie,
  PieChart,
  PolarAngleAxis,
  PolarGrid,
  Radar,
  RadarChart,
  ResponsiveContainer,
  Sankey,
  Scatter,
  ScatterChart,
  XAxis,
  YAxis,
} from "recharts";
import { useT } from "@/lib/i18n/context";
import { byAmountThenId } from "@/lib/rank";
import { widgetAnswerState, type ResolvedPeriod } from "./resolution-scope";
import { appendixPopulation } from "./report-appendix";
import { ScopeChip } from "./scope-chip";
import {
  NOT_MEASURED,
  comparisonOf,
  currencyAffix,
  formatAxisLabel,
  formatCount,
  formatDecimal,
  formatEur,
  formatPercent,
  parseIsoDate,
  toIsoDate,
  withMeasuredGaps,
} from "@/lib/utils";
import {
  columnKind,
  isSignedColumn,
  isSubtotalRow,
  polarityInk,
  STOCK_METRIC_KEYS,
} from "./report-column-kinds";
import { foldPieSlices, measuredSlices } from "./pie-slices";
import { getActiveBcp47 } from "@/lib/i18n/runtime";
import { getBaseCurrency } from "@/lib/installation-region";
import { amountOf, minorOf, sumAmounts } from "@/lib/money";
import type { ReportResolvedWidget, ReportTemplateConfig, ReportTemplateWidget } from "@/lib/types";
import {
  AXIS_TICK,
  C,
  CATEGORY_MUTED_PALETTE,
  withAlpha,
  type CategoryTexture,
} from "@/lib/colors";
import { cn } from "@/lib/utils";
import { CATEGORY_MARK_HAIRLINE } from "@/components/ui/category-mark";
import {
  CategorySwatch,
  CategoryTextureDefs,
  categoryFill,
} from "@/components/charts/category-texture";
import { YearsTable, yearsSentence } from "@/components/insights/where-money-goes";
import { datasourceLabel, labelFor } from "./widget-labels";
import { BlockNotice, blockEmptySentence, type BlockEmptyReason } from "./report-block-notice";
import { dataFromSentence, datasetSpan, ownWindowOf, spanDeviates, spanLabel } from "./block-span";
import { blockCaveats } from "./block-caveats";
import { SparklineBlock } from "./sparkline-block";
import { EmptyTableHead } from "./empty-table-head";
import {
  appendixPrintsNotMeasured,
  blockPrintsNotMeasured,
  flowCut,
  type FlowCut,
  owesTransferFootnote,
  roundingGap,
} from "./block-footnotes";
import { legendSeries } from "./series-legend";
import { ChartFigure } from "./chart-figure";
import { axisTickLabel } from "./axis-tick-label";
import { AxisAmountTick } from "./axis-amount-tick";
import { drawnForm, isLooseDateAxis } from "./loose-date-axis";
import { PaperLedger, type LedgerRow } from "./paper-ledger";
import { paperFlowFill } from "./paper-flow-fill";
import { figureFace } from "./figure-face";
import {
  assignSeriesColors,
  assignSeriesIdentities,
  metricColor,
  metricTexture,
  OTHER_IDENTITY,
  type SeriesIdentity,
} from "./series-identity";
import { localizePresetText, presetTextKey } from "./template-presets";
import { cellKey, dimensionCellLabel, namedCells } from "./dimension-cell-label";
import { coverageOfLargest } from "./kpi-coverage";

const DISPLAY_LABELS: Record<string, string> = {
  utilization_pct: "Utilization",
  net_worth: "Net worth",
  assets: "Assets",
  liabilities: "Liabilities",
  transaction_count: "Transactions",
  snapshot_count: "Snapshots",
  amount: "Amount",
  volume: "Volume",
  income: "Income",
  expense: "Expenses",
  net: "Net",
  budget: "Budget",
  actual: "Actual",
  variance: "Variance",
  merchant: "Merchant",
  category: "Category",
  investment_kind: "Investment type",
  position_count: "Positions",
};

const GRID_STROKE = withAlpha(C.borderStrong, 0.6);

const REPORT_DOMAIN = "meetbalance.app";

// The report is rendered at this fixed pixel width on the client, which equals the
// A4 content area (210mm − 2×14mm margins ≈ 688px @96dpi) so charts fit at scale 1.
const RENDER_WIDTH = 688;

export function tr(
  t: (key: string, vars?: Record<string, string | number>) => string,
  key: string,
  fallback: string,
  vars?: Record<string, string | number>,
): string {
  const value = t(key, vars);
  if (value !== key) return value;
  // Missing key: render the English fallback (with any {vars} interpolated) rather
  // than the raw key — so untranslated builder strings degrade gracefully.
  return fallback.replace(/\{(\w+)\}/g, (_match, name) =>
    vars && name in vars ? String(vars[name]) : `{${name}}`,
  );
}

/* EXPORTED so the Excel workbook can print the heading the PAPER prints. The server humanised the
   raw key on its own (`Monthly Equivalent`) while this side had the reader's word (`Maandbedrag`),
   which is two spellings of one column on one report. The export now sends this function's answer
   with the request; see the `labels` field on ReportXlsxExportRequest. */
export function formatDisplayLabel(
  value: string | undefined,
  t?: (key: string, vars?: Record<string, string | number>) => string,
): string {
  const raw = String(value ?? "").trim();
  if (!raw) return "-";
  if (t) {
    const key = `reports.builderUi.fieldLabel.${raw}`;
    const translated = t(key);
    if (translated !== key) return translated;
  }
  const mapped = DISPLAY_LABELS[raw];
  if (mapped) return mapped;
  return raw
    .replace(/_/g, " ")
    .replace(/\s+/g, " ")
    .replace(/\b\w/g, (char) => char.toUpperCase());
}

type TFn = (key: string, vars?: Record<string, string | number>) => string;

/** Localise a backend-emitted statement/sankey label (Net result, Net cash flow,
 *  Income, Savings, Cash & bank, Uncategorized, …). The set is finite and known;
 *  the user's own category/account names have no key and pass through unchanged. */
function localizeServerLabel(t: TFn, label: string): string {
  const raw = String(label ?? "").trim();
  if (!raw) return raw;
  const slug = raw
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "");
  const key = `reports.builderUi.serverLabel.${slug}`;
  const v = t(key);
  return v === key ? raw : v;
}

function formatWidgetTitle(value: string | undefined, t?: TFn): string {
  const raw = String(value ?? "").trim();
  if (!raw) return t ? t("reports.builderUi.untitledWidget") : "Untitled";
  if (t) {
    const key = presetTextKey(raw);
    const v = t(key);
    if (v !== key) return v;
  }
  const hasAlpha = /[A-Za-z]/.test(raw);
  const letters = (raw.match(/[A-Za-z]/g) ?? []).length;
  const uppercaseLetters = (raw.match(/[A-Z]/g) ?? []).length;
  const mostlyUppercase = hasAlpha && letters > 0 && uppercaseLetters / letters > 0.7;
  const normalized = raw.replace(/[-_]+/g, " ").replace(/\s+/g, " ").trim();
  if (!mostlyUppercase) return normalized;
  return normalized.toLowerCase().replace(/\b\w/g, (char) => char.toUpperCase());
}

/**
 * HER §20 ON PAPER: a block with no title of its own carries the default name of its type — the
 * word the canvas and the inspector already show for it — never its id and never "Untitled".
 * #1135 did this for the REPORT's name; the block's still fell through to `widget.id` (an absent
 * title printed "w1" on the mailed sheet) or to the untitled word (an empty one).
 */
function paperWidgetTitle(widget: ReportTemplateWidget, t: TFn): string {
  const own = String(widget.style?.title ?? "").trim();
  return own
    ? formatWidgetTitle(own, t)
    : tr(t, `reports.builderUi.widgetType.${widget.type}.label`, formatWidgetTitle(widget.type));
}

/**
 * A SHARE IN A COLUMN OF SHARES, ALWAYS TO ONE DECIMAL.
 *
 * `formatPercent` drops the decimal above ten, which is right for a figure standing on its own —
 * it is the app-wide rule and it stays. Down a legend it is wrong for a reason that only shows up
 * as an image: the column printed `41%`, `11%`, `7,9%`, `7,6%`, `19%`, so the digits sat at two
 * different widths and the one column on the sheet whose whole job is to be scanned had a ragged
 * right edge. Her own donut lists five shares and every one of them carries its decimal.
 */
function legendPercent(value: number): string {
  if (!Number.isFinite(value)) return NOT_MEASURED;
  return `${formatDecimal(value, 1)}%`;
}

/** One row of a resolved dataset. EXPORTED because three files needed the same shape and two
 *  of them had written it out again — the canvas now takes a drilldown row too (#694). */
export type DatasetRow = Record<string, unknown>;

function asRecord(value: unknown): DatasetRow | null {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return null;
  return value as DatasetRow;
}

/** The row a chart click landed on, or null.
 *
 *  RECHARTS 3 HANDS A CHART HANDLER SIX FIELDS AND `activePayload` IS NOT ONE OF THEM. Read
 *  `state/externalEventsMiddleware.js`: every external handler is invoked with one object carrying
 *  `activeCoordinate`, `activeDataKey`, `activeIndex`, `activeLabel`, `activeTooltipIndex` and
 *  `isTooltipActive`. `activePayload` was a recharts 2 field; it is gone from the runtime and from
 *  the types. The previous version of this function read that field and nothing else, so it
 *  returned null on every click and the drilldown was dead on all five cartesian charts from the
 *  moment the bump landed — silently, because nothing tests the chart-click path.
 *
 *  So the index is the way in, and it arrives as a STRING: the combiner behind it returns
 *  `String(clampedIndex)`. `Number("")` and `Number(null)` are both 0, which would drill into the
 *  first row of the table on a stray event, so an empty value is refused before the conversion.
 *  The bounds are the caller's own array, not the chart's idea of one. */
export function extractChartPayload(event: unknown, rows: readonly unknown[]): DatasetRow | null {
  const record = asRecord(event);
  const raw = record?.activeIndex ?? record?.activeTooltipIndex;
  const idx = typeof raw === "string" ? (raw.trim() === "" ? NaN : Number(raw)) : raw;
  if (typeof idx !== "number" || !Number.isInteger(idx) || idx < 0 || idx >= rows.length) {
    return null;
  }
  return extractPayloadObject(rows[idx]);
}

function extractPayloadObject(value: unknown): DatasetRow | null {
  const record = asRecord(value);
  if (!record) return null;
  const source = asRecord(record.__source);
  if (source) return source;
  const nested = asRecord(record.payload);
  if (nested) {
    const nestedSource = asRecord(nested.__source);
    return nestedSource ?? nested;
  }
  return record;
}

function toNumber(value: unknown): number | null {
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string") {
    const parsed = Number(value);
    if (Number.isFinite(parsed)) return parsed;
  }
  return null;
}

/**
 * A date on the cover of a printed report.
 *
 * NOT `formatDate`: that one drops the year inside the current year, which is right in a row on
 * screen and wrong on paper — a document that leaves the house has to say which year it covers,
 * this year most of all. Day, month in full, year, in the reader's locale (#648).
 */
function coverDate(iso: string): string {
  if (!iso) return iso;
  const d = parseIsoDate(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return d.toLocaleDateString(getActiveBcp47(), {
    day: "numeric",
    month: "long",
    year: "numeric",
  });
}

/**
 * The document's rows, in the order the reader arranged them.
 *
 * `config.layout` carries `x` and `y` for every block and the builder rewrites both on every
 * mutation, packing left to right and wrapping at twelve columns. Grouping on `y` therefore
 * reproduces exactly the rows that are on the canvas, without deriving them a second time from the
 * widths — two packers would agree until the day they did not.
 *
 * A slot whose widget is gone is dropped, and a row left empty by that is dropped with it: an empty
 * flex row prints as a gap the reader cannot account for.
 */
function printRows(config: ReportTemplateConfig): Array<{
  y: number;
  items: Array<{ widget: ReportTemplateWidget; w: number }>;
}> {
  const byRow = new Map<number, Array<{ widget: ReportTemplateWidget; w: number; x: number }>>();
  for (const slot of config.layout) {
    const widget = config.widgets.find((item) => item.id === slot.widgetId);
    if (!widget) continue;
    const row = byRow.get(slot.y) ?? [];
    row.push({ widget, w: slot.w, x: slot.x });
    byRow.set(slot.y, row);
  }
  return [...byRow.entries()]
    .sort(([a], [b]) => a - b)
    .map(([y, items]) => ({
      y,
      items: items.sort((a, b) => a.x - b.x).map(({ widget, w }) => ({ widget, w })),
    }));
}

/**
 * A number that is not money: a count in full, anything else to two decimals.
 *
 * Both halves are the shared formatters; this only chooses between them. `formatCount` never
 * abbreviates and never carries a decimal, which is what "how many" wants, and a formula variable
 * that is not integral is a ratio the reader compares — so it keeps its two places.
 */
function formatPlainNumber(value: number): string {
  return Number.isInteger(value) ? formatCount(value) : formatDecimal(value, 2);
}

/**
 * ONE FORMATTER PER KIND, AND THE COLUMN SAYS WHICH KIND.
 *
 * What stood here was a second money formatter — a bare `Intl.NumberFormat` with
 * `maximumFractionDigits: 2`, no currency and no minimum — and every numeric cell in the document
 * went through it. Measured on a real eight-page export: the euro sign on seven amounts and on none
 * of the other two hundred, nine amounts with a single decimal in a money column, and transaction
 * counts in the same notation as sums of money.
 *
 * `formatEur` is the app's money, including the U+2212 sign, the symbol's per-locale side and the
 * em-dash for a figure that could not be measured. Nothing here formats; it dispatches.
 */
function formatCell(column: string, value: number, showPlus = false): string {
  switch (columnKind(column)) {
    case "count":
      return formatPlainNumber(value);
    case "ratio":
      return formatPercent(value);
    default:
      /* `showPlus` is the caller's, because only the caller knows whether the figure is a two-way
         one under directional ink (her papier-teken §1: "draagt op papier zijn teken als tekst —
         altijd") or a magnitude, like a donut's share of a signed column, which takes no sign.
         NO CURRENCY NAMED (#1906, #1851): the report's figures are the planner's, in the
         installation's base, so a cell prints the base on its grid — the dinar to the fil, the
         yen whole — as the rounding line under it adds them. The euro named here printed €333.33
         three times on a dinar report. */
      return formatEur(value, "exact", undefined, showPlus);
  }
}

/**
 * A KPI's headline figure — money, so it goes where every other amount in the app goes.
 *
 * This was `Intl` with `notation: "compact"`, and `lib/utils.ts` had already written down why
 * that is wrong: compact has no floor and a per-locale vocabulary. Measured on this box, the
 * SAME tile rendered € 5.523 as "5,5K" for a Dutch reader and "5523" for a German one, because
 * CLDR abbreviates from a thousand in nl and not until a million in de. R12 is blunter still —
 * "een antwoord kort je nooit af. Begrotingen is € 5.523, niet € 5,5K" — and a KPI tile is the
 * answer position of a report a customer receives.
 *
 * `formatEur(v, "sum")` is that rule already implemented: whole euros, no cents on a rollup, no
 * abbreviation, one floor in all twenty-two languages, and the U+2212 sign. The builder was the
 * one caller in the frontend that never adopted the shared formatter.
 */
function formatKpiAmount(
  value: number | null,
  surface: "screen" | "paper" = "screen",
  showPlus = false,
): string {
  /* ON PAPER, BOTH DECIMALS (her paper answer: "altijd €, altijd twee decimalen"; since #1906 the
     base's own symbol and decimals, which for the euro is exactly that). A tile is
     glanced at and rounds; a printed report is read beside a bank statement, and a headline in
     whole euros above a table in cents is one document disagreeing with itself.

     ONE RETURN, because `check-amount-tabular.mjs` reads renders line by line and a second
     `formatEur` in a branch reads as an unprotected amount. The kind moves inline instead. */
  // `formatEur` already returns the em-dash for a null, which is the whole point of
  // routing the builder through the shared formatter rather than its own. In the base, as a cell.
  return formatEur(value, surface === "paper" ? "exact" : "sum", undefined, showPlus);
}

/** @internal Test seam (#1906): the test reads the flow's figures without drawing it. */
export function buildSankeyData(
  rows: DatasetRow[],
  sourceKey: string,
  targetKey: string,
  metricKey: string,
): {
  nodes: Array<{ name: string }>;
  links: Array<{ source: number; target: number; value: number }>;
  sourceLegend: Array<{ label: string; value: number; color: string }>;
  targetLegend: Array<{ label: string; value: number; color: string }>;
  /* EVERY endpoint, with its money, over the whole dataset — the legends above are the DRAWN
     picture's, cut to the top-24 flows and then to 8 names, and the screen says so beneath them.
     Paper draws no ribbons, so it has nothing to be consistent with but the truth, and it takes
     its columns from here. */
  sourceWhole: Array<{ label: string; value: number }>;
  targetWhole: Array<{ label: string; value: number }>;
  /* The three totals the picture is a subset of. They exist inside this function and used to be
     thrown away on return, which is why the legend's "+N more" was counted against a list that
     had ALREADY been cut twice — it could never exceed +3, whatever the data held. */
  flowsTotal: number;
  sourceTotal: number;
  targetTotal: number;
} {
  /* EVERY FIGURE ON THE GRID OF THE REPORT'S CURRENCY (#1906), the installation's base the planner
     computes in, and added there in minor units (#1850): `toFixed(2)` left a yen flow a fraction
     no yen page prints and cut a dinar flow's last fil. */
  const base = getBaseCurrency();
  const add = (a: number, b: number) => sumAmounts([a, b], base) ?? Number.NaN;
  const onGrid = (value: number) => {
    const minor = minorOf(value, base);
    return minor === null ? value : amountOf(minor);
  };
  const grouped = new Map<string, { source: string; target: string; value: number }>();
  for (const row of rows) {
    /* A NODE IS WHAT ITS CELL IS (#1782): a category by its id, the planner's node by its name —
       so the reader's own category called "Income" is not the hub, and its flow is no loop. The
       caller names each node from the same key. */
    const source = cellKey(row, sourceKey) || "Unknown";
    const target = cellKey(row, targetKey) || "Unknown";
    const value = Math.abs(toNumber(row[metricKey]) ?? 0);
    if (value <= 0) continue;

    const key = `${source}::${target}`;
    const current = grouped.get(key);
    if (current) {
      current.value = add(current.value, value);
    } else {
      grouped.set(key, { source, target, value });
    }
  }

  /* THE WHOLE PICTURE, before any cut. A pivot is a pivot in the DATA, not in the top-24 slice:
     deciding it from the slice gave two definitions of the same word in one function, and it is
     the slice that changes when the period does.

     ONE POPULATION, COUNTED AND SUMMED IN THE SAME PASS (#726 review, findings A/C/F). The counts
     used to be measured here and the amounts somewhere else — over a list this function had
     already cut twice — so a printed column could say "38 others" above the money of two of them.
     A count and an amount that describe different sets is the shape all three findings share, and
     the repair is not three repairs: it is deriving both from `whole`, which is why they are
     returned as ARRAYS rather than as numbers. `sourceTotal` is `sourceWhole.length` by
     construction; there is no second definition left to drift. */
  const allSources = new Set<string>();
  const allTargets = new Set<string>();
  const wholeSourceTotals = new Map<string, number>();
  const wholeTargetTotals = new Map<string, number>();
  for (const flow of grouped.values()) {
    if (flow.source === flow.target) continue;
    allSources.add(flow.source);
    allTargets.add(flow.target);
    wholeSourceTotals.set(flow.source, add(wholeSourceTotals.get(flow.source) ?? 0, flow.value));
    wholeTargetTotals.set(flow.target, add(wholeTargetTotals.get(flow.target) ?? 0, flow.value));
  }
  const pivots = new Set([...allSources].filter((name) => allTargets.has(name)));
  const rankWhole = (totals: Map<string, number>) =>
    Array.from(totals.entries())
      .filter(([label]) => !pivots.has(label))
      // The label IS the identity here, so it is what a tie falls to (#514).
      .sort(
        byAmountThenId(
          (entry) => entry[1],
          (entry) => entry[0],
        ),
      )
      .map(([label, value]) => ({ label, value: onGrid(value) }));
  const sourceWhole = rankWhole(wholeSourceTotals);
  const targetWhole = rankWhole(wholeTargetTotals);
  const sourceTotal = sourceWhole.length;
  const targetTotal = targetWhole.length;

  const sortedFlows = Array.from(grouped.values())
    // TWENTY-FOUR ARE DRAWN, so a tie at the cap decides what the picture shows
    // (#514). A flow's identity is its two ends — the key `grouped` is built on.
    .sort(
      byAmountThenId(
        (flow) => flow.value,
        (flow) => `${flow.source}::${flow.target}`,
      ),
    )
    .slice(0, 24);

  const nodeIndex = new Map<string, number>();
  const nodes: Array<{ name: string }> = [];
  const links: Array<{ source: number; target: number; value: number }> = [];
  const sourceTotals = new Map<string, number>();
  const targetTotals = new Map<string, number>();

  for (const flow of sortedFlows) {
    // A self-loop (source === target) makes recharts' Sankey recurse without
    // bound and crash the render; drop it defensively even if a datasource emits one.
    if (flow.source === flow.target) continue;
    if (!nodeIndex.has(flow.source)) {
      nodeIndex.set(flow.source, nodes.length);
      nodes.push({ name: flow.source });
    }
    if (!nodeIndex.has(flow.target)) {
      nodeIndex.set(flow.target, nodes.length);
      nodes.push({ name: flow.target });
    }

    links.push({
      source: nodeIndex.get(flow.source) ?? 0,
      target: nodeIndex.get(flow.target) ?? 0,
      value: onGrid(flow.value),
    });

    sourceTotals.set(flow.source, add(sourceTotals.get(flow.source) ?? 0, flow.value));
    targetTotals.set(flow.target, add(targetTotals.get(flow.target) ?? 0, flow.value));
  }

  // A node that is both a source and a target is a pivot/hub (the centre of a
  // money-flow sankey). It belongs in the middle, not in either side legend —
  // listing it on both sides reads as a duplicate and buries the real endpoints.
  // Decided above, over every flow rather than over the drawn ones.

  // Colour follows the node LABEL, so a counterparty keeps its swatch when the period
  // changes its rank. The two legends are assigned independently — a pivot is the only
  // label that could appear on both sides, and pivots are excluded above.
  //
  // Colour-only: the swatch is a CSS background on a <span>, which cannot carry a
  // pattern. Eight entries over four tones therefore repeat, which is acceptable here
  // and only here — every entry sits directly beside its own label, so the label
  // carries the identity and the dot only reinforces it.
  const rankedLegend = (totals: Map<string, number>) => {
    const entries = Array.from(totals.entries())
      .filter(([label]) => !pivots.has(label))
      // Eight are ranked and five are printed, so a tie decides a name on the
      // sheet (#514).
      .sort(
        byAmountThenId(
          (entry) => entry[1],
          (entry) => entry[0],
        ),
      )
      .slice(0, 8);
    const colors = assignSeriesColors(entries.map(([label]) => label));
    return entries.map(([label, value]) => ({
      label,
      value: onGrid(value),
      color: colors.get(label) ?? C.muted,
    }));
  };

  const sourceLegend = rankedLegend(sourceTotals);
  const targetLegend = rankedLegend(targetTotals);

  return {
    nodes,
    links,
    sourceLegend,
    targetLegend,
    sourceWhole,
    targetWhole,
    // `grouped.size` counts every folded flow; `links.length` counts the drawn ones, so the
    // difference covers the 24-cap AND the self-loops dropped above, in one number.
    flowsTotal: grouped.size,
    sourceTotal,
    targetTotal,
  };
}

/**
 * WHICH COLUMNS THIS BLOCK'S FIGURES COME FROM — and NOTHING when the answer is not in the data.
 *
 * What stood here fell back to "any numeric column row zero happens to have". That is a guess, and
 * it is the specific guess that draws one figure under another figure's heading: a widget asked for
 * `[net]` against a datasource that emits `income` and `expense` got both of those drawn beneath a
 * heading reading Net. Nothing on the page said so, and no test could see it, because the chart was
 * populated and the labels were right.
 *
 * The stale check above cannot reach that case. It compares the question the widget ASKS with the
 * question the payload says it ANSWERED, and both record the metrics as REQUESTED — the datasource
 * coerces to what it supports (`_coerce_metric_names`) after the stamp is taken. So the two agree
 * exactly while the dataset carries neither column.
 *
 * A block that declared metrics and got none of them back therefore draws nothing and says why.
 * The fallback survives for a block that declared NO metrics at all, which is not a mismatch but
 * the absence of a question — the statement widgets are that case.
 */
function detectMetricKeys(widget: ReportTemplateWidget, rows: DatasetRow[]): string[] {
  const asked = widget.datasource?.metrics ?? [];
  const present = asked.filter((key) => rows.some((row) => toNumber(row[key]) !== null));
  if (present.length > 0) return present;
  if (asked.length > 0) return [];

  const first = rows[0];
  if (!first) return [];
  return Object.keys(first).filter((key) => rows.some((row) => toNumber(row[key]) !== null));
}

/* THE DIMENSIONS THE BLOCK ASKED FOR THAT ITS ROWS CARRY (#1782). A statement asks for its `line`,
   and the planner writes a line's name as `label` — so the asked dimension was found on no row, and
   every reader below fell back to row zero's keys: the balance preset's donut drew slices called
   `asset` and `result`, and the appendix printed a statement's drawing instructions. */
function askedDimensionKeys(widget: ReportTemplateWidget, rows: DatasetRow[]): string[] {
  return (widget.datasource?.dimensions ?? [])
    .map((key) => (key === "line" ? "label" : key))
    .filter((key) => rows.some((row) => row[key] !== undefined && row[key] !== null));
}

function detectDimensionKeys(widget: ReportTemplateWidget, rows: DatasetRow[]): string[] {
  const preferred = askedDimensionKeys(widget, rows);
  if (preferred.length > 0) return preferred;

  const first = rows[0];
  if (!first) return [];
  const metricKeys = new Set(detectMetricKeys(widget, rows));
  return Object.keys(first).filter((key) => !metricKeys.has(key));
}

/**
 * `null` WHEN THE FIGURE COULD NOT BE MEASURED, and this is the one surface where that matters
 * most: a PDF leaves the house. A dashboard card can be re-opened and questioned; a document
 * sent to an accountant cannot, and nobody will ever be able to ask it what the "€ 0" meant.
 *
 * `?? 0` was doing two different jobs here and only one of them was right. For a STOCK metric
 * (net worth) it substituted a reading; for a flow it silently dropped a row out of a sum while
 * the row still counted in the divisor of any average built on top. Both now refuse.
 */
/**
 * The figure over the WHOLE dataset, not over the rows this page was handed.
 *
 * `_apply_row_limit` cuts a widget's dataset server-side, so `rows` is a drawing. The server
 * measures the whole before it cuts and stamps it on the question — `total_rows` and
 * `question.totals` — precisely so a page can print a figure it cannot add up itself.
 *
 * Falls back to the drawn rows when the payload carries no total: an archived run predates the
 * field, and on those the honest answer is the one the page can actually measure. `total_rows`
 * gets the same treatment, so an old payload keeps behaving exactly as it did.
 */
function wholeDatasetValue(
  resolved: ReportResolvedWidget | undefined,
  rows: DatasetRow[],
  metricKey: string,
): number | null {
  const whole = resolved?.question?.totals?.[metricKey];
  if (typeof whole === "number") return whole;
  /* THE PLANNER REFUSED, AND SAID SO. `totals` leaves a metric out when a row of the whole
     dataset is a hole, and this fell through to the drawn rows — which, after the row limit,
     may hold no hole at all, so the page printed the sum of a slice under a stamp that means
     the whole (the second readers of 14 September). `unsummed` is the planner's count of what
     it refused; a count above zero is the hole, and the mark with its reason is the answer. */
  const refused = resolved?.question?.unsummed?.[metricKey];
  if (typeof refused === "number" && refused > 0) return null;
  return buildKpiValue(rows, metricKey);
}

/** How many rows the datasource held, which is the divisor an average over the whole needs. */
function wholeDatasetRows(resolved: ReportResolvedWidget | undefined, rows: DatasetRow[]): number {
  const total = resolved?.total_rows;
  return typeof total === "number" && total > rows.length ? total : rows.length;
}

function buildKpiValue(rows: DatasetRow[], metricKey: string): number | null {
  if (rows.length === 0) return null;
  if (STOCK_METRIC_KEYS.has(metricKey)) {
    // rows.length === 0 returned above, so the final row is always present here.
    const latest = rows[rows.length - 1]!;
    return toNumber(latest[metricKey]);
  }
  let sum = 0;
  for (const row of rows) {
    // A statement counts its own totals as rows, so a sum over every row counts the same money
    // twice. The server's `_metric_totals` skips them; a fallback it did not stamp has to skip the
    // same rows or disagree with it by exactly the totals (#788, rule 41).
    if (isSubtotalRow(row)) continue;
    const value = toNumber(row[metricKey]);
    // A sum with a hole is a hole — not a sum over the rows that happened to convert.
    if (value === null) return null;
    sum += value;
  }
  return sum;
}

function summarizeColumns(widget: ReportTemplateWidget, rows: DatasetRow[]): string[] {
  /* THE COLUMNS THAT WERE ASKED FOR (#1782): the block's dimensions, then the metrics it got back.
     The appendix of a profit and loss printed `Group · Kind · Label · Delta · Signed` — the rows'
     drawing instructions, `income · line · … · false` — and the asked `previous` and `delta_pct`
     fell off at six. Only a block none of whose dimensions its rows carry still reads its columns
     off row zero. */
  const askedDimensions = askedDimensionKeys(widget, rows);
  const preferredDimensions =
    askedDimensions.length > 0 ? askedDimensions : detectDimensionKeys(widget, rows);
  const preferredMetrics = detectMetricKeys(widget, rows);
  const firstRow = rows[0] ?? {};
  const ordered = [
    ...preferredDimensions,
    ...preferredMetrics,
    ...(askedDimensions.length > 0 ? [] : Object.keys(firstRow)),
  ];
  const unique: string[] = [];
  for (const key of ordered) {
    if (!key || key === "__source") continue;
    /* THE CATEGORY'S ID RIDES BESIDE ITS NAME on every category row since 14 September
       (`_with_category_id`), and beside a flow's category end as `<end>_category_id` (#1782), so
       the sheet can name a curated category in the reader's language; the appendix reads its
       columns off the row keys and would print the id as a column. */
    const named = key === "category_id" ? "category" : key.replace(/_category_id$/, "");
    if (named !== key && named in firstRow) continue;
    if (unique.includes(key)) continue;
    unique.push(key);
  }
  return unique.slice(0, 6);
}

function getResolvedDataset(resolved: ReportResolvedWidget | undefined): DatasetRow[] {
  if (!resolved) return [];
  return (resolved.dataset as DatasetRow[]) ?? [];
}

/**
 * A block that drew nothing — her §5, in her own frame.
 *
 * TWO THINGS CHANGED HERE, and both were measured against her `emptyBlock` state rather than
 * argued. The FRAME: this stood in a dashed, tinted, 14px-radius card on a sheet whose §5 opens
 * with "Geen kaders"; hers is the block's own two axis lines with one 11,5px sentence in the muted
 * ink, centred. The SENTENCE: it named the `datasource` key — `No data found for this period
 * (top_merchants_by_volume)` — which is a developer's word on a page a reader files.
 *
 * AND WHICH sentence is no longer a guess. `empty_reason` comes off the resolved payload, so the
 * three cases her §5 and §23 separate stay separated all the way to the page: an empty period is
 * an ANSWER, an unreachable source and an exclusion by the filter are REFUSALS. Telling a reader
 * whose accounts are not connected that the period was empty sends them to change the window.
 *
 * `no_rows` is the fallback rather than the default: an archived payload predating the field says
 * nothing about why, and the emptiest true thing to say about it is that nothing was found.
 */
function EmptyDatasetState({ reason }: { reason?: BlockEmptyReason | null }) {
  const t = useT();

  return (
    <BlockNotice
      reason={reason ?? "no_rows"}
      sentence={blockEmptySentence(reason ?? "no_rows", t)}
    />
  );
}

/**
 * A block that will not draw, because its settings and its data disagree.
 *
 * `data-widget-refused` is part of the DOM contract both PDF paths scrape, so a refusal survives
 * into the printed document rather than being a screen-only nicety. A report that leaves the
 * building with a figure nobody asked for is the failure this whole mechanism exists to prevent;
 * a report that leaves it with a visible gap is merely disappointing.
 */
/**
 * A block whose data does not carry the figure it asked for.
 *
 * Deliberately a different sentence from "no data found for this period": there IS data here, and
 * telling a reader the period was empty when it was not sends them to look in the wrong place.
 */
function MissingMetricState({ metrics, t }: { metrics: readonly string[]; t: TFn }) {
  /* HER FRAME, OUR SENTENCE. The frame is about the sheet — §5's "Geen kaders" holds whatever the
     reason is — and the sentence is ours because her §5 gives the vocabulary for data that is
     absent, not for settings that disagree with it. `data-widget-refused` stays: it is part of the
     DOM contract both PDF paths scrape. */
  return (
    <div data-widget-refused="metric-not-in-dataset" className="h-full">
      <BlockNotice
        reason="settings"
        sentence={tr(
          t,
          "reports.builderUi.widgetMetricMissing",
          "This block asked for {metrics}, and the data it got back does not carry that figure.",
          { metrics: metrics.map((key) => formatDisplayLabel(key, t)).join(", ") },
        )}
      />
    </div>
  );
}

function StaleAnswerState() {
  const t = useT();

  /* Same frame, same reason as `MissingMetricState`: the sheet has no cards, whatever the block is
     saying. */
  return (
    <div data-widget-refused="question-changed" className="h-full">
      <BlockNotice
        reason="settings"
        sentence={tr(
          t,
          "reports.builderUi.widgetQuestionChanged",
          "These settings have not been run yet — the figures shown would answer the previous question.",
        )}
      />
    </div>
  );
}

/* EXPORTED FOR THE CANVAS (#688). Her choice 3c says the canvas becomes the page, and the first
   thing that means is that the block a reader drags is the block that gets printed — same renderer,
   same refusal, same "+N more" when rows were dropped. Until now the canvas drew `MINI_SERIES`:
   1200, 1400, 1600, 1500, four months that reach no pixel and a pie of 42/28/18/12. */
/**
 * HER FLOW, FOR PAPER (her paper answer: the sankey replaced by the dashboard's money-flow shape).
 *
 * A sankey works on a screen because a reader can move over it; printed it is a tangle, and the
 * owner settled that weeks ago. What replaces it is measured out of her own document rather than
 * designed here: a 13px income bar split by source with its labels beneath, then one stele per
 * destination with the amount above it in the serif, the remainder as its own named column, all on
 * a dark-to-light ramp.
 *
 * THE RAMP IS HERS, BY VALUE. #6E6355 / #998C76 / #BCB09A / #D5CAB6 / #EDE7DB are the five fills in
 * her drawing, and the middle four are exactly the L* 58,8 / 72,3 / 81,7 / 91,8 she quotes as the
 * step that survives a black-and-white printer. All five are app tokens already
 * (--c-text-muted, --bud-ok, --h3, --h2, --h1), so this introduces no colour.
 *
 * The remainder column takes the lightest step whatever its size — in her drawing it is the third
 * largest bar and still the palest, because it is a different KIND of column and not a rank.
 */
/**
 * HER FOUR STEPS, CARRYING THE APP'S IDENTITY — the owner's ruling of 29 August on the one point
 * of her paper answer that collided with ADR-0017.
 *
 * What stood here was a six-slot array holding four distinct fills: `--h3` and `--h2` were each
 * written twice, so columns 3 and 4 drew identically and so did 5 and 6. Her own drawing repeats
 * fills in exactly that order — but hers repeat by RANK on a ranked picture, and this one does not
 * rank. Two identical columns side by side is precisely what her black-and-white argument rules
 * out.
 *
 * Her ramp runs on rank; ADR-0017 keys colour on the ENTITY so that two reports of the same data
 * stay comparable. The ruling keeps both: the ENTITY still picks the slot — through the same
 * `assignSeriesIdentities` every other chart in the app uses — and the slot is merely re-inked into
 * her ladder. Change the period and a category keeps its step; nothing repaints.
 *
 * THE TEXTURE STAYS, and that is measured rather than assumed — the owner asked for the gate to be
 * run without it rather than for the assumption that a lightness ramp makes it redundant.
 *
 * `check-palette.mjs` R5 measures this exact ladder and passes it: adjacent rungs of `--h` are
 * 1.317 / 1.320 / 1.541 / 1.779 in the light theme, all above the 1.28 floor, and the export is
 * always light. So the ladder itself is sound. What the gate does not measure is the number of
 * columns drawn ON it: four steps against up to eight columns makes a repeat a certainty, not a
 * risk, and a repeat with no second channel is two IDENTICAL columns side by side — which is the
 * defect this ruling is repairing, reintroduced at the far end. The gate's own note on the twelve
 * identities says why colour cannot be asked to carry it: *"texture moves lightness, which the
 * ladder already spends"*. Texture is a pattern, and a pattern is what survives a mono printer.
 *
 * So it stays, and `report-print-paper-flow.test.tsx` asserts no two drawn columns share
 * (step, texture) — the assertion the six-slot array would have failed.
 *
 * The palest step is not in the entity pool: it is reserved for the remainder column, which is a
 * different KIND of column and not a rank — her drawing gives it the palest fill too.
 */
const PAPER_FLOW_STEPS = [
  "rgb(var(--c-text-muted))",
  "rgb(var(--bud-ok))",
  "rgb(var(--h3))",
  "rgb(var(--h2))",
];
const PAPER_FLOW_REST = "rgb(var(--h1))";

/* HER J11: an axis tick is carrying text ("aslabels: dragende tekst"), on her token
   `--c-axis-tick` — #605648 on the sheet, its dark twin on the canvas — and not the 0.85-alpha
   derivative of the subtle ink that `AXIS_TICK` is for the dashboard's charts. The flow's links
   keep `AXIS_TICK`: they are connective tissue, not text. */
const PAPER_AXIS_TICK = "rgb(var(--c-axis-tick))";

/** Her hatched last column: what was left of the income, which is not an expense. */
/* THE TRANSFER TONE, not the income green (her §26.1, TOETS A7). Money moved between two of the
   household's own accounts was earned once and is being drawn a second time; painting it in the
   ink that means "this came in" is the same claim the totals are careful not to make. */
const PAPER_FLOW_SAVINGS = "rgb(var(--c-transfer))";

/* HER FIFTH CHANNEL (§12: "effen, arcering -45, stippel, arcering +45, verticale streep").
   The shared chart vocabulary carries three; the flow needs the vertical stripe for exactly one
   branch, so it widens its own ink type rather than every series identity in the app. */
type PaperFlowTexture = CategoryTexture | "vertical";
type PaperFlowInk = { fill: string; texture: PaperFlowTexture };

/**
 * The entity's ADR-0017 slot, re-inked into her ladder.
 *
 * `assignSeriesIdentities` resolves each key to one of four tones x three textures, keyed on the
 * label and deconflicted lexicographically, so the answer is a function of the SET of labels and
 * not of their order. This maps tone i to step i and keeps the texture as it came.
 */
function paperFlowInks(labels: readonly string[]): Map<string, PaperFlowInk> {
  const identities = assignSeriesIdentities(labels);
  const stepOf = new Map(
    CATEGORY_MUTED_PALETTE.map((color, index) => [
      color,
      PAPER_FLOW_STEPS[index] ?? PAPER_FLOW_REST,
    ]),
  );
  const inks = new Map<string, PaperFlowInk>();
  for (const [label, identity] of identities) {
    inks.set(label, {
      fill: stepOf.get(identity.color) ?? PAPER_FLOW_REST,
      texture: identity.texture,
    });
  }
  return inks;
}

/**
 * HER THREE GREENS FOR THE INCOME BAR, read off the drawing: #1F5540 / #3D6B54 / #6B8F76.
 *
 * All three are tokens now. The first was always `--c-income`; the other two stood here as
 * literals until she answered the two-greens question (§3 of the 12 September questions): keep
 * the values, give them a name. They are `--c-income-2` and `--c-income-3` in `globals.css`, the
 * second and third rung of the income green, and `check-token-literals.mjs` now refuses a copy
 * of either value anywhere in source — which binds this list to the palette it used to sit beside.
 */
const PAPER_FLOW_INCOME = [
  "rgb(var(--c-income))",
  "rgb(var(--c-income-2))",
  "rgb(var(--c-income-3))",
];

/** Destinations drawn as their own column, and sources drawn as their own segment. */
const PAPER_FLOW_COLUMNS = 6;
const PAPER_FLOW_SOURCES = 3;

/**
 * The tail node `money_flow` writes to balance its hub (`report_planner.py`). It is unique-ified
 * with trailing spaces so it can never equal a real category name, so trim before comparing.
 */
const PAPER_FLOW_SAVINGS_LABEL = "savings";
/**
 * The other tail, added 2 September when `Savings` became a MEASURED transfer.
 *
 * `money_flow` now emits both: `Savings` for money that actually left for one of your own savings
 * accounts, and `Retained` for whatever was still there afterwards. Both are money KEPT, so both
 * must stay out of the spending inks — that is #726 finding G, and an unrecognised label would
 * walk straight back into it.
 */
const PAPER_FLOW_RETAINED_LABEL = "retained";
const PAPER_FLOW_DRAWDOWN_LABEL = "drawdown";

/** One drawn column. `kind` is what the column IS, which is what decides its ink and its sign. */
type PaperFlowColumn = {
  label: string;
  value: number;
  ink: PaperFlowInk;
  /** `savings` is a transfer out; `retained` is what stayed. Both are kept, only one is a move. */
  kind: "destination" | "rest" | "savings" | "retained";
};

type PaperFlowSegment = { label: string; value: number; fill: string };

/**
 * EVERY FIGURE ON THE PRINTED FLOW, MEASURED OVER ONE POPULATION.
 *
 * The four blocking findings this replaces all had the same shape: a count taken over the whole
 * dataset beside an amount taken from a list that had been cut twice. There is no arithmetic here
 * that mixes the two, because there is only one list left to take both from — `sourceWhole` and
 * `targetWhole` carry every endpoint with its money, and the caps are applied HERE, once, where
 * the count and the amount are produced together.
 *
 * Three consequences worth stating, because each was a separate finding:
 *   · the remainder is `everything − what is drawn`, so the columns close on the total. It is no
 *     longer the tail of an eight-entry legend that could cover at most two of the N it named.
 *   · the income bar's shares are shares of the WHOLE income, and what it does not draw gets its
 *     own segment. It used to normalise the top three to 100%.
 *   · the steles are the true per-destination totals, not the part that reached them through one
 *     of the 24 largest flows — so the paper needs no "24 of 480" caveat, because the figures no
 *     longer stand on that cap. The screen still draws ribbons and still carries the sentence.
 */
/**
 * WHAT A SIDE OF THE FLOW DRAWS, and what it folds away.
 *
 * Two different reasons for a branch not to be drawn, and they were one line of code: a cap on how
 * many fit, and her "Kleinste takken" — a share too small to read. Folding them together here
 * keeps the rest bucket honest: it is everything not drawn, whichever of the two reasons applied,
 * and its VALUE is summed from the entries themselves rather than inferred from a total.
 */
function foldFlowSide(
  entries: Array<{ label: string; value: number }>,
  cap: number,
  mergePct: number,
): { kept: Array<{ label: string; value: number }>; hiddenCount: number; hiddenValue: number } {
  const total = entries.reduce((sum, entry) => sum + entry.value, 0);
  const floor = mergePct > 0 && total > 0 ? (total * mergePct) / 100 : 0;
  const kept: Array<{ label: string; value: number }> = [];
  const hidden: number[] = [];
  entries.forEach((entry, index) => {
    if (index < cap && entry.value >= floor) {
      kept.push(entry);
      return;
    }
    hidden.push(entry.value);
  });
  return {
    kept,
    hiddenCount: hidden.length,
    hiddenValue: sumAmounts(hidden, getBaseCurrency()) ?? Number.NaN,
  };
}

function buildPaperFlow({
  datasourceKey,
  rows,
  sankeyData,
  sourceKey,
  targetKey,
  t,
  name,
  detail,
  merge,
}: {
  datasourceKey: string;
  /** The planner's rows, which mark a leg it could not convert — `sankeyData` has dropped it. */
  rows: DatasetRow[];
  sankeyData: ReturnType<typeof buildSankeyData>;
  sourceKey: string;
  /** The other axis, so the second column can be labelled the way the screen already labels it. */
  targetKey: string;
  t: TFn;
  /** A node's printed name, from its stored one — the rows know which nodes are categories. */
  name: (label: string) => string;
  /** Her "Detail": `main` keeps the drawn caps, `all` lifts them and lets the merge floor decide. */
  detail: "main" | "all";
  /** Her "Kleinste takken", as a percentage of that side's own total. 0 shows every branch. */
  merge: number;
}): {
  heading: string | null;
  sourceHead: string;
  targetHead: string;
  sources: PaperFlowSegment[];
  incomeTotal: number | null;
  columns: PaperFlowColumn[];
} {
  /* WHETHER THE LEFT SIDE IS INCOME AT ALL. `money_flow` is the one datasource whose sources are
     earnings; four of the five shipped sankey presets are `cashflow_by_category` over
     ["month", "category"], where the left axis is a MONTH and the bar was painting months in the
     income greens with nothing on the page to say so (#726, finding B). */
  const isIncomeAxis = datasourceKey === "money_flow";
  const synthetic = (label: string) => label.trim().toLowerCase();

  const savingsEntry = isIncomeAxis
    ? sankeyData.targetWhole.find((entry) => synthetic(entry.label) === PAPER_FLOW_SAVINGS_LABEL)
    : undefined;
  const retainedEntry = isIncomeAxis
    ? sankeyData.targetWhole.find((entry) => synthetic(entry.label) === PAPER_FLOW_RETAINED_LABEL)
    : undefined;
  const spend = sankeyData.targetWhole.filter(
    (entry) => entry !== savingsEntry && entry !== retainedEntry,
  );
  const columnCap = detail === "all" ? Number.POSITIVE_INFINITY : PAPER_FLOW_COLUMNS;
  const { kept: shown, hiddenCount, hiddenValue } = foldFlowSide(spend, columnCap, merge);

  // Keyed on the SERVER label, which is the entity: the same category keeps its step in every
  // locale and in every period. The localised text is what gets drawn, not what gets hashed.
  const inks = paperFlowInks(shown.map((entry) => entry.label));
  const restInk: PaperFlowInk = { fill: PAPER_FLOW_REST, texture: "solid" };

  const columns: PaperFlowColumn[] = shown.map((entry) => ({
    label: name(entry.label),
    value: entry.value,
    ink: inks.get(entry.label) ?? restInk,
    kind: "destination",
  }));
  if (hiddenCount > 0) {
    columns.push({
      /* HER LABEL CARRIES NO COUNT (ANTWOORD-geldstroomtekening §2): "Overige uitgaven" — the
         amount is an honest total of what was folded; how many is not what the reader asked. */
      label: tr(t, "reports.builderUi.flowRestSpending", "Other spending"),
      value: hiddenValue,
      ink: restInk,
      kind: "rest",
    });
  }
  /* HER LAST COLUMN. `money_flow` balances its hub by sending the surplus on to "Savings" as an
     ordinary flow, so it ranked among the spending categories and printed as one — money that was
     KEPT, drawn as money that was spent (#726, finding G). Her drawing puts it last, hatched, in
     green, with an explicit plus, and writes underneath what it is. */
  if (savingsEntry) {
    columns.push({
      label: localizeServerLabel(t, savingsEntry.label),
      value: savingsEntry.value,
      ink: { fill: PAPER_FLOW_SAVINGS, texture: "vertical" },
      kind: "savings",
    });
  }
  /* AND WHAT STAYED ON THE ACCOUNT, in the same family and after it. Money that was kept is not
     money that was spent, whether it moved to a savings account or simply did not move at all —
     the difference between the two is a sentence, not an ink. */
  if (retainedEntry) {
    columns.push({
      label: localizeServerLabel(t, retainedEntry.label),
      value: retainedEntry.value,
      ink: { fill: PAPER_FLOW_SAVINGS, texture: "vertical" },
      kind: "retained",
    });
  }

  const sourceCap = detail === "all" ? Number.POSITIVE_INFINITY : PAPER_FLOW_SOURCES;
  const {
    kept: shownSources,
    hiddenCount: hiddenSources,
    hiddenValue: hiddenSourceValue,
  } = foldFlowSide(sankeyData.sourceWhole, sourceCap, merge);
  const sources: PaperFlowSegment[] = shownSources.map((entry, index) => ({
    label: name(entry.label),
    value: entry.value,
    /* A drawdown is money coming OUT of savings to cover a deficit. It arrives on the source side
       because the hub must balance, and it is not earnings — so it does not wear the income green
       even on the one datasource whose left side is income. */
    fill:
      isIncomeAxis && synthetic(entry.label) !== PAPER_FLOW_DRAWDOWN_LABEL
        ? (PAPER_FLOW_INCOME[Math.min(index, PAPER_FLOW_INCOME.length - 1)] ?? PAPER_FLOW_REST)
        : (PAPER_FLOW_STEPS[Math.min(index, PAPER_FLOW_STEPS.length - 1)] ?? PAPER_FLOW_REST),
  }));
  if (hiddenSources > 0) {
    sources.push({
      label: tr(t, "reports.builderUi.flowRestLabel", "{count} other categories", {
        count: hiddenSources,
      }),
      value: hiddenSourceValue,
      fill: PAPER_FLOW_REST,
    });
  }

  /* A LEG THE PLANNER COULD NOT CONVERT (#2008) is a row without a figure, off the drawing, read by
     the rule `blockCaveats` names it by. On the income side the drawn legs are then a part, and
     their sum is no `Total in`; a withheld expense leg starts at the hub and leaves income whole. */
  const incomeWithheld =
    isIncomeAxis && rows.some((row) => row.amount === null && Boolean(row.source_category_id));

  return {
    heading: isIncomeAxis ? null : formatDisplayLabel(sourceKey, t),
    /* BOTH COLUMNS ARE NAMED, ALWAYS. `heading` was set only where the left axis is NOT income,
       because on a bar a heading is what stops months being read as earnings. A ledger has two
       columns and a column with no head is a list of numbers with nothing saying what they are —
       so the heads come from the same two dimension keys the screen's own sankey labels its sides
       with, and the two surfaces cannot drift apart on the wording. */
    sourceHead: formatDisplayLabel(sourceKey, t),
    targetHead: formatDisplayLabel(targetKey, t),
    sources,
    // The WHOLE left side, so a segment's width is its share of the income and not its share of
    // the three that happened to be drawn.
    incomeTotal: incomeWithheld
      ? null
      : sankeyData.sourceWhole.reduce((sum, e) => sum + e.value, 0),
    columns,
  };
}

/**
 * DRAWS WHAT IT IS GIVEN, and is given figures that already close.
 *
 * Every number on this picture is measured over the whole dataset by the caller, so the bar's
 * segments sum to the income and the columns sum to the spending. This component adds no cap of
 * its own and infers no total: `incomeTotal` is passed in rather than summed from the segments,
 * because summing the drawn ones is exactly how the printed shares came to be shares of the top
 * three (#726, finding C).
 */
function PaperMoneyFlow({
  sourceHead,
  targetHead,
  sources,
  incomeTotal,
  columns,
  cut,
  showValues,
  t,
}: {
  /** What each column IS. Both are named now: a ledger column with no head is a list of numbers
   *  with nothing saying what they are, and on a non-income datasource the left head is still the
   *  only thing that says these are months and not earnings (#726, finding B). */
  sourceHead: string;
  targetHead: string;
  sources: PaperFlowSegment[];
  incomeTotal: number | null;
  columns: PaperFlowColumn[];
  /** The rows the datasource held against the rows this page was given (#737, table 1): `Total
   *  in` is a sum over the given rows, and when those are a slice the column says so. Null when
   *  nothing was cut, and on a payload that predates `total_rows`. */
  cut: FlowCut | null;
  /** Her "Bedragen bij de takken". The names stay either way — a row with no name is not a
   *  quieter list, it is an unreadable one. */
  showValues: boolean;
  t: TFn;
}) {
  /* HER §26.1 FOOTNOTE belongs to the column that carries the branch, so it is decided here
     rather than guessed from the dataset one level up. */
  /* THE FOOTNOTE BELONGS TO THE TRANSFER, NOT TO THE BRANCH. `Retained` is drawn in the same
     family — it is money kept — but nothing was transferred, so a sentence about transfers under a
     sheet that has only a retained column would be a caption for something that did not happen.
     That is the whole class of defect this round is closing. */
  const savings = columns.filter((column) => column.kind === "savings");
  const kept = columns.filter((column) => column.kind === "savings" || column.kind === "retained");
  const spending = columns.filter(
    (column) => column.kind !== "savings" && column.kind !== "retained",
  );
  const amount = (value: number) => (showValues ? formatKpiAmount(value, "paper") : "");
  /* HER "BEDRAGEN BIJ DE TAKKEN", ON A LEDGER. The marker is emitted only where there IS an
     amount: the old picture hid the figure behind an `invisible` class on a span that still
     existed, so anything counting amounts counted styled-away ones too. */
  const amountAttrs: Record<string, string | number> = showValues ? { "data-flow-amount": "" } : {};

  const sourceRows: LedgerRow[] = sources.map((source) => ({
    key: source.label,
    label: source.label,
    value: amount(source.value),
    attrs: {
      "data-flow-source": source.label,
      "data-flow-fill": source.fill,
      "data-flow-value": source.value,
    },
    valueAttrs: amountAttrs,
  }));

  const targetRows: LedgerRow[] = [
    ...spending.map((column) => ({
      key: column.label,
      label: column.label,
      value: amount(column.value),
      attrs: {
        "data-flow-column": column.kind,
        "data-flow-label": column.label,
        "data-flow-ink": `${column.ink.fill}|${column.ink.texture}`,
        "data-flow-value": column.value,
      },
      valueAttrs: amountAttrs,
    })),
    ...kept.map((column) => ({
      key: column.label,
      label: column.label,
      /* NO SIGN GLYPH, AND THE CLAIM THAT THERE WAS ONE WAS WRONG. This read "her drawing writes
         the plus"; her markup writes `€ 1.610,00` beside `Gespaard` and nothing else. The glyph
         also sits INSIDE the right-aligned value cell, so the one row it decorated was the one row
         whose amount did not land on the column's right edge — visible in the image as a figure
         half a character out of a column of eight. What sets this row apart is what she uses: a
         rule above it, its own ink, and its own swatch. */
      value: amount(column.value),
      apart: true,
      tone: "transfer" as const,
      swatch: (
        <span
          aria-hidden
          className="inline-block h-[10px] w-[10px] flex-none translate-y-[1px] rounded-[2px] shadow-[inset_0_0_0_1px_var(--hair)]"
          style={paperFlowFill(column.ink)}
        />
      ),
      attrs: {
        "data-flow-column": column.kind,
        "data-flow-label": column.label,
        "data-flow-ink": `${column.ink.fill}|${column.ink.texture}`,
        "data-flow-value": column.value,
      },
      valueAttrs: amountAttrs,
    })),
  ];

  return (
    /* HER TWO COLUMNS. What stood here was a full-width bar and a row of steles with the amounts
       floating above them — the widest, loudest drawing on the sheet, carrying figures at nine
       different heights and no total. Hers is a ledger: names down the left of each column,
       amounts against that column's right edge, and `Totaal in` closing the source side. */
    /* HER `grid-template-columns: 1fr 1px 1fr`. Two lists side by side with air between them are
       two lists; the hairline is what makes them one object with two sides, and it is the only
       rule on her sheet that runs vertically. It starts 18px down and stops 4px short, hers, so it
       reads as a divider rather than as a border. */
    <div className="report-paper-flow grid grid-cols-1 gap-x-[26px] gap-y-7 sm:grid-cols-[minmax(0,1fr)_1px_minmax(0,1fr)]">
      <PaperLedger
        head={sourceHead}
        rows={sourceRows}
        /* THE TOTAL IS THE WHOLE LEFT SIDE, passed in rather than summed from the drawn rows —
           summing the drawn ones is exactly how the printed shares came to be shares of the top
           three (#726, finding C). A withheld one (null, #2008) prints the not-measured mark. */
        total={
          showValues && (incomeTotal === null || incomeTotal > 0)
            ? {
                label: tr(t, "reports.builderUi.paper.totalIn", "Total in"),
                value: formatKpiAmount(incomeTotal, "paper"),
              }
            : null
        }
        caption={
          cut && showValues ? (
            /* #737, TABLE 1: THE ROWS WERE CUT UPSTREAM, AND THE COLUMN SAYS SO. The server took
               its slice (`_apply_row_limit`) before this dataset arrived, so the total above is
               over what the page was given. The stamp the table reads for this case,
               `question.totals`, is a different figure on a flow — `flowCut` says why — so the
               honest line is this one, and it is printed only when it is true. */
            <span data-flow-cut-note={cut.total - cut.shown}>
              {tr(t, "reports.builderUi.paper.flowCut", "Total over {shown} of {total} flows.", {
                shown: cut.shown,
                total: cut.total,
              })}
            </span>
          ) : null
        }
      />
      <span aria-hidden className="my-[18px] mb-[4px] hidden bg-border sm:block" />
      <PaperLedger
        head={targetHead}
        rows={targetRows}
        caption={
          savings.length > 0 ? (
            /* HER §26.1, on the column that carries the branch. The money went somewhere — it just
               did not leave the household — and a row standing among the spending rows says the
               opposite unless something says otherwise. */
            <span data-flow-transfer-note>
              {tr(
                t,
                "reports.builderUi.paper.transferFootnote",
                "Transfers between your own accounts do not count as spending.",
              )}
            </span>
          ) : null
        }
      />
    </div>
  );
}

/**
 * MEMOISED, AND THE COST WAS MEASURED BEFORE IT WAS.
 *
 * The resolution loop removed the network round trip from an edit that cannot move a number, and
 * that left the re-render as the bill. Measured on the review instance: **one keystroke in the
 * report's title field costs 57–159ms and zero requests** — the whole printed document and the
 * whole canvas re-render because the template's NAME changed, and the name appears in one line of
 * the header.
 *
 * This is the expensive half and its props are exactly the ones a title edit does not touch: the
 * widget comes out of `generatedConfig`, the dataset out of `generatedWidgets`, and neither object
 * changes identity when `activeTemplate.name` does. A recharts tree per block, twelve blocks, is
 * the work being skipped.
 */
const GeneratedWidgetVisualizationInner = function GeneratedWidgetVisualization({
  widget,
  resolved,
  period,
  onDrilldown,
  surface = "screen",
  warning,
}: {
  widget: ReportTemplateWidget;
  resolved?: ReportResolvedWidget;
  period: ResolvedPeriod | null;
  onDrilldown?: (row: DatasetRow) => void;
  /* WHICH SURFACE IS ASKING. One widget, two shapes, and only for the flow: a sankey is readable
     on a screen because a reader can move over it, and on paper it is a tangle. Everything else
     draws the same on both, which is what makes the canvas a preview of the page. */
  surface?: "screen" | "paper";
  /* THE PLANNER'S REASON FOR REFUSING THIS BLOCK, when it did (#788 rule 65): the sentence
     `warningsByWidget` reads off `(widget_id=…)`. The canvas draws it itself before it ever asks
     this component; the mailed route reaches this component directly, and without this prop the
     same block printed "No payments in this period". */
  warning?: string;
}) {
  const t = useT();
  /* THE REFUSAL COMES BEFORE EVERY DRAWING PATH, and before the empty-dataset check, because a
     stale dataset with rows in it is exactly the dangerous case: `detectMetricKeys` below falls
     back to "any numeric column row zero happens to have", so a widget asked for [net] would
     draw the [income, expense] it still holds, under a heading that says Net. */
  if (widgetAnswerState(widget, resolved, period) === "stale") {
    return <StaleAnswerState />;
  }

  /* THE THIRTEENTH BLOCK, and the only one with nothing to fetch (her section 22). It is drawn
     before every dataset check below, because those all begin from a datasource it does not have.

     EMPTY PRINTS NOTHING — not an empty box, not a rule, not a gap. The invitation to type belongs
     to the canvas and never leaves the house. */
  if (widget.type === "note") {
    const text = String(widget.style?.text ?? "").trim();
    if (!text) return null;
    return (
      <p
        data-note-block
        className={
          widget.style?.showHeading
            ? "max-w-[62ch] text-[13px] leading-[1.65] text-text-secondary"
            : "max-w-[62ch] text-[12.5px] leading-[1.65] text-text-secondary"
        }
      >
        {text}
      </p>
    );
  }

  /* A REFUSED BLOCK SAYS WHY, in the planner's words and in her frame — the same shell the canvas
     gives it (`data-canvas-warning`), before the dataset is read at all: a refused block's dataset
     is the same empty list as an empty period's, and only the reason tells them apart (#788 rule
     65). `settings` is the notice's fifth reason, the one that is not hers: configuration and data
     disagree. */
  if (warning) {
    return (
      <div data-print-warning={widget.id}>
        <BlockNotice sentence={warning} reason="settings" />
      </div>
    );
  }

  /* #1668: THE INSIGHTS TABLE, drawn from the page's own answer (`years`) as the page draws it,
     without its controls: the lens is the block's, chosen in its inspector, and the years end in
     the report's year. The sentence above it says what the figures are and in which unit, because
     the cells carry none. */
  if (widget.type === "years_table") {
    const years = resolved?.years;
    if (!years || years.all_rows.length === 0) {
      return <EmptyDatasetState reason={resolved?.empty_reason ?? null} />;
    }
    return (
      <div className="flex flex-col gap-2" data-years-table={widget.id}>
        <p className="text-[11.5px] text-text-secondary">{yearsSentence(years, t)}</p>
        <YearsTable data={years} bare />
      </div>
    );
  }

  const rows = getResolvedDataset(resolved);

  /* HER SPARKLINE (§30, 12 September 2026), and it stands BEFORE the empty check on purpose: its
     empty state is its own — "het bedrag verdwijnt en er wordt geen lijn getekend (…) Het bereik
     in tijd blijft, want dat is wat er bekeken is" — while the sentence still comes from
     `blockEmptySentence`, so the planner's reason survives. Everything it draws lives in
     `sparkline-block.tsx`; this file only hands the block its one dimension, its one metric and
     the window it was read over. */
  if (widget.type === "sparkline") {
    return (
      <SparklineBlock
        rows={rows}
        dimensionKey={widget.datasource?.dimensions?.[0] ?? "month"}
        metricKey={widget.datasource?.metrics?.[0] ?? ""}
        emptyReason={resolved?.empty_reason ?? null}
        window={ownWindowOf(resolved)}
      />
    );
  }

  if (rows.length === 0) {
    /* HER §1 (`ANTWOORD-leeg-blok-selectie-ongedaan.md`): "Kolomkoppen van een tabel blijven
       staan, zodat te zien is wat er gestaan zou hebben." With no rows there is no row zero to
       read a key off — `detectMetricKeys` and `detectDimensionKeys` both answer `[]` — so the
       heads come from the QUESTION, and the sentence stands under them where the rows would have
       been. The markup lives in `empty-table-head.tsx`; this hands it the widget and the label. */
    if (widget.type === "table") {
      return (
        <EmptyTableHead widget={widget} label={(key) => formatDisplayLabel(key, t)}>
          <EmptyDatasetState reason={resolved?.empty_reason ?? null} />
        </EmptyTableHead>
      );
    }
    return <EmptyDatasetState reason={resolved?.empty_reason ?? null} />;
  }

  if (widget.type === "statement") {
    // Through the shared formatter: toFixed emits an English point and a U+002D hyphen in
    // every language, so this printed "-2.4%" on a page whose amounts read "−€ 1.234,56".
    /* HER FIVE CASES (§26.4), through the one rule that knows them — `comparisonOf`, with her
       own table as its test. What stood here divided and printed, so "previous was zero" and
       "there is no previous period" reached the page as the same em-dash. */
    const fmtCompare = (deltaPct: number | null, previous: number | null) => {
      const answer = comparisonOf(deltaPct, previous);
      if (answer.kind === "none")
        return tr(t, "reports.builderUi.paper.noComparison", "no comparison");
      if (answer.kind === "undivided") return NOT_MEASURED;
      if (answer.kind === "factor") return `\u00D7${answer.times}`;
      return formatPercent(answer.value, true);
    };
    /* HER VARIANT 6, three fields.
       `Regels` — a statement has section totals and the detail lines under them, so the choice is
       between those two and never a row count. An unset value reads as `all`, which is what every
       report saved before this field already prints; a NEW statement block asks for `main`, which
       is the state her own inspector draws. A saved report may not change shape underneath its
       reader because a control appeared.
       `Vergelijkkolom` — the comparison is a report-wide switch; this turns it off for one block.
       `% van inkomsten` — off by default, and its denominator is the income total the statement
       itself carries, never a sum of the lines this block happens to draw. */
    const wantsMainOnly = String(widget.style?.statementRows ?? "all") === "main";
    const shownRows = wantsMainOnly ? rows.filter((r) => r.kind === "total") : rows;
    /* THREE STATES ON THE WIRE (her §26.4, planner `_shape_comparison`): a comparison nobody
       asked for carries no `previous` key at all; one asked and not measurable — the previous
       window lies before the data — carries `null`, and the column has to stand so that every
       cell can say "no comparison"; one measured zero carries `0`. Testing the VALUE for zero,
       as this did, hid the column in the second case and the sentence never printed. */
    const showCompare =
      widget.style?.compareColumn !== false && shownRows.some((r) => r.previous !== undefined);
    const showPercent = Boolean(widget.style?.percentOfIncome);
    /* THE DENOMINATOR IS A ROW, NOT A SUM. Every statement this renderer draws emits its own
       income total; adding up the lines on screen would divide by whatever survived `Regels`. When
       the row is absent the column is simply not offered — a share of an unknown whole is the
       shape of wrong number this whole section exists to keep off the page. */
    const incomeBase = (() => {
      const row = rows.find((r) => r.group === "income" && r.kind === "total");
      const value = row ? toNumber(row.amount) : null;
      return value !== null && value > 0 ? value : null;
    })();
    const fmtShare = (amount: number | null) => {
      if (amount === null || incomeBase === null) return NOT_MEASURED;
      return formatPercent((Math.abs(amount) / incomeBase) * 100, false);
    };
    return (
      /* A TABLE, NOT A STACK OF DIVS (#665). Three of her fourteen templates lead with a
         statement — profit & loss, cash flow, balance — and on a household they run twenty to
         sixty lines, over a page. A `<div>` is no row group, so `thead { display:
         table-header-group }` had nothing to repeat and the column names stayed on page one.
         Same columns, same widths, same inks and data attributes as the divs carried; what the
         browser gains is a head it can repeat and rows it can break between. The two classes are
         what the print stylesheet frees from overflow and height so the block can fragment. */
      <div className="report-print-statement report-chart-shell flex h-full flex-col overflow-hidden">
        <div className="report-print-statement-scroll min-h-0 flex-1 overflow-auto px-3">
          <table className="w-full text-xs">
            <thead>
              <tr className="label-micro">
                <th scope="col" className="border-b border-border-soft py-1.5 text-left">
                  {tr(t, "reports.builderUi.statementLine", "Line")}
                </th>
                <th scope="col" className="border-b border-border-soft py-1.5 pl-2 text-right">
                  {tr(t, "reports.builderUi.statementPeriod", "This period")}
                </th>
                {showPercent && incomeBase !== null && (
                  <th
                    scope="col"
                    className="w-20 border-b border-border-soft py-1.5 pl-2 text-right"
                  >
                    {tr(t, "reports.builderUi.fieldPercentOfIncome", "% of income")}
                  </th>
                )}
                {showCompare && (
                  <th
                    scope="col"
                    className="w-20 border-b border-border-soft py-1.5 pl-2 text-right"
                  >
                    {tr(t, "reports.builderUi.statementVsPrev", "vs prev")}
                  </th>
                )}
              </tr>
            </thead>
            <tbody>
              {shownRows.map((r, index) => {
                const label = String(r.label ?? "");
                const group = String(r.group ?? "");
                const isTotal = r.kind === "total";
                const isResult = group === "result";
                // No `?? 0` here. The planner keeps a statement line it could not measure, with
                // `amount: None`, so that a statement whose lines do not add up to its own total
                // says why on the page. Coercing that to a zero erased the refusal — and `0 >= 0`
                // then tinted it with income ink, so a currency the app could not convert printed
                // as a green nought. The same guard is already written for the KPI tile below.
                const amount = toNumber(r.amount);
                const signed = Boolean(r.signed);
                /* HER PAPIER-TEKEN §1: a figure that can go both ways spells its sign as text,
                   always — the ink is never the only channel. In the base, as a cell (#1906). */
                const shownAmount = formatEur(amount, "exact", undefined, signed || isResult);
                const shownShare = fmtShare(amount);
                const dpct = r.delta_pct == null ? null : toNumber(r.delta_pct);
                const prev = r.previous === undefined ? null : toNumber(r.previous);
                /* NO DIRECTIONAL INK ON THIS COLUMN — her §26.4. A minus on an expense is good
                   news and a minus on income is bad, so a colour would have to know which of the
                   two it is looking at; on paper a green minus is a riddle with no way to ask.
                   The sign carries it. What is left is a two-state ink: the reading one when
                   there is an answer, the muted one when the honest answer is that there is
                   none. */
                const answered = comparisonOf(dpct, prev).kind !== "none";
                const shownCompare = fmtCompare(dpct, prev);
                /* HER §26.4 (s4 #44): a previous of € 0,00 has no percentage, and the cell says so
                   with the mark — AND the absolute difference beside it, because "from nothing to
                   € 250,00" is an answer the reader can use where the mark alone is not. `delta`
                   is the planner's own; this cell adds nothing up. */
                const undividedDelta =
                  comparisonOf(dpct, prev).kind === "undivided" ? toNumber(r.delta) : null;
                /* THE RULES SIT ON THE CELLS, not on the row: a table's rows collapse their
                   borders into the cells, and the air a total used to take as `mt-` is padding
                   now, because a row has no margin. */
                const cell = cn(
                  "py-1 align-baseline",
                  isTotal && "border-t border-border-soft pt-1.5",
                  isResult && "border-t-2 border-border pt-2",
                );
                return (
                  <tr
                    key={`${group}-${label}-${index}`}
                    data-statement-group={group}
                    data-statement-kind={String(r.kind ?? "")}
                    data-statement-label={label}
                    className={cn(isTotal && "font-semibold", isResult && "text-sm")}
                  >
                    <td
                      /* IT WRAPS (§26.5). An ellipsis promises a rest the reader can reach, and a
                         printed sheet cannot keep that promise. The row gets taller instead. */
                      className={cn(cell, "break-words", !isTotal && "pl-2 text-text-secondary")}
                    >
                      {/* A LINE THAT IS A CATEGORY IS NAMED BY ITS ID (#1782), which rides
                          beside its stored — English — name; a line the planner made up is
                          named by that name. */}
                      {dimensionCellLabel(r, "label", t)}
                    </td>
                    <td
                      data-statement-amount=""
                      className={cn(
                        cell,
                        /* HER F13: THE MARK IS NOT A FIGURE. `num` is the amount face, and a cell
                           that carried it whatever it held set the not-measured mark in the serif
                           her rule keeps it out of. The alignment is the cell's, not the figure's,
                           so it stays whatever is printed. Same rule on the three cells below. */
                        figureFace(
                          shownAmount,
                          amount !== null &&
                            (signed || isResult) &&
                            (amount >= 0 ? "text-income" : "text-expense"),
                        ),
                        "tabular-nums whitespace-nowrap pl-2 text-right",
                      )}
                    >
                      {shownAmount}
                    </td>
                    {showPercent && incomeBase !== null && (
                      <td
                        data-statement-share=""
                        className={cn(
                          cell,
                          figureFace(shownShare, "text-text-secondary"),
                          "w-20 tabular-nums whitespace-nowrap pl-2 text-right text-[11.5px]",
                        )}
                      >
                        {shownShare}
                      </td>
                    )}
                    {showCompare && (
                      <td
                        data-statement-compare=""
                        className={cn(
                          cell,
                          figureFace(
                            shownCompare,
                            answered ? "text-text-primary" : "text-text-muted",
                          ),
                          "w-20 tabular-nums whitespace-nowrap pl-2 text-right text-[11.5px]",
                        )}
                      >
                        {shownCompare}
                        {undividedDelta !== null && (
                          /* THE FIGURE IN THE FIGURE FACE, the mark outside it (F13). */
                          <span
                            data-statement-undivided-delta
                            className="num pl-1 text-text-secondary"
                          >
                            {formatEur(undividedDelta, "exact", undefined, true)}
                          </span>
                        )}
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    );
  }

  const metricKeys = detectMetricKeys(widget, rows);
  const dimensionKeys = detectDimensionKeys(widget, rows);
  /* HER CAPTION (§25) AND WHAT IT CARRIES (§12), built once for every chart below. The figure
     that stands under a series name is the stamped one, measured over the whole dataset — adding
     up the drawn rows gives a different number the moment a row limit cut anything, and nothing
     on the page would say which of the two the reader is looking at. */
  const legendFor = (keys: readonly string[]) =>
    legendSeries(resolved, rows, keys, (key) => formatDisplayLabel(key, t));
  const legendFigure = (key: string, value: number | null) =>
    value === null ? NOT_MEASURED : formatCell(key, value);
  const legendColor = (key: string) => metricColor(key, metricKeys);
  const xKey = dimensionKeys[0] ?? "label";
  /* A NAME UNDER A TICK IS THE NAME THE TABLE PRINTS (#1782). A tick is handed its value and not
     its row, and `axisTickLabel` passes a name through, so the budget preset's bar printed
     `Groceries` under a Dutch title; the row beside it carries the id that names it. The name is
     looked up before the tick is spelled, and a period is not a name, so it keeps the axis's own
     spelling. */
  const tickNames = namedCells(rows, xKey, t);
  const tickName = (value: unknown) => tickNames.get(String(value ?? "").trim()) ?? value;
  const primaryMetric = metricKeys[0];

  if (!primaryMetric) {
    /* THE TWO REASONS ARE NOT THE SAME REASON. Rows but no asked-for column is a settings problem
       the reader can fix; an empty period is not, and saying the second when the first is true
       sends them to change the window instead of the metric. */
    return (widget.datasource?.metrics ?? []).length > 0 ? (
      <MissingMetricState metrics={widget.datasource?.metrics ?? []} t={t} />
    ) : (
      <EmptyDatasetState reason={resolved?.empty_reason ?? null} />
    );
  }

  if (widget.type === "kpi") {
    // OVER THE WHOLE, not over the drawing — and the divisor has to travel with the numerator,
    // or the average is everyone's total divided by the visible ones.
    const total = wholeDatasetValue(resolved, rows, primaryMetric);
    const divisor = wholeDatasetRows(resolved, rows);
    const avg = total === null || divisor === 0 ? null : total / divisor;
    /* THROUGH THE SAME HELPER AS EVERY OTHER PIECE OF PRESET TEXT. A caption shipped with a
       template has a key; one the reader typed does not, and comes back unchanged. Read on the
       running builder: her `Vaste lasten` sheet printed its English under a Dutch figure. */
    const caption = localizePresetText(t, String(widget.style?.subtitle ?? ""));
    /* HER F13: "Een KPI-tegel met een kastlijntje draagt zijn reden in de duidingsregel: 'één rij
       kon niet worden opgeteld'. Zonder die regel kan de lezer niets met de mededeling." The
       reason is the count of rows whose figure is a hole — the same rows the sum refused —
       read off the whole dataset when the canvas hands one over. Block D of 13 September
       reported this as built and it was the legend line, not the reason (status, 14 September). */
    const unsummed =
      total === null
        ? /* FROM THE PLANNER FIRST: `question.unsummed` counts the holes over the WHOLE dataset,
             in the same walk that refused the total. The rows this page holds are, on the mailed
             route, the rows AFTER the limit — a hole in a cut row made the total refuse and this
             count say nothing (the second readers of 14 September). The local count stays for a
             payload written before the planner said it. */
          (resolved?.question?.unsummed?.[primaryMetric] ??
          ((resolved?.whole_dataset as DatasetRow[] | undefined) ?? rows).filter(
            (row) => !isSubtotalRow(row) && toNumber(row[primaryMetric]) === null,
          ).length)
        : 0;
    /* THE KIND THE COLUMN HOLDS — the question every cell and remainder line below asks
       through `formatCell`, and the one place on the page that did not: a kerncijfer on
       `transaction_count` went to the money formatter and printed "€ 312", a price on how
       many (#737, O2). Money keeps its surface rule — whole euros on a screen, cents on
       paper — and a count or a share has no surface rule to keep. */
    const headline =
      total !== null && columnKind(primaryMetric) !== "money"
        ? formatCell(primaryMetric, total)
        : formatKpiAmount(total, surface, isSignedColumn(primaryMetric));
    return (
      /* NO CARD (§5, "Geen kaders"). A kerncijfer is a quarter row on her sheet and it carries a
         label and a figure — not a tinted, bordered tile. This was the last framed block on the
         page after `03620a3a` took the frames off the charts, and it survived because a KPI block
         is not in the preset the comparison rendered. */
      <div className="report-block-shell flex h-full flex-col justify-center px-1 py-3">
        <p className="label-micro">{formatDisplayLabel(primaryMetric, t)}</p>
        <p
          className={cn(
            // `num` is what the print stylesheet reads to hand an amount to the serif. The
            // headline figure of a report is the amount a reader looks at first — and her F13
            // keeps that face off the not-measured mark, which stands in the muted ink instead.
            // A withheld figure has no direction: `null >= 0` is TRUE and would tint it green.
            figureFace(headline, total !== null && polarityInk(primaryMetric, total)),
            "text-2xl tabular-nums",
          )}
        >
          {headline}
        </p>
        {/* The average line goes rather than stating "€ 0 per row" about a figure that has no
          value: a sentence is the wrong place for an em-dash — the reading disappears into it
          instead of being named. */}
        {/* HER "BIJSCHRIFT" (section 20). The custom kerncijfer has carried one since it was
            built (`style.subtitle`); the plain one had no way to say what its figure means, which
            on a sheet a reader files is the difference between a number and a fact. Same key, so
            switching a block between the two types keeps the sentence. */}
        {total === null && (
          <p data-kpi-reason className="mt-1 text-xs text-text-secondary">
            {unsummed > 0
              ? t("reports.builderUi.paper.kpiUnsummed", { count: unsummed })
              : t("reports.builderUi.paper.kpiUnsummedUnknown")}
          </p>
        )}
        {caption && <p className="mt-1 text-xs text-text-secondary">{caption}</p>}
        {avg !== null && (
          <p className="mt-1 text-xs text-text-secondary">
            {tr(t, "reports.builderUi.averagePerRow", "Average: {value} per row", {
              // The kind the headline has: an average of counts is not a price either.
              value: formatCell(primaryMetric, avg),
            })}
          </p>
        )}
      </div>
    );
  }

  if (widget.type === "custom_kpi") {
    const aggregation = String(widget.style?.aggregation ?? "sum");
    const format = String(widget.style?.format ?? "currency");
    const colorMode = String(widget.style?.color_mode ?? "auto");
    const subtitle = localizePresetText(t, String(widget.style?.subtitle ?? ""));

    let value: number | null = null;
    if (primaryMetric) {
      if (aggregation === "average") {
        const total = wholeDatasetValue(resolved, rows, primaryMetric);
        const divisor = wholeDatasetRows(resolved, rows);
        value = total === null || divisor === 0 ? null : total / divisor;
      } else if (aggregation === "count") {
        // A COUNT IS NOT MONEY: rows can always be counted, whatever their amounts converted to.
        // It is still a count of the DATASET and not of the page, so it reads the whole.
        value = wholeDatasetRows(resolved, rows);
      } else if (aggregation === "latest") {
        // NOT REPAIRED, deliberately: "the last row" depends on the order the server sent,
        // which a total cannot recover. Reported rather than guessed at.
        const last = rows[rows.length - 1];
        value = last ? toNumber(last[primaryMetric]) : null;
      } else {
        value = wholeDatasetValue(resolved, rows, primaryMetric);
      }
    }

    const formattedValue =
      value === null
        ? formatKpiAmount(null, surface)
        : format === "percent"
          ? // The shared percentage, not a second `Intl`: it normalises the sign glyph and applies
            // R12's decimal rule (one decimal below 10%, none above), which this branch did not.
            formatPercent(value)
          : format === "number"
            ? formatPlainNumber(value)
            : formatKpiAmount(value, surface, isSignedColumn(primaryMetric));

    /* AUTO IS THE COLUMN, NOT THE SIGN — the rule the table cells already follow. `value >= 0`
       put the income green on a spending total, which is a magnitude and points one way;
       `polarityInk` gives such a column no ink, and a column that does point both ways carries
       its sign as text in the figure above, so the colour is never the only channel. */
    const colorClass =
      colorMode === "income"
        ? "text-income"
        : colorMode === "expense"
          ? "text-expense"
          : colorMode === "neutral"
            ? "text-text-primary"
            : value === null
              ? "text-text-muted"
              : polarityInk(primaryMetric, value);

    /* THROUGH THE SAME HELPER AS THE PLAIN KERNCIJFER'S CAPTION. A title shipped with a template
       has a key and printed its English inside a Dutch block; one the reader typed has none and
       comes back unchanged. */
    const rawTitle = String(widget.style?.title ?? formatDisplayLabel(primaryMetric ?? "", t));
    const displayTitle = localizePresetText(t, rawTitle);
    /* HER COVERAGE SENTENCE (sjablonen-14, sjabloon 4): "312 tegenpartijen · de grootste twintig
       dekken 61%". A count says how many; this says how much of the whole the largest N of them
       hold. Whether the page may say it — every row here, a stamped whole, N below the count — is
       decided in `kpi-coverage.ts`, with its own cases; this branch only prints the answer. */
    const coverage =
      aggregation === "count"
        ? coverageOfLargest(resolved, rows, primaryMetric, widget.style?.coverage_top)
        : null;
    /* HER F13 ON THIS TILE TOO: "Een KPI-tegel met een kastlijntje draagt zijn reden in de
       duidingsregel". The plain kerncijfer carried it since the block of 14 September; this one
       printed the mark and nothing under it (the second readers, the same day). The planner's
       count over the whole dataset first, then the holes in the rows this page holds. */
    const customUnsummed =
      value === null && primaryMetric
        ? (resolved?.question?.unsummed?.[primaryMetric] ??
          ((resolved?.whole_dataset as DatasetRow[] | undefined) ?? rows).filter(
            (row) => !isSubtotalRow(row) && toNumber(row[primaryMetric]) === null,
          ).length)
        : 0;

    return (
      /* NO CARD (§5) — the same reason as the kerncijfer above. Plain block comment, not the
         braced JSX form: this sits directly after `return (`, where braces would be an empty
         block in expression position rather than a comment. */
      <div className="report-block-shell flex h-full flex-col items-center justify-center gap-1 px-1 py-3 text-center">
        <p className="label-micro">{displayTitle}</p>
        {/* F13: the mark is never in the figure face — `figureFace` is the one rule, and it
            reads the text, so `num` leaves with the figure. */}
        <p className={cn(figureFace(formattedValue, colorClass), "text-2xl tabular-nums")}>
          {formattedValue}
        </p>
        {value === null && (
          <p data-kpi-reason className="mt-0.5 text-xs text-text-secondary">
            {customUnsummed > 0
              ? t("reports.builderUi.paper.kpiUnsummed", { count: customUnsummed })
              : t("reports.builderUi.paper.kpiUnsummedUnknown")}
          </p>
        )}
        {subtitle && <p className="mt-0.5 text-xs text-text-secondary">{subtitle}</p>}
        {coverage && (
          <p data-kpi-coverage className="mt-0.5 text-xs text-text-secondary">
            {tr(t, "reports.builderUi.kpiCoverage", "the largest {n} cover {share}", {
              n: coverage.n,
              share: formatPercent(coverage.share),
            })}
          </p>
        )}
      </div>
    );
  }

  if (widget.type === "table") {
    const totalRow = Boolean(widget.style?.totalRow);
    const columns = [...dimensionKeys, ...metricKeys];
    const numericColumns = new Set(
      columns.filter(
        (column) =>
          metricKeys.includes(column) || rows.some((row) => toNumber(row[column]) !== null),
      ),
    );
    // What the datasource had and did not hand over. `total_rows` is absent on an archived
    // payload that predates the field, and on those the honest answer is to claim nothing.
    const omittedRows = Math.max(0, (resolved?.total_rows ?? rows.length) - rows.length);
    /* WHAT IS MISSING, IN MONEY (her paper answer, section 5: "19 overige tegenpartijen —
       € 30.017,82"). The page cannot compute this: the row limit cut the dataset upstream, so
       everything here can add up is what it was already shown. The server measures the whole before
       it cuts and stamps it on the question; this subtracts what is drawn. Null — and the line
       falls back to the bare count — when the datasource sent no total for this metric, which is
       the honest answer rather than a zero. */
    const omittedValue = (() => {
      const key = metricKeys[0];
      const whole = key ? resolved?.question?.totals?.[key] : undefined;
      if (!key || omittedRows === 0 || typeof whole !== "number") return null;
      /* A REMAINDER IS ONLY A REMAINDER FOR A FIGURE THAT ADDS UP. A percentage does not: the
         difference between the whole's percentage and the drawn rows' percentages is not a
         percentage of anything. The line falls back to its bare count there. */
      if (columnKind(key) === "ratio") return null;
      /* THE SERVER'S WHOLE LEAVES A STATEMENT'S OWN TOTALS OUT (`_metric_totals` skips
         kind === "total"), so the drawn side has to as well — or a statement whose drawn rows were
         250, 50 and their total of 300 read "shown 600" against a whole of 500 and named the other
         four rows as −100, a negative remainder on a page where nothing is (#788 rule 41). */
      const base = getBaseCurrency();
      const shown =
        sumAmounts(
          rows.map((row) => (isSubtotalRow(row) ? 0 : (toNumber(row[key]) ?? 0))),
          base,
        ) ?? Number.NaN;
      return { key, value: sumAmounts([whole, -shown], base) ?? Number.NaN };
    })();
    /* HER §5, THE SECOND HALF, MEASURED IN ADVANCE: "de bedragkolom reserveert de breedte van
       zijn grootste waarde … met uitlijnende cijfers is dat vooraf te meten". A table that breaks
       over sheets reaches this renderer as one WINDOW per sheet — a resolved answer with fewer
       rows in it — and a column sized off the rows in the window is a different column on every
       sheet. Measured 13 September in the exported PDF (e2e H4): the `Amount` head stood at
       x=405.6 on the first sheet, which held the seven-digit figure, and at 317.9 on the two
       sheets after it. So every figure column carries its widest value in its head, formatted as
       the cells format it and in the cells' own classes, on a line of no height — read off the
       WHOLE dataset when the canvas hands one over (`whole_dataset`), and off these rows
       otherwise. The eye never sees it; the layout cannot ignore it. */
    const reserveRows = (resolved?.whole_dataset as DatasetRow[] | undefined) ?? rows;
    const reservation = new Map<string, string>();
    for (const column of numericColumns) {
      let widest = "";
      for (const row of reserveRows) {
        const value = toNumber(row[column]);
        if (value === null) continue;
        const text = formatCell(column, value, isSignedColumn(column));
        if (text.length > widest.length) widest = text;
      }
      if (widest) reservation.set(column, widest);
    }
    return (
      <div className="report-print-table-scroll h-full overflow-auto rounded-card bg-bg-surface">
        <table className="min-w-full text-xs">
          <thead className="text-text-secondary">
            <tr>
              {columns.map((column) => (
                <th
                  key={column}
                  data-numeric={numericColumns.has(column) ? "true" : "false"}
                  className={cn(
                    "whitespace-nowrap border-b border-border-soft px-2 py-1.5 font-semibold",
                    /* SHRINK TO THE RESERVE. Auto layout hands a table's slack out in proportion
                       to each column's widest content, so two sheets of one table whose text
                       column holds different names laid their figure columns at different x —
                       measured after the reserve below landed: `Amount` at 405.6 on the sheet
                       with the long name, 340.4 on the next. `width: 1px` is the rule that makes
                       a column exactly as wide as its widest content and no wider; the reserve IS
                       that content, so the figure columns are the same on every sheet and the
                       text column takes the rest. */
                    numericColumns.has(column) ? "w-px text-right" : "text-left",
                  )}
                >
                  {reservation.has(column) ? (
                    <span
                      aria-hidden="true"
                      className={cn(
                        "block h-0 overflow-hidden font-normal tabular whitespace-nowrap",
                        columnKind(column) === "money" ? "num" : "",
                      )}
                    >
                      {reservation.get(column)}
                    </span>
                  ) : null}
                  {formatDisplayLabel(column, t)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => (
              <tr
                key={index}
                className={[
                  "text-text-secondary",
                  onDrilldown ? "cursor-pointer hover:bg-bg-tint/45" : "",
                ].join(" ")}
                onClick={() => onDrilldown?.(row)}
                /* THE ROW TAKES THE FOCUS WHEN IT TAKES A CLICK (her R6). The transaction table's
                   shape (#995): no `role="button"`, which would take the row out of its table, and
                   no `aria-label`, which would replace the cells as the name a reader hears. Enter
                   and Space, on the row itself, and `preventDefault` so Space does not scroll the
                   sheet from under the drawer that opens. No handler, no tabindex: paper and an
                   archived run offer no click, so they offer no stop either. */
                tabIndex={onDrilldown ? 0 : undefined}
                onKeyDown={(event) => {
                  if (!onDrilldown || event.target !== event.currentTarget) return;
                  if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    onDrilldown(row);
                  }
                }}
              >
                {columns.map((column) => {
                  const numeric = toNumber(row[column]);
                  return (
                    <td
                      key={column}
                      data-numeric={
                        numeric !== null || numericColumns.has(column) ? "true" : "false"
                      }
                      className={cn(
                        "px-2 py-1.5",
                        /* NOWRAP ON FIGURES ONLY, and that is the second half of her §26.5 rather
                           than an exception to the first: "de bedragkolom reserveert de breedte
                           van zijn grootste waarde", which a column that may break cannot do. A
                           long counterparty name runs on to a second line and the row grows. */
                        numeric !== null || numericColumns.has(column)
                          ? "tabular whitespace-nowrap text-right"
                          : "text-left",
                        /* MONEY ONLY. `num` carries the serif, and a count of transactions is not
                           an amount — it would take the figure face for a figure that is not one. */
                        numeric !== null && columnKind(column) === "money" ? "num" : "",
                        /* THE COLUMN, NOT THE SIGN. What stood here matched four substrings on
                           the column name for the colour and coloured by `numeric >= 0` — so an
                           expense column, which the datasources return as a magnitude, was green
                           on every row it ever drew. `polarityInk` returns nothing at all for a
                           column that can only point one way, because a colour on such a figure
                           claims a direction it does not have. */
                        numeric !== null ? polarityInk(column, numeric) : "",
                      )}
                    >
                      {numeric !== null
                        ? formatCell(column, numeric, isSignedColumn(column))
                        : /* A PERIOD KEY IS SPELLED, A CATEGORY IS NAMED BY ITS ID, EVERYTHING
                             ELSE STANDS. `2026-08` on a Dutch sheet is a machine string on
                             paper, and so is the stored category name, English on every install
                             (#912); `dimensionCellLabel` holds both rules for this cell and the
                             appendix's, and returns anything else unchanged. */
                          /* A HOLE IN A FIGURE COLUMN IS HER MARK (F9: "null → —", U+2014). This
                             printed the hyphen the label fallback carries, so a table whose F13
                             line said "— betekent: niet gemeten" showed "-" in the cell it was
                             explaining. A label that is missing keeps the hyphen: it is a name
                             nobody wrote, not a measurement nobody made. */
                          numericColumns.has(column) && row[column] == null
                          ? /* NO BUDGET IS NOT ZERO, AND NOT A HOLE EITHER (her paper answer,
                               s4 #118): the planner writes `budget: null` for a category nobody
                               set a target for, and the cell says so in words. `variance` and
                               `utilization_pct` on the same row keep her mark — those were not
                               measured, and F13's line explains the mark, not the word. */
                            column === "budget"
                            ? tr(t, "reports.builderUi.paper.noBudget", "no budget")
                            : NOT_MEASURED
                          : dimensionCellLabel(row, column, t)}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
          {/* HER "TOTAALREGEL" (section 20), AND IT READS THE STAMP RATHER THAN THE PAGE.
              `question.totals` is measured on the whole dataset before the row limit cuts it — so
              a table showing six of twenty-five counterparties totals twenty-five. Adding up the
              drawn rows would print the sum of a slice under a line that says Total, which is the
              exact defect the stamp exists to prevent.

              And the stamp REFUSES rather than guesses, in three cases this line inherits for
              free: a stock metric (a balance is a reading, not a sum), a population with a hole in
              it, and the subtotal rows a statement writes into its own dataset. A column it does
              not carry prints the not-measured mark, because a blank cell in a total row reads as
              zero. */}
          {totalRow && (
            <tfoot>
              <tr data-table-total="" className="font-semibold text-text-primary">
                {columns.map((column, index) => {
                  const stamped = resolved?.question?.totals?.[column];
                  const numeric = numericColumns.has(column);
                  const figure =
                    typeof stamped === "number" ? formatCell(column, stamped) : NOT_MEASURED;
                  return (
                    <td
                      key={column}
                      data-numeric={numeric ? "true" : "false"}
                      className={cn(
                        "border-t border-border px-2 py-1.5",
                        numeric ? "tabular whitespace-nowrap text-right" : "text-left",
                        numeric && columnKind(column) === "money" ? figureFace(figure) : "",
                      )}
                    >
                      {index === 0 && !numeric
                        ? tr(t, "reports.builderUi.fieldTotalRow", "Total")
                        : numeric
                          ? figure
                          : ""}
                    </td>
                  );
                })}
              </tr>
            </tfoot>
          )}
        </table>
        {omittedRows > 0 && (
          /* The rows the DATASOURCE dropped, named. The document itself no longer drops any: it
             used to draw `rows.slice(0, 20)` and say nothing, so a preset asking for every
             category showed twenty of sixty. `moreCount` is already hand-translated in all 22
             languages, so this needs no new key; the count is on the attribute as well, where a
             test can read it in any locale. */
          <p
            data-rows-omitted={omittedRows}
            /* `tabular-nums` and not `num`: this is a sentence with an amount in it, and the
               serif is for a figure that stands alone (R21). The digits still have to keep one
               width, or "de overige 19 — € 30.017,82" shifts against the column above it. */
            className="border-t border-border-soft px-2 py-1.5 text-xs tabular-nums text-text-muted"
          >
            {omittedValue === null
              ? tr(t, "reports.builderUi.moreCount", "+{count} more", { count: omittedRows })
              : tr(t, "reports.builderUi.restNamed", "the other {count} — {column}: {amount}", {
                  count: omittedRows,
                  /* WHICH COLUMN. The presets' tables carry two or three metric columns
                     (`amount, transaction_count`; `budget, actual, variance`) and this line
                     names the remainder of the FIRST — a figure under three heads with no word
                     saying which (#737, O1). The same spelling as the head above it. */
                  column: formatDisplayLabel(omittedValue.key, t),
                  /* THROUGH THE SAME QUESTION EVERY CELL ABOVE IS ASKED. This line formatted with
                     `formatEur` unconditionally while the cells two screens up went through
                     `columnKind` — so a table whose first metric is `transaction_count` printed
                     "the other 19 — € 312,00", pricing a count of transactions (#726, finding D). */
                  amount: formatCell(omittedValue.key, omittedValue.value),
                })}
          </p>
        )}
      </div>
    );
  }

  if (widget.type === "pie") {
    /* F9: A ROW WITH NO FIGURE WAS NOT MEASURED. `?? 0` made it a zero and the `> 0` filter then
       dropped it — the same fate as a real zero, and a ring that silently did not add up to its
       own list. `measuredSlices` keeps the two apart; the legend names the unmeasured below. */
    /* A STATEMENT'S TOTALS ARE NO SHARES (#1782): `Total assets` and `Net worth` are sums of the
       lines beside them, and a ring that draws them draws the money twice. A line is named as the
       statement names it — the planner's names, and a category by its id. */
    const { slices, unmeasured } = measuredSlices(
      rows
        .filter((row) => !isSubtotalRow(row))
        .map((row) => ({
          name: String(tickName(row[xKey]) ?? "Unknown"),
          // The stable identity key: the category id where the dataset carries one,
          // otherwise the label — which covers merchant, account and month series.
          key: typeof row.category_id === "string" ? row.category_id : String(row[xKey] ?? ""),
          value: toNumber(row[primaryMetric]),
          __source: row,
        })),
    );

    if (slices.length === 0 && unmeasured.length === 0) {
      return <EmptyDatasetState reason={resolved?.empty_reason ?? null} />;
    }

    // Collapse the tail into one "Other" slice rather than drawing it and omitting it
    // from the legend: the chart and its legend now describe the same thing, and the
    // total still adds up. `__source` is deliberately absent so "Other" is not
    // drillable — it has no single row behind it.
    /* HER "SEGMENTEN (top 5 · 8 · alles)" and "REST ALS OVERIG" (section 20). The cap was a
       constant; it is now the reader's, and `alles` really is all of them. */
    const segmentCap = (() => {
      /* FIVE, NOT SIX. Her §20 offers "Segmenten (top 5 · 8 · alles)" and six is not one of the
         three; her own donut draws four named shares and an `Overig`. Ours defaulted to the shared
         `SERIES_CAP`, which is the mobile screens' cap and belongs to them, and printed seven rows
         beside a ring that has room for five. */
      const asked = Number(widget.style?.segments ?? 5);
      return Number.isFinite(asked) && asked > 0 ? asked : slices.length;
    })();
    const otherBucket = widget.style?.otherBucket !== false;
    /* THE CAP, HER 3% FLOOR AND THE BUCKET ARE ONE FOLD, in `pie-slices.ts` with tests of its
       own. The cap counts segments, not named ones (her ring carries five strokes and the fifth
       is `Overig`); a segment under 3% of the ring goes into `Overig` at every cap, "ook bij
       Alles" (#190); and without the bucket the tail is dropped, not hidden. */
    const { head, tail } = foldPieSlices(slices, segmentCap, otherBucket);
    const identities = assignSeriesIdentities([...head, ...unmeasured].map((item) => item.key));
    const legendValue = String(widget.style?.legendValue ?? "amount");
    /* THE DENOMINATOR IS THE WHOLE WHERE THERE IS ONE. `question.totals` is measured before the
       row limit, so a donut drawn from twenty of sixty categories still says what share each of
       its twenty is of all sixty. Falling back to the drawn sum is the honest second choice, and
       never zero: a division by nothing would print Infinity beside a slice. */
    const addUp = (values: number[]) =>
      columnKind(primaryMetric) === "money"
        ? (sumAmounts(values, getBaseCurrency()) ?? Number.NaN)
        : values.reduce((sum, value) => sum + value, 0);
    const legendDenominator = (() => {
      const stamped = resolved?.question?.totals?.[primaryMetric];
      const whole = typeof stamped === "number" ? Math.abs(stamped) : 0;
      const drawn = addUp(slices.map((item) => item.value));
      return whole > 0 ? whole : drawn > 0 ? drawn : 1;
    })();
    const pieData: {
      name: string;
      value: number;
      identity: SeriesIdentity;
      textureKey: string;
      __source?: DatasetRow;
      __aggregate?: boolean;
    }[] = head.map((item) => ({
      /* THE SLICE'S NAME IS RESOLVED BY ID, not taken as stored (#912). `item.key` is the category
         id for every category-shaped dataset, and `categoryNames.<id>` is the only place that knows
         what a curated category is called in the reader's language. `tr` falls back to the stored
         name, so a key that is not a category — or a category the reader made themselves — keeps
         it. The legend label below reads this name, so one resolution covers both. */
      name: tr(t, `categoryNames.${item.key}`, item.name),
      value: item.value,
      identity: identities.get(item.key) ?? OTHER_IDENTITY,
      textureKey: item.key,
      __source: item.__source,
    }));

    if (tail.length > 0) {
      pieData.push({
        /* HOW MANY THE TAIL HOLDS, in the name itself (her §26.2 list, "Overig · n posten"): a
           reader of the legend can tell a rest of two from a rest of nineteen without opening
           the appendix. The word stays the one every legend uses (`categoryChart.other`, fed in
           as `{other}`); `_plural` picks the form; the count is the tail's, not a sum. */
        name: tr(t, "reports.builderUi.paper.otherCount", "{other} · {count} items", {
          other: tr(t, "categoryChart.other", "Other"),
          count: tail.length,
        }),
        value: addUp(tail.map((item) => item.value)),
        identity: OTHER_IDENTITY,
        textureKey: "",
        __aggregate: true,
      });
    }

    /* F9 UNDER THE RING: a category that could not be measured is NAMED, NOT DRAWN. It has no
       size, so it gets no wedge and no share; the legend lists it with her mark, and F13's line
       under the block says what the mark means. Its swatch is the category's own, as under a
       bar that is not there — the neutral one would read as a second `Other`. */
    const legendRows: Array<{
      name: string;
      value: number | null;
      identity: SeriesIdentity;
      textureKey: string;
    }> = [
      ...pieData,
      ...unmeasured.map((item) => ({
        name: tr(t, `categoryNames.${item.key}`, item.name),
        value: null,
        identity: identities.get(item.key) ?? OTHER_IDENTITY,
        textureKey: item.key,
      })),
    ];

    const textureNamespace = `report-pie-${widget.id}`;

    return (
      /* HER TREE (section 25): "figure per grafiek, met de legenda als figcaption". The legend is
         our own markup here, so it becomes the caption itself rather than being copied into one —
         which is the whole of her reason for giving a chart no alternative text: "wat een
         schermlezer hoort, is wat er gedrukt staat, en het kan dus niet uit elkaar lopen." */
      <figure
        data-chart-aside
        className="report-chart-shell report-chart-shell-pie m-0 flex h-full flex-col"
      >
        <div className="report-chart-pie-canvas min-h-0 flex-1">
          <ResponsiveContainer width="100%" height="100%">
            <PieChart>
              <defs>
                <CategoryTextureDefs
                  idPrefix={textureNamespace}
                  entries={pieData.map((entry) => ({
                    id: entry.textureKey,
                    color: entry.identity.color,
                    texture: entry.identity.texture,
                  }))}
                />
              </defs>
              <Pie
                data={pieData}
                dataKey="value"
                nameKey="name"
                /* HER RING, OFF HER OWN MARKUP: `viewBox="0 0 100 100"` on a 96px box, with
                   `r="35"` and `stroke-width="19"` - outer 44,5 and inner 25,5 of a hundred, which
                   is 42,7 and 24,5 of 96. Ours was 72 and 42: a ring 144px across, two thirds
                   wider than the one it is a copy of, and the loudest thing on a sheet where it is
                   meant to sit quietly beside its list. A share is read off the list; nothing is
                   gained by drawing the ring bigger. */
                innerRadius={24}
                outerRadius={43}
                isAnimationActive={false}
                onClick={(entry) => {
                  const payload = extractPayloadObject(entry);
                  // The aggregate carries no `__source`, so extraction falls back to
                  // the slice itself — drilling into it would open a row that is not
                  // a transaction.
                  if (payload && !payload.__aggregate) onDrilldown?.(payload);
                }}
              >
                {pieData.map((entry) => (
                  <Cell
                    key={entry.name}
                    fill={categoryFill(
                      textureNamespace,
                      entry.textureKey,
                      entry.identity.color,
                      entry.identity.texture,
                    )}
                    stroke={entry.identity.color}
                    strokeWidth={entry.identity.texture === "solid" ? 0 : 0.75}
                  />
                ))}
              </Pie>
            </PieChart>
          </ResponsiveContainer>
        </div>

        {/* HER CAPTION UNDER THE LIST: what the percentages are shares OF. A column of shares
            with no denominator on the page is a column the reader cannot check. */}
        <figcaption className="report-chart-legend-wrap min-w-0">
          <div className="report-chart-legend-list">
            {legendRows.map((entry) => (
              <span key={entry.name} className="report-chart-legend-item">
                {/* Same categoryFill and the same stroke as the slice — a flat dot beside a
                  textured slice keys to the wrong wedge (design-system.md, defect 18). */}
                <CategorySwatch
                  idPrefix={`${textureNamespace}sw`}
                  id={entry.textureKey}
                  color={entry.identity.color}
                  texture={entry.identity.texture}
                  /* HER §12, WRITTEN OUT: "Legendablokjes dragen dezelfde textuur als het
                     vlak, en zijn 10px (bij 7px leest een arcering niet)." This was an 8px circle,
                     which is both the wrong shape and under the size at which the texture it
                     carries stops being visible at all. */
                  size={10}
                  radius={2}
                  stroke={entry.identity.texture === "solid" ? undefined : entry.identity.color}
                  className="report-chart-legend-dot"
                />
                {/* IT WRAPS, IT DOES NOT CUT (§26.5). A category name in this column stands
                    nowhere else on the sheet, so an ellipsis here is a promise the page cannot
                    keep — and the `title` that used to restore the rest was a mouse standing in
                    for a printer. The row gets taller instead. */}
                <span className="report-chart-legend-label">{entry.name}</span>
                {/* HER "IN DE LEGENDA: bedrag · percentage · allebei" (section 20) — and it is not a
                  decoration. Her section 25 refuses alternative text on a chart with the reason
                  that "de legenda draagt op papier al elke reeks met zijn waarde, en diezelfde
                  tekst is het bijschrift". A legend of bare names makes that sentence false, so
                  the amount is the DEFAULT rather than an option.

                  THE PERCENTAGE IS OF THE WHOLE, not of what is drawn: the stamp measured the
                  dataset before the row limit cut it, so a share stays a share of everything. */}
                {/* F9: A CATEGORY WITH NO FIGURE PRINTS HER MARK, NOT A ZERO. The ring gives it no
                    wedge, and F13's line under the block says what the mark means. */}
                {legendValue !== "none" && entry.value === null && (
                  /* F13: the mark is never in the figure face — `figureFace` is the one rule. */
                  <span
                    data-legend-value
                    className={cn("report-chart-legend-value", figureFace(NOT_MEASURED))}
                  >
                    {NOT_MEASURED}
                  </span>
                )}
                {legendValue !== "none" && entry.value !== null && (
                  /* R21, as on the bar labels above: 10.5 is caption size and never the serif;
                     `.report-chart-legend-value` sets the size, `tabular-nums` keeps the column. */
                  <span data-legend-value className="report-chart-legend-value tabular-nums">
                    {legendValue === "percent"
                      ? legendPercent((entry.value / legendDenominator) * 100)
                      : legendValue === "both"
                        ? `${formatCell(primaryMetric, entry.value)} \u00b7 ${legendPercent(
                            (entry.value / legendDenominator) * 100,
                          )}`
                        : formatCell(primaryMetric, entry.value)}
                  </span>
                )}
              </span>
            ))}
          </div>
          {legendValue !== "none" && legendDenominator > 1 ? (
            <p className="mt-[9px] text-[10.5px] leading-[1.45] text-text-muted">
              {tr(t, "reports.builderUi.paper.shareOfWhole", "Share of {total}", {
                total: formatCell(primaryMetric, legendDenominator),
              })}
            </p>
          ) : null}
        </figcaption>
      </figure>
    );
  }

  if (widget.type === "sankey") {
    const sourceKey = dimensionKeys[0] ?? "month";
    const targetKey = dimensionKeys[1] ?? "category";
    const metricKey = metricKeys[0] ?? "amount";
    const sankeyData = buildSankeyData(rows, sourceKey, targetKey, metricKey);
    const leftLegendItems = sankeyData.sourceLegend.slice(0, 5);
    const rightLegendItems = sankeyData.targetLegend.slice(0, 5);
    /* AGAINST THE WHOLE PICTURE, not against the list this legend was already cut from twice.
       These used to count `sourceLegend.length - 5`, and `sourceLegend` is itself capped at 8 —
       so "+N more" could never exceed +3 however many counterparties there were. One number now
       covers every name the legend does not show, whether it fell at 24, at 8 or at 5: a legend
       line means "more names not listed here", and how a name came to be missing is not a
       distinction the reader can act on. */
    const hiddenLeft = Math.max(0, sankeyData.sourceTotal - leftLegendItems.length);
    const hiddenRight = Math.max(0, sankeyData.targetTotal - rightLegendItems.length);
    const hiddenFlows = Math.max(0, sankeyData.flowsTotal - sankeyData.links.length);
    /* A NODE THAT IS A CATEGORY IS NAMED BY ITS ID (#1782). The nodes were keyed and printed by the
       stored name, English on every install, through the planner's names only — so `Groceries`
       stood on a Dutch flow. The rows carry the id beside each category end (`category_id` over
       months, `<end>_category_id` in a money flow), the node is keyed on it (`cellKey`), and the
       planner's own nodes keep their names. */
    const nodeNames = new Map([
      ...namedCells(rows, sourceKey, t, cellKey),
      ...namedCells(rows, targetKey, t, cellKey),
    ]);
    const nodeName = (label: string) => nodeNames.get(label) ?? localizeServerLabel(t, label);

    if (sankeyData.links.length === 0) {
      return <EmptyDatasetState reason={resolved?.empty_reason ?? null} />;
    }

    if (surface === "paper") {
      return (
        <PaperMoneyFlow
          t={t}
          cut={flowCut(resolved, rows)}
          {...buildPaperFlow({
            datasourceKey: widget.datasource?.key ?? "",
            rows,
            sankeyData,
            sourceKey,
            targetKey,
            t,
            name: nodeName,
            detail: widget.style?.flowDetail === "all" ? "all" : "main",
            merge: Number(widget.style?.flowMerge ?? 2),
          })}
          showValues={widget.style?.flowValues !== false}
        />
      );
    }

    return (
      <div className="report-chart-shell report-chart-shell-sankey flex h-full flex-col">
        <div className="report-sankey-layout grid min-h-0 flex-1 grid-cols-1 gap-2 md:grid-cols-[minmax(118px,188px)_1fr_minmax(118px,188px)]">
          <div className="report-sankey-side min-h-0">
            <p className="mb-1 label-micro">{formatDisplayLabel(sourceKey, t)}</p>
            <div className="space-y-1">
              {leftLegendItems.map((item) => (
                <div key={`${item.label}-${item.value}`} className="flex items-center gap-[7px]">
                  <span
                    /* THE SAME 10px SQUARE AS EVERY OTHER LEGEND ON THE SHEET (§12). This was
                       a 2px round dot — the third mark for one job on one page, and at that size
                       the texture channel her rule exists for cannot render at all. */
                    className="h-[10px] w-[10px] flex-shrink-0 rounded-[2px]"
                    style={{ backgroundColor: item.color, boxShadow: CATEGORY_MARK_HAIRLINE }}
                  />
                  <span className="min-w-0 flex-1 text-[10.5px] text-text-secondary">
                    {nodeName(item.label)}
                  </span>
                  <span className="tabular text-[10.5px] text-text-secondary">
                    {formatKpiAmount(item.value)}
                  </span>
                </div>
              ))}
              {hiddenLeft > 0 && (
                <p data-legend-omitted={hiddenLeft} className="text-[10.5px] text-text-muted">
                  {tr(t, "reports.builderUi.moreCount", "+{count} more", { count: hiddenLeft })}
                </p>
              )}
            </div>
          </div>

          <div className="min-h-0 min-w-0">
            <ResponsiveContainer width="100%" height="100%">
              <Sankey
                data={sankeyData}
                nodePadding={14}
                nodeWidth={10}
                iterations={32}
                margin={{ top: 8, right: 80, left: 24, bottom: 8 }}
                node={{
                  fill: C.accent,
                  stroke: "none",
                }}
                link={{
                  // Was CHART_COLORS[4] — an index past the end of a four-tone palette,
                  // so the stroke resolved to `undefined` and recharts drew its own
                  // default. The links are connective tissue, not series: a quiet
                  // neutral, deliberately not one of the categorical tones.
                  stroke: AXIS_TICK,
                  strokeOpacity: 0.42,
                }}
              ></Sankey>
            </ResponsiveContainer>
            {hiddenFlows > 0 && (
              /* A DROPPED FLOW IS A DIFFERENT FACT FROM A MISSING NAME, so it gets its own
                 sentence rather than being folded into the legend remainder: the bands that ARE
                 drawn understate the period, and a reader who adds them up gets a number that
                 does not reconcile. No `num` / `font-amount` here — check-caption-figures.mjs
                 gates that pairing at this size. */
              <p
                data-flows-omitted={hiddenFlows}
                className="mt-1 text-center text-[10.5px] text-text-muted"
              >
                {tr(
                  t,
                  "reports.builderUi.sankeyFlowsShown",
                  "Showing the {shown} largest flows of {total} — the bands above count only those.",
                  { shown: sankeyData.links.length, total: sankeyData.flowsTotal },
                )}
              </p>
            )}
          </div>

          <div className="report-sankey-side min-h-0">
            <p className="mb-1 label-micro">{formatDisplayLabel(targetKey, t)}</p>
            <div className="space-y-1">
              {rightLegendItems.map((item) => (
                <div key={`${item.label}-${item.value}`} className="flex items-center gap-[7px]">
                  <span
                    /* THE SAME 10px SQUARE AS EVERY OTHER LEGEND ON THE SHEET (§12). This was
                       a 2px round dot — the third mark for one job on one page, and at that size
                       the texture channel her rule exists for cannot render at all. */
                    className="h-[10px] w-[10px] flex-shrink-0 rounded-[2px]"
                    style={{ backgroundColor: item.color, boxShadow: CATEGORY_MARK_HAIRLINE }}
                  />
                  <span className="min-w-0 flex-1 text-[10.5px] text-text-secondary">
                    {nodeName(item.label)}
                  </span>
                  <span className="tabular text-[10.5px] text-text-secondary">
                    {formatKpiAmount(item.value)}
                  </span>
                </div>
              ))}
              {hiddenRight > 0 && (
                <p data-legend-omitted={hiddenRight} className="text-[10.5px] text-text-muted">
                  {tr(t, "reports.builderUi.moreCount", "+{count} more", { count: hiddenRight })}
                </p>
              )}
            </div>
          </div>
        </div>
      </div>
    );
  }

  if (widget.type === "scatter") {
    const xMetric = metricKeys[0];
    const yMetric = metricKeys[1] ?? metricKeys[0];
    // Both axes need a concrete metric key to index rows; without one we cannot plot a
    // real point, so render the placeholder rather than fabricate a (0, 0) coordinate.
    if (!xMetric || !yMetric) {
      return <EmptyDatasetState reason={resolved?.empty_reason ?? null} />;
    }
    const scatterLegendLeft = formatDisplayLabel(xMetric, t);
    const scatterLegendRight = formatDisplayLabel(yMetric, t);
    const scatterLegendLabel =
      scatterLegendLeft === scatterLegendRight
        ? scatterLegendLeft
        : `${scatterLegendLeft} / ${scatterLegendRight}`;
    // A WITHHELD VALUE IS NO POINT (#1719): `?? 0` drew it on zero, where the filter below could no
    // longer tell it apart, and a zero also switched the logarithmic axis off.
    const scatterData = rows
      .map((row) => ({
        x: toNumber(row[xMetric]) ?? Number.NaN,
        y: toNumber(row[yMetric]) ?? Number.NaN,
        label: String(row[xKey] ?? ""),
        __source: row,
      }))
      .filter((point) => Number.isFinite(point.x) && Number.isFinite(point.y));

    if (scatterData.length === 0) {
      return <EmptyDatasetState reason={resolved?.empty_reason ?? null} />;
    }

    /* HER b6 (`bouwerscherm vorm`) AND §12: "Assen worden benoemd, met eenheid; is een as
       logaritmisch, dan staat dat erbij." The value axis is logarithmic when every point allows
       it — a log scale has no zero and no negative — and both axes are named under the plot in
       her form: "Bedrag in € · logaritmisch" left, "Aantal transacties →" right; the caption says
       what one point is. Measured 14 September (status slices 2, 7, 8): linear axes, no names. */
    const logY = scatterData.every((point) => point.y > 0);
    const axisName = (metric: string): string => {
      const label = formatDisplayLabel(metric, t);
      const kind = columnKind(metric);
      if (kind === "money")
        return t("reports.builderUi.paper.axisInCurrency", {
          label,
          currency: currencyAffix().symbol,
        });
      if (kind === "ratio") return t("reports.builderUi.paper.axisInPercent", { label });
      return label;
    };
    const yAxisName = logY
      ? `${axisName(yMetric)} \u00b7 ${t("reports.builderUi.paper.axisLogarithmic")}`
      : axisName(yMetric);
    const scatterCaption = t("reports.builderUi.paper.scatterCaption", {
      count: scatterData.length,
      what: formatDisplayLabel(xKey, t).toLowerCase(),
    });

    return (
      <ChartFigure
        className="report-chart-shell report-chart-shell-scatter"
        legend={legendFor([yMetric])}
        formatValue={legendFigure}
        colorOf={legendColor}
      >
        <div className="min-h-0 flex-1">
          <ResponsiveContainer width="100%" height="100%">
            <ScatterChart
              /* ROOM FOR THE HALF OF THE LAST LABEL THAT HANGS OVER, the same 22 the three
                 cartesian charts take (her section 26.5). At 8 the value axis printed `1.500` as
                 `1.50C` - invisible until the axis became a value axis, because one point does
                 not reach an edge. */
              margin={{ top: 4, right: 22, left: 4, bottom: 14 }}
              onClick={(event) => {
                const payload = extractChartPayload(event, scatterData);
                if (payload) onDrilldown?.(payload);
              }}
            >
              <XAxis
                dataKey="x"
                name={xMetric}
                /* A VALUE AXIS, NOT A LIST. Recharts defaults to `type="category"`, so this spaced
                   twenty-five counterparties evenly and printed an amount under every one of them
                   — the points then say nothing about how they relate, which is the whole of what
                   a spreiding is drawn for. Her section 20 groups this block with the donut and the
                   radar: shapes that show composition, and a composition needs its own scale. */
                type="number"
                tick={<AxisAmountTick axis="x" fill={PAPER_AXIS_TICK} fontSize={10.5} />}
                tickLine={false}
                tickCount={3}
                tickFormatter={(value: number) => formatAxisLabel(Number(value))}
              />
              <YAxis
                dataKey="y"
                name={yMetric}
                /* Same reason as the x axis above: a value, not a category. */
                type="number"
                /* LOGARITHMIC WHEN IT CAN BE (her b6): recharts' log scale wants an open domain
                   and strictly positive values; `logY` is that condition, read off the points. */
                scale={logY ? "log" : "auto"}
                domain={logY ? ["auto", "auto"] : undefined}
                tick={<AxisAmountTick axis="y" fill={PAPER_AXIS_TICK} fontSize={10.5} />}
                tickLine={false}
                /* HER THREE, LIKE EVERY OTHER VALUE AXIS ON THE SHEET. Without it recharts drew
                   five (0 - 8 - 16 - 24 - 32) beside an area chart drawing three, in the same row
                   of the same page: one block type, two ladders, and nothing on the page to say
                   why. The figure itself is in the ledger underneath either way. */
                tickCount={3}
                width={48}
                tickFormatter={(value: number) => formatAxisLabel(Number(value))}
              />
              <Scatter
                name={scatterLegendLabel}
                data={scatterData}
                fill={metricColor(yMetric)}
                isAnimationActive={false}
              />
            </ScatterChart>
          </ResponsiveContainer>
        </div>
        <div
          data-scatter-axes
          className="mt-[9px] flex justify-between gap-[10px] text-[10.5px] text-text-secondary"
        >
          <span data-scatter-axis="y">{yAxisName}</span>
          <span data-scatter-axis="x">{axisName(xMetric)} →</span>
        </div>
        <p data-scatter-caption className="mt-[6px] text-[10.5px] text-text-muted">
          {scatterCaption}
        </p>
      </ChartFigure>
    );
  }

  if (widget.type === "radar") {
    const radarMetricKeys = metricKeys.slice(0, 3);
    return (
      <ChartFigure
        className="report-chart-shell report-chart-shell-radar"
        legend={legendFor(radarMetricKeys)}
        formatValue={legendFigure}
        colorOf={legendColor}
      >
        <div className="min-h-0 flex-1">
          <ResponsiveContainer width="100%" height="100%">
            <RadarChart
              data={rows}
              onClick={(event) => {
                const payload = extractChartPayload(event, rows);
                if (payload) onDrilldown?.(payload);
              }}
            >
              <PolarGrid stroke={GRID_STROKE} />
              <PolarAngleAxis
                dataKey={xKey}
                tick={{ fill: PAPER_AXIS_TICK, fontSize: 10.5 }}
                tickLine={false}
                tickFormatter={(value: string) => axisTickLabel(tickName(value))}
              />
              {radarMetricKeys.map((metric) => (
                <Radar
                  key={metric}
                  name={formatDisplayLabel(metric, t)}
                  dataKey={metric}
                  stroke={metricColor(metric, radarMetricKeys)}
                  fill={metricColor(metric, radarMetricKeys)}
                  fillOpacity={0.2}
                  isAnimationActive={false}
                />
              ))}
            </RadarChart>
          </ResponsiveContainer>
        </div>
      </ChartFigure>
    );
  }

  // bar renders one <Bar> per metric with no shared stackId → Recharts clusters
  // them (grouped bars). Allow up to 4 like line/area; only stacked_bar stacks.
  const drawnMetrics = metricKeys.slice(0, 4);
  /* HER `NETTO` CLOSES THE COLUMN INSTEAD OF STANDING IN IT. Her `Inkomsten vs uitgaven` draws two
     bars and lists three lines under them, the third bold — because a net that is both drawn and
     listed is the same figure twice, and this file's own note two lines down already says a chart
     whose every bar carries its figure is a table drawn the hard way. So where a series is the
     difference of the others, it leaves the drawing and closes the ledger. Only `net`, and only
     when there is something for it to be the difference OF. */
  const closes = drawnMetrics.length > 1 && drawnMetrics.includes("net");
  const chartMetrics = closes ? drawnMetrics.filter((key) => key !== "net") : drawnMetrics;
  const netSeries = closes ? legendFor(["net"])[0] : null;
  /* HER TWO CHART FIELDS (section 20). Both default to the quieter reading: an axis that starts at
     zero, and no numbers on the bars — a chart whose every bar carries its figure is a table drawn
     the hard way, and her own reason for offering it is the reverse case, a chart a reader has to
     be able to check without one. */
  const axisFromZero = String(widget.style?.axisZero ?? "zero") !== "auto";
  const barValues = Boolean(widget.style?.barValues);
  /* DOM-safe and unique per widget: several charts stand on one page and an SVG pattern id is
     global to the document. */
  const barTextures = `report-bar-${widget.id}`;
  /* HER RULE 70 (#1269, her answer of 21 September 2026): "Is de x-as een datum, dan is de vorm
     een lijn. Een staaf claimt een vak; een datum is een punt." The form is read off the type AND
     the axis (`loose-date-axis.ts`): the two bar forms draw as a line on a loose date and are bars
     again the moment the reader groups by week or month. Nothing is said and nothing is greyed —
     "de keuze is er simpelweg niet" — and a report saved as a bar on a date axis prints the same
     way without a migration.

     AND A DATE IS A DATE. On that axis the line stands on time — a point placed by its timestamp,
     so five empty days are five days wide — and `withMeasuredGaps` breaks the line over a hole
     instead of drawing across it, which is her "een gat is een gat" and the reason the line is
     the right form. The ledger, the legend and the stamped totals keep reading `rows`: a filler
     row is not a figure. On a bucket axis nothing changes. */
  const form = drawnForm(widget.type, xKey);
  const onTime = isLooseDateAxis(xKey);
  const drawn = onTime
    ? withMeasuredGaps(
        rows.filter((row): row is DatasetRow & { date: string } => typeof row.date === "string"),
      )
    : rows;
  const timeAxis = onTime
    ? ({
        type: "number",
        scale: "time",
        domain: ["dataMin", "dataMax"],
        interval: "preserveStartEnd",
      } as const)
    : {};

  return (
    <ChartFigure
      className="report-chart-shell report-chart-shell-generic"
      legend={legendFor(chartMetrics)}
      formatValue={legendFigure}
      colorOf={legendColor}
      textureOf={(key) => metricTexture(key, chartMetrics)}
      texturePrefix={barTextures}
      total={
        netSeries ? { label: netSeries.label, value: legendFigure("net", netSeries.value) } : null
      }
    >
      <div className="min-h-0 flex-1">
        <ResponsiveContainer width="100%" height="100%">
          {form === "area" ? (
            <AreaChart
              data={drawn}
              /* ROOM FOR THE HALF OF THE LAST LABEL THAT HANGS OVER (her section 26.5). A tick
                 is centred on its point and the last point sits on the plot's right edge, so with
                 the default 5px margin the final date is cut mid-year: measured on :3010, the
                 net-worth block ends at x=1028 and `2026-08` runs to 1030. A 10,5px date label is
                 ~42px wide, so 22 is exactly the overhang. The value axis keeps its own width. */
              margin={{ top: 4, right: 22, left: 0, bottom: 0 }}
              onClick={(event) => {
                const payload = extractChartPayload(event, drawn);
                if (payload) onDrilldown?.(payload);
              }}
            >
              <XAxis
                /* A DATE IS A DATE (rule 70): on a loose date the axis is time and a point stands
                   where its day is; the tick is still spelled by `axisTickLabel`, off the day the
                   timestamp names, so a day prints here as it does under every other chart. */
                dataKey={onTime ? "ts" : xKey}
                {...timeAxis}
                /* NOTHING TO LABEL WITH ONE CATEGORY. Her `Inkomsten vs uitgaven` covers one month
                   and draws no x label: the single word under the bars would repeat the block title
                   it stands under. The axis LINE stays — it is what the bars sit on. */
                tick={rows.length > 1 ? { fill: PAPER_AXIS_TICK, fontSize: 10.5 } : false}
                tickLine={false}
                tickFormatter={(value: string | number) =>
                  axisTickLabel(onTime ? toIsoDate(new Date(Number(value))) : tickName(value))
                }
              />
              <YAxis
                tick={<AxisAmountTick axis="y" fill={PAPER_AXIS_TICK} fontSize={10.5} />}
                tickLine={false}
                /* HER THREE, AND THE DOMAIN FOLLOWS FROM THEM. Recharts rounds the top outward until
                   it can fit `tickCount` nice values, so five ticks over a 4.520 bar produced a
                   6.000 ceiling and a third of an empty plot. Three give her `0 / 2.500 / 5.000`,
                   and the legend below carries every figure exactly anyway. */
                tickCount={3}
                /* WIDE ENOUGH FOR ITS OWN LABEL (her section 26.5). At 40 the axis cut the first
                   digit off `300,0K` and `150,0K` — measured on the net-worth chart on page 3 —
                   because recharts clips tick text to this box and six glyphs at 10,5px come to
                   40px exactly. 48 holds the longest label these datasources produce. */
                width={48}
                /* HER "WAARDEAS: vanaf nul · automatisch" (section 20), and the pair is the whole
                   of what she allows: "handmatig asbereik" is on her list of things deliberately
                   NOT in the panel, because "een afgesneden as maakt van 3% een verdubbeling, en
                   op papier valt dat niet te controleren". From zero is the default; the reader
                   may let the axis find its own range, and never set one. */
                domain={axisFromZero ? [0, "auto"] : ["auto", "auto"]}
                tickFormatter={(value: number) => formatAxisLabel(Number(value))}
              />
              {chartMetrics.map((metric) => (
                <Area
                  key={metric}
                  type="monotone"
                  dataKey={metric}
                  name={formatDisplayLabel(metric, t)}
                  stroke={metricColor(metric, chartMetrics)}
                  fill={metricColor(metric, chartMetrics)}
                  fillOpacity={0.25}
                  isAnimationActive={false}
                />
              ))}
            </AreaChart>
          ) : form === "line" ? (
            <LineChart
              data={drawn}
              /* ROOM FOR THE HALF OF THE LAST LABEL THAT HANGS OVER (her section 26.5). A tick
                 is centred on its point and the last point sits on the plot's right edge, so with
                 the default 5px margin the final date is cut mid-year: measured on :3010, the
                 net-worth block ends at x=1028 and `2026-08` runs to 1030. A 10,5px date label is
                 ~42px wide, so 22 is exactly the overhang. The value axis keeps its own width. */
              margin={{ top: 4, right: 22, left: 0, bottom: 0 }}
              onClick={(event) => {
                const payload = extractChartPayload(event, drawn);
                if (payload) onDrilldown?.(payload);
              }}
            >
              <XAxis
                /* A DATE IS A DATE (rule 70): on a loose date the axis is time and a point stands
                   where its day is; the tick is still spelled by `axisTickLabel`, off the day the
                   timestamp names, so a day prints here as it does under every other chart. */
                dataKey={onTime ? "ts" : xKey}
                {...timeAxis}
                /* NOTHING TO LABEL WITH ONE CATEGORY. Her `Inkomsten vs uitgaven` covers one month
                   and draws no x label: the single word under the bars would repeat the block title
                   it stands under. The axis LINE stays — it is what the bars sit on. */
                tick={rows.length > 1 ? { fill: PAPER_AXIS_TICK, fontSize: 10.5 } : false}
                tickLine={false}
                tickFormatter={(value: string | number) =>
                  axisTickLabel(onTime ? toIsoDate(new Date(Number(value))) : tickName(value))
                }
              />
              <YAxis
                tick={<AxisAmountTick axis="y" fill={PAPER_AXIS_TICK} fontSize={10.5} />}
                tickLine={false}
                /* HER THREE, AND THE DOMAIN FOLLOWS FROM THEM. Recharts rounds the top outward until
                   it can fit `tickCount` nice values, so five ticks over a 4.520 bar produced a
                   6.000 ceiling and a third of an empty plot. Three give her `0 / 2.500 / 5.000`,
                   and the legend below carries every figure exactly anyway. */
                tickCount={3}
                /* WIDE ENOUGH FOR ITS OWN LABEL (her section 26.5). At 40 the axis cut the first
                   digit off `300,0K` and `150,0K` — measured on the net-worth chart on page 3 —
                   because recharts clips tick text to this box and six glyphs at 10,5px come to
                   40px exactly. 48 holds the longest label these datasources produce. */
                width={48}
                /* HER "WAARDEAS: vanaf nul · automatisch" (section 20), and the pair is the whole
                   of what she allows: "handmatig asbereik" is on her list of things deliberately
                   NOT in the panel, because "een afgesneden as maakt van 3% een verdubbeling, en
                   op papier valt dat niet te controleren". From zero is the default; the reader
                   may let the axis find its own range, and never set one. */
                domain={axisFromZero ? [0, "auto"] : ["auto", "auto"]}
                tickFormatter={(value: number) => formatAxisLabel(Number(value))}
              />
              {chartMetrics.map((metric) => (
                <Line
                  key={metric}
                  type="monotone"
                  dataKey={metric}
                  name={formatDisplayLabel(metric, t)}
                  stroke={metricColor(metric, chartMetrics)}
                  strokeWidth={2.2}
                  dot={false}
                  isAnimationActive={false}
                />
              ))}
            </LineChart>
          ) : (
            <BarChart
              data={rows}
              /* ROOM FOR THE HALF OF THE LAST LABEL THAT HANGS OVER (her section 26.5). A tick
                 is centred on its point and the last point sits on the plot's right edge, so with
                 the default 5px margin the final date is cut mid-year: measured on :3010, the
                 net-worth block ends at x=1028 and `2026-08` runs to 1030. A 10,5px date label is
                 ~42px wide, so 22 is exactly the overhang. The value axis keeps its own width. */
              margin={{ top: 4, right: 22, left: 0, bottom: 0 }}
              onClick={(event) => {
                const payload = extractChartPayload(event, rows);
                if (payload) onDrilldown?.(payload);
              }}
            >
              <defs>
                <CategoryTextureDefs
                  idPrefix={barTextures}
                  entries={chartMetrics.map((metric) => ({
                    id: metric,
                    color: metricColor(metric, chartMetrics),
                    texture: metricTexture(metric, chartMetrics),
                  }))}
                />
              </defs>
              <XAxis
                dataKey={xKey}
                /* NOTHING TO LABEL WITH ONE CATEGORY. Her `Inkomsten vs uitgaven` covers one month
                   and draws no x label: the single word under the bars would repeat the block title
                   it stands under. The axis LINE stays — it is what the bars sit on. */
                tick={rows.length > 1 ? { fill: PAPER_AXIS_TICK, fontSize: 10.5 } : false}
                tickLine={false}
                tickFormatter={(value: string) => axisTickLabel(tickName(value))}
              />
              <YAxis
                tick={<AxisAmountTick axis="y" fill={PAPER_AXIS_TICK} fontSize={10.5} />}
                tickLine={false}
                /* HER THREE, AND THE DOMAIN FOLLOWS FROM THEM. Recharts rounds the top outward until
                   it can fit `tickCount` nice values, so five ticks over a 4.520 bar produced a
                   6.000 ceiling and a third of an empty plot. Three give her `0 / 2.500 / 5.000`,
                   and the legend below carries every figure exactly anyway. */
                tickCount={3}
                /* WIDE ENOUGH FOR ITS OWN LABEL (her section 26.5). At 40 the axis cut the first
                   digit off `300,0K` and `150,0K` — measured on the net-worth chart on page 3 —
                   because recharts clips tick text to this box and six glyphs at 10,5px come to
                   40px exactly. 48 holds the longest label these datasources produce. */
                width={48}
                /* HER "WAARDEAS: vanaf nul · automatisch" (section 20), and the pair is the whole
                   of what she allows: "handmatig asbereik" is on her list of things deliberately
                   NOT in the panel, because "een afgesneden as maakt van 3% een verdubbeling, en
                   op papier valt dat niet te controleren". From zero is the default; the reader
                   may let the axis find its own range, and never set one. */
                domain={axisFromZero ? [0, "auto"] : ["auto", "auto"]}
                tickFormatter={(value: number) => formatAxisLabel(Number(value))}
              />
              {chartMetrics.map((metric) => (
                <Bar
                  key={metric}
                  dataKey={metric}
                  name={formatDisplayLabel(metric, t)}
                  stackId={widget.type === "stacked_bar" ? "stack" : undefined}
                  /* HER SECOND CHANNEL (§12), ON THE CHART THAT DEMONSTRATES IT. Her own
                     `Inkomsten vs uitgaven` draws the income bar flat and the expense bar hatched
                     at -45deg, because "zwart-wit is de toets en niet de uitzondering": a mono
                     print of two coloured fills is two identical grey rectangles. Ours drew the
                     fills and left the channel empty. */
                  fill={categoryFill(
                    barTextures,
                    metric,
                    metricColor(metric, chartMetrics),
                    metricTexture(metric, chartMetrics),
                  )}
                  /* HER BAR IS 34px. Recharts divides the plot between the categories, so one
                     month of two series made two hundred-pixel slabs — a picture whose subject is
                     its own ink. */
                  maxBarSize={34}
                  radius={[3, 3, 0, 0]}
                  isAnimationActive={false}
                >
                  {/* HER "WAARDEN BIJ DE STAVEN". Through `formatCell`, like every other figure on
                      the sheet, so the label on a bar and the cell in a table of the same column
                      cannot disagree about currency, sign or decimals. */}
                  {barValues && (
                    <LabelList
                      dataKey={metric}
                      position="top"
                      /* R21: AT 9 AND 10.5 IT IS ALWAYS BODY TYPE. The serif is for a figure that
                         stands alone; a label riding a bar at 10.5 is caption size, and A19's one
                         exception is the ledger's legend, not this. Tabular, so the labels keep
                         one width along the row. */
                      className="tabular-nums"
                      fontSize={10.5}
                      fill={PAPER_AXIS_TICK}
                      /* NOT A NUMBER IS NOT A ZERO (rule 26, #788). `Number(value) || 0` stood
                         here, so a value the datasource could not measure would have carried the
                         most confident figure on the sheet. `toNumber` is the table cell's own
                         reading of a row value; the em-dash is the mark its F13 line explains. */
                      formatter={(value) => {
                        const numeric = toNumber(value);
                        return numeric === null ? NOT_MEASURED : formatCell(metric, numeric);
                      }}
                    />
                  )}
                </Bar>
              ))}
            </BarChart>
          )}
        </ResponsiveContainer>
      </div>
    </ChartFigure>
  );
};

/* The exported name stays the same, so every caller and every test is untouched: the canvas, the
   printed document, the gallery row and the four tests that mount it directly. */
export const GeneratedWidgetVisualization = memo(GeneratedWidgetVisualizationInner);

/**
 * The report print-document subtree: the `#report-builder-print-target` root and its
 * cover / intro / widgets / appendix sections. Purely prop-driven so it can be mounted
 * by the live preview (RenderPreviewPane) and a headless render page alike — it uses no
 * studio hooks, only `useT()` for i18n. The rendered DOM (elements, classes, data-attrs
 * and order) is byte-identical to what the on-demand PDF export scrapes; do not change it.
 */
export function ReportPrintDocument({
  config,
  resolvedWidgets,
  templateName,
  templateDescription,
  fromDate,
  toDate,
  generatedAt,
  fxEstimateCurrencies,
  warningsByWidgetId,
  onDrilldown,
  children,
}: {
  config: ReportTemplateConfig;
  resolvedWidgets: ReportResolvedWidget[];
  templateName: string;
  templateDescription: string;
  fromDate: string;
  toDate: string;
  generatedAt: string | null;
  /** Held currencies no rate converts (#166). Non-empty means every figure in this document
   *  that holds one is withheld, never estimated 1:1, which the PDF footer states once. */
  fxEstimateCurrencies?: string[];
  /** The planner's reason per refused block (`warningsByWidget`), drawn where the chart would be
   *  (#788 rule 65). The mailed route hands it over; the studio's canvas draws its own. */
  warningsByWidgetId?: ReadonlyMap<string, string>;
  onDrilldown?: (widget: ReportTemplateWidget, row: DatasetRow) => void;
  children?: ReactNode;
}) {
  const t = useT();

  const widgetMap = new Map(resolvedWidgets.map((widget) => [widget.widget_id, widget]));

  const widgetSummaries = config.widgets.map((widget) => {
    const resolved = widgetMap.get(widget.id);
    /* A REFUSED BLOCK CONTRIBUTES NOTHING. These summaries feed the cover's strongest-signal line
       and the appendix, both of which read the dataset directly — so refusing to DRAW a stale
       widget while still summing it would keep the wrong figure on the page, one section further
       on, which is the harder place to notice it. */
    const stale = widgetAnswerState(widget, resolved, { fromDate, toDate }) === "stale";
    const answered = stale ? [] : getResolvedDataset(resolved);
    const metricKeys = detectMetricKeys(widget, answered);
    /* AND FOR THE OTHER REFUSAL TOO. The block above will not draw a dataset that carries none of
       the metrics it asked for — and the appendix reads the dataset DIRECTLY, so without this it
       printed those very columns in full, one section further on, under the refused block's own
       title. Measured: a widget asked for `net` against a dataset of income and expense refused
       correctly and the appendix then listed "Month · Income · Expense · 4.820,00 · 3.110,00".
       One rule, both readers. */
    const rows =
      (widget.datasource?.metrics ?? []).length > 0 && metricKeys.length === 0 ? [] : answered;
    const primaryMetric = metricKeys[0] ?? null;
    const primaryTotal = primaryMetric ? wholeDatasetValue(resolved, rows, primaryMetric) : null;
    return {
      widget,
      rows,
      /* THE ROWS THE DATASOURCE HELD, not the rows this page was handed (rule 45, #788). The line
         under each entry called the delivered count the population — "500 rows" over a datasource
         of 2,617 — and the only cut it named was its own. */
      population: appendixPopulation(resolved, rows),
      primaryMetric,
      primaryTotal,
      columns: summarizeColumns(widget, rows),
    };
  });

  return (
    <div
      id="report-builder-print-target"
      data-report-template={templateName}
      data-report-from={fromDate}
      data-report-to={toDate}
      data-report-generated-at={generatedAt ?? ""}
      data-report-fx-estimate={(fxEstimateCurrencies ?? []).join(",")}
      // PDF cover/TOC chrome labels, localized via the active i18n locale. The headless
      // finisher (report-pdf-finish.ts) scrapes these so the injected cover + TOC + running
      // footer ("<Page> N / M") match the report's language — one source of truth for both
      // PDF paths.
      data-pdf-label-contents={tr(t, "reports.builderUi.pdfContents", "Contents")}
      data-pdf-label-page={tr(t, "reports.builderUi.pdfPageLabel", "Page")}
      data-pdf-label-generated={tr(t, "reports.builderUi.generatedAt", "Generated")}
      data-pdf-label-fx-estimate={t("currency.fallbackRate")}
      style={{ width: RENDER_WIDTH, maxWidth: "100%", marginInline: "auto" }}
      className="report-builder-preview rounded-card bg-bg-surface p-5 space-y-4"
    >
      <section className="report-page-cover">
        <div className="report-print-header report-cover-stack rounded-card bg-bg-surface px-4 py-3">
          {/* NO EYEBROW, NO `PERIOD` LABEL AND NO `SIMULATION` LABEL — her question 3 of
              10 September 2026, and she corrected the question while answering it: "Het vel toont
              ze niet, want het zijn geen labels — het zijn velden."

              THE SHEET SHOWS WHAT THE PDF PRINTS. `buildCoverHtml` draws the wordmark, the title,
              the subtitle, a rule and the period — and no labels at all,
              because her `ANTWOORD-voorblad.md` took them off: "een omslag die de inhoud napraat,
              voegt niets toe". Three labels here were three lines the reader never receives, and
              putting them in capitals (her question 16) made that tidier without fixing it.

              THE EXPORTER LOSES NOTHING, measured before they went: `report-pdf-finish.ts` read
              `.report-cover-kicker` into `meta.eyebrow` and `.report-cover-period-label` into
              `meta.periodLabel`, and neither field was referenced anywhere. The VALUE selectors
              stay — `.report-cover-period` builds the cover's period line and
              `.report-cover-domain` builds the footer.

              (The eyebrow itself has a history worth keeping: it used to render
              `reports.builderUi.coverKicker`, whose value is the FIRST built-in template's name in
              all 22 locales, so every report carried another report's name three lines above its
              own — untrue on thirteen of the fourteen, #648.) */}
          <h3 className="report-cover-title text-lg font-semibold text-text-primary">
            {templateName || tr(t, "reports.builderUi.coverKicker", "Household cash flow")}
          </h3>
          {/* No fallback: the old one was the FIRST template's description, so an unnamed report
              borrowed a sentence about someone else's. Nothing is the honest empty (#648). */}
          {templateDescription ? (
            <p className="report-cover-subtitle text-xs text-text-secondary">
              {templateDescription}
            </p>
          ) : null}
          {/* The `Period` label went with the other two; the date range under it stays, and it
              is what `report-pdf-finish.ts` builds the cover's one period line from. */}
          {/* Through the shared date formatter, so the cover reads "1 januari 2026" and not
              "2026-01-01". These are `YYYY-MM-DD` strings straight off the picker; nothing sat
              between them and the page (#648). */}
          <p className="report-cover-period text-xs text-text-secondary">
            {coverDate(fromDate)} {tr(t, "reports.builderUi.rangeTo", "to")} {coverDate(toDate)}
          </p>
          {/* THE ACCOUNTS LINE STANDS IN THE PAGE-1 HEAD (the owner's decision, 2 September).
              Her own ruling had already emptied this sheet of exactly that species — "bron, omvang
              en valuta horen niet op het voorblad … een omslag die de inhoud napraat, voegt niets
              toe" — and her §23 gives the claim its place among the report's other conditions,
              under the period, where a reader looking for what the numbers cover is already
              reading.

              IT HAD TO MOVE ON BOTH SURFACES OR NEITHER. The canvas drew it in the head from
              e0795429; leaving it here printed one claim twice, once per surface, which is the
              divergence "wat je op het canvas ziet, is wat er in het bestand komt" forbids. */}
          <p className="report-cover-domain text-[11.5px] text-text-muted">{REPORT_DOMAIN}</p>
        </div>
      </section>

      <section className="report-page-intro space-y-4">
        {/* THE META STRIP IS GONE (her paper spec). Coverage, largest section and strongest
            signal are things the BUILDER knows: how full the document is, which section has the
            most rows, which figure is biggest. A reader holding a printed household report has no
            use for any of them, and they cost the whole top of page two — where the content
            should start. */}
      </section>

      <section className="report-page-widgets">
        <div className="report-document-flow flex flex-col gap-5">
          {printRows(config).map((row) => (
            <div
              key={`row-${row.y}`}
              /* THE ROW IS THE THING THE PAPER KEEPS. `config.layout` used to reach this document
                 for its ORDER and nothing else — one `.map` into a single column — so the three
                 run-rate figures the year template puts side by side printed as three full-width
                 cards, three deep, with 40% of the page empty under them. Measured across the
                 fourteen shipped reports: 74 of their 82 blocks share a row with another, and the
                 paper was drawing 82 stacked blocks where 41 rows were designed.

                 GROUPED ON `y`, WHICH IS ALREADY IN THE FILE. The builder's own packer writes x
                 and y from the order and the widths on every mutation, and both are persisted and
                 validated on both sides of the wire — so the paper reads the arrangement rather
                 than deriving it a second time and eventually disagreeing. */
              data-print-row={row.y}
              /* THE ROW IS WHAT MAY NOT BE SPLIT, not the block: half of a two-block row on one
                 page and half on the next reads as two unrelated cards. The stylesheet lets a row
                 holding a table break anyway, for the reason it always has — a table split at a
                 row is what a table is for. */
              className="report-print-row flex items-stretch gap-5 break-inside-avoid"
            >
              {row.items.map(({ widget, w }) => {
                const resolved = widgetMap.get(widget.id);
                /* WHAT THIS BLOCK COVERS, when the head does not say it. Only off a block that
                   ANSWERS: a stale payload's rows describe some other question, and a period read
                   off them would date the block to a window it is not showing. */
                const covered =
                  widgetAnswerState(widget, resolved, { fromDate, toDate }) === "answers"
                    ? datasetSpan(resolved?.dataset ?? [])
                    : null;
                /* NOT ON A SPARKLINE: its window deviates by design (§30) and the block prints
                   that range itself, under the line. Beside the title it would stand twice. */
                const ownSpan =
                  widget.type !== "sparkline" && spanDeviates(covered, { fromDate, toDate })
                    ? covered
                    : null;
                return (
                  <article
                    key={widget.id}
                    /* THE WIDTH AS A SHARE OF TWELVE, the same fraction the canvas hands to
                       `grid-column: span`. `flexBasis` with `minWidth: 0` rather than a Tailwind
                       class, because the value is data: twelve possible widths would be twelve
                       classes the compiler cannot see. */
                    style={{ flexBasis: `${(w / 12) * 100}%`, minWidth: 0 }}
                    /* The id is on the element so the two representations can be COMPARED. The
                     canvas has carried one since #689; without one here, "the hidden export
                     source and the visible canvas draw the same config" is not a question the
                     DOM can answer (#694). */
                    data-widget-id={widget.id}
                    /* The type is on the element so the print stylesheet can let a TABLE fragment
                     while a chart stays whole. A chart split down the middle is unreadable; a
                     table split at a row is what a table is for — and the repeating header only
                     ever renders if the widget around it is allowed to break. */
                    data-widget-type={widget.type}
                    className="report-print-widget break-inside-avoid"
                  >
                    <header className="mb-3 flex items-baseline justify-between gap-3 border-b border-border-soft pb-2.5">
                      {/* NO NUMBER AND NO TYPE LABEL. A section heading names what the section is
                        about; "01" says where it sits in the builder's list and "Donut" says how
                        the picture was drawn. The contents list keeps its numbering, because
                        numbering entries is what a contents list is for. */}
                      <h4 className="flex min-w-0 flex-wrap items-baseline gap-x-2 gap-y-0.5 text-[17px] font-semibold text-text-primary">
                        {/* NOT TRUNCATED (§26.5). Her one exception is the running head, because
                            page 1 carries the title complete; a block's own title stands once. */}
                        <span>{paperWidgetTitle(widget, t)}</span>
                        {/* THE BLOCK'S OWN PERIOD, ON PAPER — her `ANTWOORD-blok-eigen-periode.md`
                            in as many words: "Op papier zichtbaar, ook in zwart-wit. Geen kleur,
                            geen pictogram: gewoon de periode uitgeschreven." And beside the title
                            rather than under the picture, because "daar komt de lezer pas na het
                            lezen van de vorm".

                            The canvas has carried this since the ruling was read; the sheet had
                            not — and the sheet is the surface her sentence is about, because the
                            head that promises one month is the printed one. */}
                        {ownSpan ? (
                          <span
                            data-block-span
                            className="flex-none whitespace-nowrap text-[10.5px] font-normal text-text-muted"
                          >
                            {spanLabel(ownSpan, t)}
                          </span>
                        ) : null}
                        {/* WHAT THIS BLOCK COUNTED — her A8, last sentence (4 September): "kent
                            een route geen vellen, dan is het blok het vel". This document is one
                            flowing column and the browser decides where the pages break, so at
                            render time there is no sheet to be the unit of her per-sheet rule.
                            Every block therefore carries its own word: her rule with the sheet
                            shrunk to a block, not an exception to it.

                            THE GAP THIS CLOSES: the mailed PDF of a recurring report carried NO
                            scope word at all while the canvas and the saved PDF carried them per
                            sheet — and her §24 is that a mailed PDF may not say less than a kept
                            one. When this route gets the builder's pagination (`OPENSTAAND.md`
                            §12) the A8 sentence falls away and `carriesScopeWord` applies here
                            exactly as it does on the canvas.

                            A NOTE CARRIES `Geschreven` and stands outside the inheritance rule:
                            it reads nothing, so it has no scope to inherit or to pass on. A stale
                            block carries nothing, because its rows answer some other question. */}
                        {/* The stamp moves whole to its own line when it does not fit beside the
                            title, and wraps there — it never widens the block (her answer of
                            24 September). */}
                        <span className="min-w-0 max-w-full">
                          {widget.type === "note" ? (
                            <ScopeChip written className="font-normal" />
                          ) : widgetAnswerState(widget, resolved, { fromDate, toDate }) !==
                            "stale" ? (
                            <ScopeChip
                              scope={resolved?.question?.scope}
                              leftOut={resolved?.question?.left_out}
                              className="font-normal"
                            />
                          ) : null}
                        </span>
                      </h4>
                    </header>
                    {/* HER §26.3, ON PAPER. The reader of a print cannot click through to find out
                        that the line under a two-year head only starts in March. */}
                    {dataFromSentence(resolved, t) ? (
                      <p data-data-from className="-mt-1.5 mb-2 text-[10.5px] text-text-muted">
                        {dataFromSentence(resolved, t)}
                      </p>
                    ) : null}
                    {/* And what the block could not measure (#2008), as the canvas says it. */}
                    {widgetAnswerState(widget, resolved, { fromDate, toDate }) !== "stale"
                      ? blockCaveats(resolved, t).map((sentence) => (
                          <p
                            key={sentence}
                            data-block-caveat
                            className="-mt-1.5 mb-2 text-[10.5px] text-text-muted"
                          >
                            {sentence}
                          </p>
                        ))
                      : null}
                    <div
                      className={cn(
                        "report-visual-zone w-full min-w-0",
                        ["kpi", "custom_kpi", "table", "statement"].includes(widget.type)
                          ? "min-h-[80px]"
                          : "h-[300px]",
                      )}
                    >
                      <GeneratedWidgetVisualization
                        widget={widget}
                        resolved={resolved}
                        period={{ fromDate, toDate }}
                        surface="paper"
                        warning={warningsByWidgetId?.get(widget.id)}
                        /* The dataset says whether its figures can be clicked, and the renderer
                         does not decide a second time. It used to hand the handler to every
                         widget and let whichever branch happened to use it be the gate, so five
                         shipped preset widgets offered a click the endpoint answers with a 422.
                         An unstamped payload — an archived run — is simply not clickable, which
                         is the honest answer for a frozen document. */
                        onDrilldown={
                          resolved?.drilldown_supported
                            ? (row) => {
                                onDrilldown?.(widget, row);
                              }
                            : undefined
                        }
                      />
                    </div>
                    {/* HER §26.1 ON A STATEMENT. The flow says it beside the branch it draws; a
                        statement has no branch to point at, and the reader is left with a total
                        that does not match what left the account. */}
                    {owesTransferFootnote(widget) && (
                      <p
                        data-transfer-note
                        className="mt-1.5 text-[10.5px] leading-[1.45] text-text-muted"
                      >
                        {tr(
                          t,
                          "reports.builderUi.paper.transferFootnote",
                          "Transfers between your own accounts do not count as spending.",
                        )}
                      </p>
                    )}
                    {/* HER §26.2, AND ONLY WHEN IT IS TRUE. `roundingGap` returns null unless the
                        block draws every row of its own dataset and the gap is the size a rounding
                        gap can be — because the same sentence under a table whose rows were CUT
                        would reassure a reader about the one difference they should distrust. */}
                    {(() => {
                      const gap = roundingGap(
                        resolved,
                        (resolved?.dataset ?? []) as Array<Record<string, unknown>>,
                        widget.datasource?.metrics?.[0],
                      );
                      if (!gap) return null;
                      return (
                        <p
                          data-rounding-note
                          className="mt-1.5 text-[10.5px] leading-[1.45] text-text-muted"
                        >
                          {tr(
                            t,
                            "reports.builderUi.paper.roundingNote",
                            "The parts are rounded and add up to {shown}; the difference of {difference} is rounding.",
                            /* BOTH FIGURES SIGNED, and `check-amount-sign` is why: an absolute
                               value with no glyph beside it is the one shape R11 forbids outright,
                               because polarity has no other channel. Her sentence reads "het
                               verschil van € 0,01" and that is what a positive difference still
                               prints; a negative one — the parts adding up to MORE than the total —
                               now says so.

                               THE COMMENT SITS HERE rather than between the two keys, and that is
                               not tidiness: `check-amount-tabular` discharges an amount that lands
                               inside a translated sentence by reading a window around the call, and
                               six lines of prose between `shown` and `difference` pushed the second
                               one out of it. One of two amounts in one sentence discharged and the
                               other was reported. */
                            {
                              shown: formatEur(gap.shown, "exact"),
                              difference: formatEur(gap.difference, "exact"),
                            },
                          )}
                        </p>
                      );
                    })()}
                    {/* HER F13 (`rang1/formatters.md`): "Staat er op een oppervlak ten minste één
                        kastlijntje, dan staat onderaan dat oppervlak één regel". This route has no
                        sheets, so the block is the surface — her A8's last sentence — and the
                        canvas draws the same line under the same block, which keeps it a preview
                        of this page. The condition is the helper the canvas reads; a stale answer
                        is a notice and never a mark. The zero is formatted, never typed. */}
                    {blockPrintsNotMeasured(widget, resolved, { fromDate, toDate }) && (
                      <p
                        data-dash-legend
                        className="mt-1.5 text-[10.5px] leading-[1.45] text-text-muted"
                      >
                        {tr(
                          t,
                          "reports.builderUi.paper.dashLegend",
                          "— means: not measured. Zero is a measurement and reads {zero}.",
                          { zero: formatEur(0, "exact") },
                        )}
                      </p>
                    )}
                  </article>
                );
              })}
            </div>
          ))}
        </div>
      </section>

      {widgetSummaries.length > 0 && (
        <section className="report-page-appendix">
          <div className="report-print-appendix rounded-card bg-bg-surface/65 p-3">
            <div className="mb-2 flex flex-wrap items-end justify-between gap-2">
              <div>
                <p className="text-sm font-semibold text-text-primary">
                  {tr(t, "reports.builderUi.dataAppendixTitle", "Data appendix")}
                </p>
                <p className="text-[11.5px] text-text-muted">
                  {tr(
                    t,
                    "reports.builderUi.dataAppendixHint",
                    "Snapshot of up to 6 rows per widget for auditability and PDF completeness.",
                  )}
                </p>
              </div>
              <p className="text-[11.5px] text-text-muted">
                {tr(t, "reports.builderUi.generatedAt", "Generated")}:{" "}
                {generatedAt ?? tr(t, "reports.builderUi.justNow", "just now")}
              </p>
            </div>
            <div className="space-y-2">
              {widgetSummaries.map((summary) => (
                <article
                  key={summary.widget.id}
                  className="report-appendix-widget rounded-input bg-bg-tint/45 p-2"
                >
                  <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <p className="text-xs font-semibold text-text-primary">
                        {paperWidgetTitle(summary.widget, t)}
                      </p>
                      <p
                        data-rows-shown={summary.population.shown}
                        data-rows-total={summary.population.total}
                        className="text-[11.5px] text-text-muted"
                      >
                        {summary.population.total > summary.population.shown
                          ? tr(
                              t,
                              "reports.builderUi.widgetSummaryLineOf",
                              "{type} · {datasource} · {rows} of {total} rows",
                              {
                                type: labelFor(summary.widget.type, t),
                                datasource: datasourceLabel(summary.widget.datasource?.key, t),
                                rows: summary.population.shown,
                                total: summary.population.total,
                              },
                            )
                          : tr(
                              t,
                              "reports.builderUi.widgetSummaryLine",
                              "{type} · {datasource} · {rows} rows",
                              {
                                type: labelFor(summary.widget.type, t),
                                datasource: datasourceLabel(summary.widget.datasource?.key, t),
                                rows: summary.population.shown,
                              },
                            )}
                      </p>
                    </div>
                    {summary.primaryMetric && summary.primaryTotal !== null && (
                      <p
                        /* `num` BESIDE `tabular`, which is what every other amount in this app
                           carries. It lines its digits up and never asked for the money face, so
                           the appendix set six amounts in the sans while the same figures a block
                           higher were in the serif. Measured out of the 92 elements that align
                           digits without asking for the serif: 86 are table cells, which the
                           designer's rule deliberately keeps in the sans, and these six are
                           sentences with an amount in them. Her ruling of 28 August: "ja, dat zijn
                           bedragen — num erbij naast tabular, dezelfde regel als overal elders.
                           Geen vormvraag, een weggevallen klasse." */
                        className={cn(
                          "num tabular text-[11.5px]",
                          polarityInk(summary.primaryMetric, summary.primaryTotal),
                        )}
                      >
                        {formatDisplayLabel(summary.primaryMetric, t)}:{" "}
                        {formatCell(
                          summary.primaryMetric,
                          summary.primaryTotal,
                          isSignedColumn(summary.primaryMetric),
                        )}
                      </p>
                    )}
                  </div>

                  {summary.rows.length === 0 ? (
                    <p className="text-[11.5px] text-text-muted">
                      {tr(
                        t,
                        "reports.builderUi.noRowsForWidget",
                        "No rows returned for this widget.",
                      )}
                    </p>
                  ) : (
                    <div className="report-print-appendix-table overflow-auto rounded-input bg-bg-surface">
                      <table className="min-w-full text-[11.5px]">
                        <thead className="text-text-secondary">
                          <tr>
                            {summary.columns.map((column) => {
                              const isNumericColumn =
                                (summary.widget.datasource?.metrics ?? []).includes(column) ||
                                summary.rows.some((row) => toNumber(row[column]) !== null);
                              return (
                                <th
                                  key={column}
                                  data-numeric={isNumericColumn ? "true" : "false"}
                                  className={cn(
                                    "whitespace-nowrap border-b border-border-soft px-2 py-1.5 font-semibold",
                                    isNumericColumn ? "text-right" : "text-left",
                                  )}
                                >
                                  {formatDisplayLabel(column, t)}
                                </th>
                              );
                            })}
                          </tr>
                        </thead>
                        <tbody>
                          {summary.rows.slice(0, 6).map((row, rowIndex) => (
                            <tr
                              key={`${summary.widget.id}-${rowIndex}`}
                              className="text-text-secondary"
                            >
                              {summary.columns.map((column) => {
                                const numeric = toNumber(row[column]);
                                return (
                                  <td
                                    key={column}
                                    data-numeric={
                                      (summary.widget.datasource?.metrics ?? []).includes(column) ||
                                      numeric !== null
                                        ? "true"
                                        : "false"
                                    }
                                    className={cn(
                                      "whitespace-nowrap px-2 py-1.5",
                                      (summary.widget.datasource?.metrics ?? []).includes(column) ||
                                        numeric !== null
                                        ? "tabular text-right"
                                        : "text-left",
                                      numeric !== null && columnKind(column) === "money"
                                        ? "num"
                                        : "",
                                    )}
                                  >
                                    {numeric !== null
                                      ? formatCell(column, numeric)
                                      : (summary.widget.datasource?.metrics ?? []).includes(
                                            column,
                                          ) && row[column] == null
                                        ? NOT_MEASURED
                                        : dimensionCellLabel(row, column, t)}
                                  </td>
                                );
                              })}
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </article>
              ))}
            </div>
            {/* HER F13, ON THE APPENDIX AS ON A BLOCK: the appendix is one surface, and a cell
                on it that prints the mark earns one line under the whole of it — never one per
                table. The condition reads the same rows and columns the cells above read, and
                only the six rows they print. */}
            {appendixPrintsNotMeasured(widgetSummaries) && (
              <p data-dash-legend className="mt-2 text-[10.5px] leading-[1.45] text-text-muted">
                {tr(
                  t,
                  "reports.builderUi.paper.dashLegend",
                  "— means: not measured. Zero is a measurement and reads {zero}.",
                  { zero: formatEur(0, "exact") },
                )}
              </p>
            )}
          </div>
        </section>
      )}

      {children}
    </div>
  );
}
