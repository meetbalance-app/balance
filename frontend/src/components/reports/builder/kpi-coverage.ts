/**
 * HER COVERAGE SENTENCE under a counted kerncijfer (sjablonen-14, sjabloon 4, 4 September):
 * "312 tegenpartijen · de grootste twintig dekken 61%". The count is the block's figure; this is
 * the share the N largest rows hold of the whole, and the conditions under which a page may say
 * so. It lives beside the drawer rather than in it for the reason `block-footnotes.ts` gives: a
 * sentence a report makes about its own figures is wrong more often than right if its condition
 * is guessed, so the condition is a pure function with its own cases.
 *
 * FOUR THINGS HAVE TO BE TRUE, and each false one is silence — no sentence — rather than a
 * sentence that is nearly right.
 *
 * 1. `coverage_top` is a whole number above zero. A block's style is untyped JSON, and anything
 *    else standing there is not an N.
 * 2. The block carries a stamped whole for the metric (`question.totals`). "Of the whole" means
 *    what the planner measured before its row limit; adding the drawn rows up to make one would
 *    divide the head of a list by the same list.
 * 3. THE PAGE HOLDS EVERY ROW. The planner ranks, then applies the reader's own sort, then cuts —
 *    so a sheet sorted A–Z and cut at twenty-five holds twenty-five names, not the twenty-five
 *    largest. Only when nothing was cut are the N largest here to be ranked at all. The preset
 *    block asks for 500 for exactly this reason: `_dataset_top_merchants` cuts BEFORE the whole
 *    is measured, so on that block the drawn rows ARE the whole.
 * 4. N is below the count. "The largest 20 cover 100%" of twelve counterparties is true and says
 *    nothing the figure above it did not.
 *
 * RANKED HERE, NOT TRUSTED: the rows arrive in the reader's order (condition 3 is about the cut,
 * not the order), so a copy is ranked and its head is summed.
 *
 * A percentage column is not a share of anything (`columnKind`: a ratio does not add up), a row
 * the planner could not measure is not a zero, and a column that crosses zero has no "largest"
 * that adds up to its whole. Each of those is `null` too.
 */
import type { ReportResolvedWidget } from "@/lib/types";

import { columnKind } from "./report-column-kinds";

export type KpiCoverage = { n: number; share: number };

function numberOf(value: unknown): number | null {
  if (typeof value === "number") return Number.isFinite(value) ? value : null;
  if (typeof value === "string" && value.trim() !== "") {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

/** The share, in percent, that the `top` largest rows hold of the stamped whole — or `null`. */
export function coverageOfLargest(
  resolved: ReportResolvedWidget | undefined | null,
  rows: ReadonlyArray<Record<string, unknown>>,
  metricKey: string,
  top: unknown,
): KpiCoverage | null {
  // (1)
  if (typeof top !== "number" || !Number.isInteger(top) || top < 1) return null;
  if (columnKind(metricKey) === "ratio") return null;
  // (2) — and a whole of nothing has no shares.
  const whole = numberOf(resolved?.question?.totals?.[metricKey]);
  if (whole === null || whole <= 0) return null;
  // (3)
  const stampedRows = resolved?.total_rows;
  if (typeof stampedRows === "number" && stampedRows > rows.length) return null;
  // (4)
  if (top >= rows.length) return null;

  const values: number[] = [];
  for (const row of rows) {
    const value = numberOf(row[metricKey]);
    if (value === null || value < 0) return null;
    values.push(value);
  }
  values.sort((a, b) => b - a);
  let largest = 0;
  for (const value of values.slice(0, top)) largest += value;
  return { n: top, share: (largest / whole) * 100 };
}
