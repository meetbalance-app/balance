/**
 * THE FORECAST IS ARITHMETIC, AND ARITHMETIC IS WHERE A PANEL QUIETLY STARTS LYING.
 *
 * Her panel 14 asks what the next twelve months hold. There is no history to count — `alerts.py`
 * keeps none — so the figure is stepped forward from what is scheduled, and every step is a place
 * to be wrong: a cadence that walks by days where it should walk by months, a bill whose next date
 * is already past, a window that counts the thirteenth month.
 *
 * These cases pin the four cadences, the two guards, and the one thing the block must never do —
 * project a budget overspend into a month nobody has measured.
 */
import { describe, it, expect } from "vitest";
import { forecastMessagesByMonth } from "./notification-matrix";

/** 17 September 2026, the day this block was written — a fixed clock, so the cases cannot rot. */
const TODAY = new Date(2026, 8, 17);

function bill(cadence: string, next: string | null, is_active = true) {
  return { cadence, next_expected_date: next, is_active };
}

describe("the notification forecast", () => {
  it("gives a monthly bill one message in each of the twelve months", () => {
    const months = forecastMessagesByMonth([bill("monthly", "2026-09-25")], 0, TODAY);
    expect(months).toHaveLength(12);
    expect(months.every((count) => count === 1)).toBe(true);
  });

  it("gives a yearly bill exactly one, in its own month", () => {
    const months = forecastMessagesByMonth([bill("yearly", "2026-12-01")], 0, TODAY);
    expect(months.reduce((sum, count) => sum + count, 0)).toBe(1);
    expect(months[3]).toBe(1); // sep=0, oct=1, nov=2, dec=3
  });

  it("gives a quarterly bill four, one every third month", () => {
    const months = forecastMessagesByMonth([bill("quarterly", "2026-09-30")], 0, TODAY);
    expect(months.reduce((sum, count) => sum + count, 0)).toBe(4);
    expect([months[0], months[3], months[6], months[9]]).toEqual([1, 1, 1, 1]);
  });

  it("walks a weekly bill by days, so a month gets four or five and never one", () => {
    const months = forecastMessagesByMonth([bill("weekly", "2026-09-03")], 0, TODAY);
    const total = months.reduce((sum, count) => sum + count, 0);
    // A weekly charge is 52 a year, but the walk is capped at 64 steps from its next date and the
    // first of those may fall before the window opens — so the assertion is on the SHAPE.
    expect(total).toBeGreaterThan(40);
    expect(months.every((count) => count === 0 || (count >= 4 && count <= 5))).toBe(true);
  });

  it("ignores a bill that is switched off, and one with no date to step from", () => {
    const months = forecastMessagesByMonth(
      [bill("monthly", "2026-09-25", false), bill("monthly", null)],
      0,
      TODAY,
    );
    expect(months.reduce((sum, count) => sum + count, 0)).toBe(0);
  });

  it("ignores a cadence it does not know, rather than guessing one", () => {
    const months = forecastMessagesByMonth([bill("fortnightly", "2026-09-25")], 0, TODAY);
    expect(months.reduce((sum, count) => sum + count, 0)).toBe(0);
  });

  it("counts an overspent budget ONCE, in this month", () => {
    /* THE ONE THING THIS BLOCK MUST NOT DO. Three budgets over their envelope today is a fact
       about today; spreading it across twelve months would turn one measurement into twelve
       predictions nobody made. */
    const months = forecastMessagesByMonth([], 3, TODAY);
    expect(months[0]).toBe(3);
    expect(months.slice(1).every((count) => count === 0)).toBe(true);
  });

  it("drops a bill whose whole series falls past the window", () => {
    const months = forecastMessagesByMonth([bill("yearly", "2028-01-01")], 0, TODAY);
    expect(months.reduce((sum, count) => sum + count, 0)).toBe(0);
  });
});
