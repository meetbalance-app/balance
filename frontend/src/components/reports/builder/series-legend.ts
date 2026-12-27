/**
 * The legend her §25 turns into a caption, and her §12 requires to carry a value.
 *
 * Two of her rules meet on this one element and neither works without the other:
 *
 *   §25 — "figure per grafiek, met de legenda als figcaption", and: charts get no separate
 *          alternative text, BECAUSE "de legenda draagt op papier al elke reeks met zijn waarde,
 *          en diezelfde tekst is het bijschrift — zo kunnen ze niet uit elkaar lopen."
 *   §12 — "Elke reeks draagt zijn waarde in de legenda. Op papier kun je niet zweven."
 *
 * So a legend of bare series names is not a smaller version of this — it makes her reason for
 * refusing alt text untrue, and leaves a screen reader with a chart that says nothing at all.
 *
 * WHERE THE VALUE COMES FROM, and it is the same discipline as the table's total row: the stamped
 * figure is measured over the WHOLE dataset before any row limit cut it, so it is the only one
 * that can stand under a series name. Adding up the drawn rows is only equal to it when nothing
 * was cut, and when something was cut the sum is a figure about a slice with no label saying so.
 */

import type { ReportResolvedWidget } from "@/lib/types";

import { STOCK_METRIC_KEYS } from "./report-column-kinds";

export interface LegendSeries {
  /** The metric key, which is the identity — the label is what gets drawn. */
  key: string;
  label: string;
  /** `null` means the figure could not be measured, and prints as the not-measured mark. */
  value: number | null;
}

function numberOf(value: unknown): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value === "string" && value.trim() !== "") {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

/**
 * One entry per series, each with the figure that belongs under its name.
 *
 * The order is the caller's metric order, because that is the order the chart draws them in and a
 * legend in a different order is a legend the reader has to match up by colour.
 */
export function legendSeries(
  resolved: ReportResolvedWidget | undefined | null,
  rows: ReadonlyArray<Record<string, unknown>>,
  metricKeys: ReadonlyArray<string>,
  labelOf: (key: string) => string,
): LegendSeries[] {
  const totals = resolved?.question?.totals;
  const stampedRows = resolved?.total_rows;
  // Rows were cut when the stamp counts more of them than the page holds. Then only the stamp can
  // answer, and the honest answer without one is that nobody measured it.
  const cut = typeof stampedRows === "number" && stampedRows > rows.length;

  return metricKeys.map((key) => {
    /* A READING IS READ AT ITS LAST POINT — her ruling of 10 September 2026: twelve months of
       a balance "met de huidige waarde eruit gelicht". A run of month-end balances has no sum,
       which is why the planner stamps none; but "nobody measured it" was never true either, and
       from 2 September to 13 September every preset with a net-worth line printed `Vermogen —`
       under a line whose last point stood right there (measured on :3010 across all fourteen:
       fourteen of fourteen). The comment beside the stock set had claimed since 10 September
       that the set "picks the CURRENT value out of the line", and nothing read it here.
       A cut run keeps its refusal: its last drawn row is not the latest one. */
    if (STOCK_METRIC_KEYS.has(key)) {
      if (cut) return { key, label: labelOf(key), value: null };
      const last = rows[rows.length - 1];
      return { key, label: labelOf(key), value: last ? numberOf(last[key]) : null };
    }
    const stamped = numberOf(totals?.[key]);
    if (stamped !== null) return { key, label: labelOf(key), value: stamped };
    if (cut) return { key, label: labelOf(key), value: null };
    /* A STAMP THAT OMITS THIS KEY IS A REFUSAL, AND ADDING THE ROWS UP OVERRULES IT.
       Measured on :3010 on 2 September: `net_worth_history` answers with `totals: {}` — the planner
       will not total a stock, because a run of month-end balances has no sum — and this function
       then added its eighteen rows together and the sheet printed `Vermogen  € 934.321,27` under a
       chart whose last point is € 289.764,93. A figure 3,2x the household's net worth, in the
       answer position, on every household report.
       Every datasource that CAN be summed stamps its total (`money_flow`, `top_merchants_by_volume`,
       `income_vs_expense_trend` all do), so a present `totals` object without this key is the
       planner saying it measured and declined. An archived payload from before the field has no
       `totals` at all, and that one still falls through to the sum below — the only case where
       nobody has an opinion. */
    if (totals && !(key in totals)) return { key, label: labelOf(key), value: null };

    let sum = 0;
    let sawOne = false;
    for (const row of rows) {
      const value = numberOf(row[key]);
      // A row the planner refused to measure is not a zero, and a sum that swallows one is wrong
      // in the direction that looks right.
      if (value === null) return { key, label: labelOf(key), value: null };
      sum += value;
      sawOne = true;
    }
    return { key, label: labelOf(key), value: sawOne ? sum : null };
  });
}
