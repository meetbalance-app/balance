/**
 * THE FINANCIAL MONTH, AND THE THREE WAYS A MONTH BOUNDARY GOES WRONG.
 *
 * The working block under Salary cycle draws the month the reader is actually in. Everything it
 * says — the dates in its 30px answer, which fixed costs fall inside, how wide the band is —
 * hangs off this one function, and every failure mode here is silent: a bar is drawn either way.
 *
 * The three that are not obvious:
 *   1. BEFORE the anchor, today belongs to the cycle that started LAST month. On the 3rd with a
 *      salary day of 24, the month running is 24 Aug – 23 Sep, not 24 Sep – 23 Oct.
 *   2. A 31st anchor does not exist in most months, and February has neither 30 nor 31.
 *   3. The end is the day BEFORE the next anchor, which is not "the same day next month minus a
 *      month" — it has to be derived from the next anchor after clamping, or a short month
 *      pushes it onto the wrong side.
 */
import { describe, it, expect } from "vitest";
import { currentCycle } from "./salary-cycle";

const iso = (d: Date) =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;

// Local noon: these are calendar dates, and midnight is where a timezone shifts the day.
const on = (y: number, m: number, d: number) => new Date(y, m - 1, d, 12);

describe("currentCycle", () => {
  it("runs from this month's anchor when today is on or past it", () => {
    const { start, end } = currentCycle(24, on(2026, 9, 24));
    expect(iso(start)).toBe("2026-09-24");
    expect(iso(end)).toBe("2026-10-23");
  });

  it("runs from LAST month's anchor when today is before it", () => {
    // The trap: on 3 September with a salary day of 24, the month running started in August.
    const { start, end } = currentCycle(24, on(2026, 9, 3));
    expect(iso(start)).toBe("2026-08-24");
    expect(iso(end)).toBe("2026-09-23");
  });

  it("treats the anchor day itself as the first day of the new cycle", () => {
    const { start } = currentCycle(1, on(2026, 9, 1));
    expect(iso(start)).toBe("2026-09-01");
  });

  it("clamps an anchor past the end of a short month", () => {
    // 31 in a 30-day month is the 30th, and the cycle still ends the day before the next anchor.
    const { start, end } = currentCycle(31, on(2026, 9, 30));
    expect(iso(start)).toBe("2026-09-30");
    expect(iso(end)).toBe("2026-10-30");
  });

  it("survives February", () => {
    const { start, end } = currentCycle(31, on(2026, 2, 28));
    expect(iso(start)).toBe("2026-02-28");
    expect(iso(end)).toBe("2026-03-30");
  });

  it("survives a leap February", () => {
    const { start } = currentCycle(30, on(2024, 2, 29));
    expect(iso(start)).toBe("2024-02-29");
  });

  it("crosses the year", () => {
    const { start, end } = currentCycle(24, on(2026, 12, 25));
    expect(iso(start)).toBe("2026-12-24");
    expect(iso(end)).toBe("2027-01-23");
  });

  it("crosses the year backwards", () => {
    const { start, end } = currentCycle(24, on(2027, 1, 3));
    expect(iso(start)).toBe("2026-12-24");
    expect(iso(end)).toBe("2027-01-23");
  });

  it("never returns an end before its start, on any anchor or any day of any month", () => {
    for (let anchor = 1; anchor <= 31; anchor++) {
      for (let month = 1; month <= 12; month++) {
        for (const day of [1, 15, 28]) {
          const { start, end } = currentCycle(anchor, on(2026, month, day));
          expect(end.getTime()).toBeGreaterThan(start.getTime());
          // And today is always inside the month it claims to be drawing.
          const today = on(2026, month, day);
          expect(today.getTime()).toBeGreaterThanOrEqual(start.getTime());
          expect(today.getTime()).toBeLessThanOrEqual(end.getTime() + 86_400_000);
        }
      }
    }
  });
});
