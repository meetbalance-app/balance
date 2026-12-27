/**
 * `previousPeriodOf`, the sheet head's mirror of the planner's `_comparison_window`
 * (`test_report_custom_period_compares_the_same_days.py` holds the same cases): the period shifted
 * back by the fewest whole calendar months that end it before the period starts, a day the earlier
 * month lacks taking its last day, whole months ending on the earlier span's last day (#2752,
 * #2766).
 */
import { describe, expect, it } from "vitest";

import { previousPeriodOf } from "./previous-period";

describe("previousPeriodOf", () => {
  it.each([
    ["1 – 7 August", "2026-08-01", "2026-08-07", "2026-07-01", "2026-07-07"],
    ["a month so far", "2026-08-01", "2026-08-29", "2026-07-01", "2026-07-29"],
    ["29 – 31 March", "2026-03-29", "2026-03-31", "2026-02-28", "2026-02-28"],
    ["29 – 31 March, leap year", "2028-03-29", "2028-03-31", "2028-02-29", "2028-02-29"],
    ["1 – 7 January", "2027-01-01", "2027-01-07", "2026-12-01", "2026-12-07"],
    ["a whole month", "2026-08-01", "2026-08-31", "2026-07-01", "2026-07-31"],
    ["a whole January", "2027-01-01", "2027-01-31", "2026-12-01", "2026-12-31"],
    ["a whole June against May", "2026-06-01", "2026-06-30", "2026-05-01", "2026-05-31"],
    ["a pay period", "2026-10-25", "2026-11-24", "2026-09-25", "2026-10-24"],
    ["over a month's end, clamped", "2026-03-30", "2026-04-05", "2026-02-28", "2026-03-05"],
    ["two months back", "2026-08-01", "2026-09-15", "2026-06-01", "2026-07-15"],
    ["a clamped start", "2026-04-30", "2026-05-31", "2026-02-28", "2026-03-31"],
    ["a partial span over three months", "2026-07-15", "2026-09-15", "2026-04-15", "2026-06-15"],
    ["across the year end", "2026-12-25", "2027-01-05", "2026-11-25", "2026-12-05"],
    ["a quarter", "2026-07-01", "2026-09-30", "2026-04-01", "2026-06-30"],
    ["the first quarter", "2027-01-01", "2027-03-31", "2026-10-01", "2026-12-31"],
    ["a year", "2026-01-01", "2026-12-31", "2025-01-01", "2025-12-31"],
    ["the year after a leap year", "2029-01-01", "2029-12-31", "2028-01-01", "2028-12-31"],
  ])("%s", (_case, fromDate, toDate, prevFrom, prevTo) => {
    expect(previousPeriodOf(fromDate, toDate)).toEqual({ fromDate: prevFrom, toDate: prevTo });
  });

  it("never overlaps the period, over every range of up to 400 days starting in 2027 or 2028", () => {
    const day = (n: number) => new Date(Date.UTC(2027, 0, 1 + n)).toISOString().slice(0, 10);
    for (let offset = 0; offset < 731; offset += 1) {
      const fromDate = day(offset);
      for (let length = 0; length < 400; length += 1) {
        const previous = previousPeriodOf(fromDate, day(offset + length));
        expect(previous).not.toBeNull();
        if (!(previous!.fromDate <= previous!.toDate && previous!.toDate < fromDate)) {
          expect.fail(`${fromDate} – ${day(offset + length)} → ${JSON.stringify(previous)}`);
        }
      }
    }
  });

  it("answers null for a date that is not YYYY-MM-DD", () => {
    expect(previousPeriodOf("2026-8-1", "2026-08-07")).toBeNull();
    expect(previousPeriodOf("2026-08-01", "")).toBeNull();
  });
});
