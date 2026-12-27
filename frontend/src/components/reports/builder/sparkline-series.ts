/**
 * The arithmetic under her sparkline (`BOUWERSCHERM.md` §30, 12 September 2026), kept pure so the
 * sheet, the canvas and the tests draw from one reading of the rows.
 *
 * WHAT A SPARKLINE IS, in her words: "een kwart, één reeks, geen as — en omdat hij geen as heeft,
 * draagt hij zijn as in twee regels woorden". So this module answers exactly the questions those
 * two lines and the drawing ask: the ordered points, the first and last period, the lowest and
 * highest value, whether the series crosses zero (her hairline "verschijnt alleen als de reeks
 * door nul gaat"), and where the last point sits (its dot, "alleen het laatste punt, altijd").
 */

import { monthLabel } from "@/lib/utils";
import { getActiveBcp47 } from "@/lib/i18n/runtime";

interface SparklinePoint {
  /** The period key as the dataset spells it — `2026-08` or a week's Monday `2026-08-31`. */
  key: string;
  value: number;
}

export interface SparklineSeries {
  /** In period order, which is string order for every key shape the planner emits. */
  points: SparklinePoint[];
  min: number;
  max: number;
  /** Strictly through zero: a series that touches zero at one end has nothing to separate. */
  crossesZero: boolean;
  last: SparklinePoint | null;
}

const EMPTY: SparklineSeries = { points: [], min: 0, max: 0, crossesZero: false, last: null };

function toNumber(value: unknown): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value === "string" && value.trim() !== "") {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

/**
 * The series a dataset holds on `metricKey`, along `dimensionKey`.
 *
 * A row whose value cannot be read is LEFT OUT rather than drawn as zero: a month the planner could
 * not measure is not a month with nothing in it, and a line through a fabricated zero would be the
 * one thing a chart with no axis must never do. Rows are sorted on the key so the order the line is
 * drawn in never depends on the order the server happened to send.
 */
export function sparklineSeries(
  rows: ReadonlyArray<Record<string, unknown>>,
  dimensionKey: string,
  metricKey: string,
): SparklineSeries {
  const points: SparklinePoint[] = [];
  for (const row of rows) {
    const key = row[dimensionKey];
    const value = toNumber(row[metricKey]);
    if (typeof key !== "string" || key.length === 0 || value === null) continue;
    points.push({ key, value });
  }
  if (points.length === 0) return EMPTY;
  points.sort((a, b) => (a.key < b.key ? -1 : a.key > b.key ? 1 : 0));
  let min = points[0]!.value;
  let max = min;
  for (const point of points) {
    if (point.value < min) min = point.value;
    if (point.value > max) max = point.value;
  }
  return {
    points,
    min,
    max,
    crossesZero: min < 0 && max > 0,
    last: points[points.length - 1] ?? null,
  };
}

/** Her drawing box: `viewBox="0 0 120 30"`, stretched to the column (`preserveAspectRatio="none"`). */
export const SPARKLINE_BOX = { width: 120, height: 30, pad: 2 } as const;

/**
 * Where a value lands on the vertical, inside the box's padding. A flat series (min === max) is
 * drawn through the middle rather than divided by zero.
 */
export function sparklineY(value: number, min: number, max: number, box = SPARKLINE_BOX): number {
  const inner = box.height - box.pad * 2;
  if (max === min) return box.pad + inner / 2;
  return box.pad + inner - ((value - min) / (max - min)) * inner;
}

/** The `points` attribute of the polyline. One point draws nothing, which is right: one value is
 *  not a trend, and the amount above the line already says what it is. */
export function sparklinePolyline(series: SparklineSeries, box = SPARKLINE_BOX): string {
  const { points, min, max } = series;
  if (points.length < 2) return "";
  const step = box.width / (points.length - 1);
  return points
    .map(
      (point, index) => `${round(index * step)},${round(sparklineY(point.value, min, max, box))}`,
    )
    .join(" ");
}

function round(value: number): number {
  return Math.round(value * 100) / 100;
}

/**
 * The label a period key gets in the range line. A month reads `okt ’25`; a week is keyed on its
 * Monday and reads that day, `31 aug ’26`, because "week 36" is a number a reader has to look up.
 * The typographic apostrophe is hers (`okt ’25 – sep ’26`).
 * @internal Test seam (#1560): the test pins the label the range line is built from.
 */
export function shortPeriodLabel(key: string): string {
  const year = (iso: string) => `’${iso.slice(2, 4)}`;
  if (/^\d{4}-\d{2}$/.test(key)) return `${monthLabel(key)} ${year(key)}`;
  if (/^\d{4}-\d{2}-\d{2}$/.test(key)) {
    const day = new Date(
      Number(key.slice(0, 4)),
      Number(key.slice(5, 7)) - 1,
      Number(key.slice(8, 10)),
    );
    const dayMonth = new Intl.DateTimeFormat(getActiveBcp47(), { day: "numeric", month: "short" })
      .format(day)
      .replace(/\.$/, "");
    return `${dayMonth} ${year(key)}`;
  }
  return key;
}

/** `okt ’25 – sep ’26` — the first of her two axis lines. */
export function shortPeriodRange(from: string, to: string): string {
  const a = shortPeriodLabel(from);
  const b = shortPeriodLabel(to);
  return a === b ? a : `${a} – ${b}`;
}
