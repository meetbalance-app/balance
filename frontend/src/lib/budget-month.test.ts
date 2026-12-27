/**
 * The month standing every other part of the Budgets screen hangs off (designer's spec §9).
 *
 * The cases that matter are the ones a calendar gets wrong: the year boundary, February, a leap
 * year, and the 31st. And two that are not calendar questions at all — whether a past month was
 * closed, and whether the running month has been spent in — because those come from data and a
 * screen that derives them from the date states something it cannot know.
 */
import { describe, expect, it } from "vitest";

import { daysInMonth, monthKeyOf, monthStanding, monthState, shiftMonthKey } from "./budget-month";

/** Local time on purpose: the key is read against the reader's own clock, as the old board did. */
const on = (year: number, month: number, day: number) => new Date(year, month - 1, day);

describe("monthKeyOf", () => {
  it("zero-pads the month so keys sort as text", () => {
    expect(monthKeyOf(on(2026, 9, 7))).toBe("2026-09");
    expect(monthKeyOf(on(2026, 12, 31))).toBe("2026-12");
    expect(monthKeyOf(on(2026, 1, 1))).toBe("2026-01");
  });
});

// `monthKeyOfPeriodEnd`'s cases left with the function (#1255): the card shows today's month.

describe("shiftMonthKey", () => {
  it("pages one month at a time, across the year boundary in both directions", () => {
    expect(shiftMonthKey("2026-09", 1)).toBe("2026-10");
    expect(shiftMonthKey("2026-12", 1)).toBe("2027-01");
    expect(shiftMonthKey("2026-01", -1)).toBe("2025-12");
  });

  it("does not skip February", () => {
    /* THE TRAP THIS EXISTS FOR. Shifting a date on the 31st lands two months away — `new Date(2026,
       0, 31)` plus one month is 3 March — so a picker built on "today's date, next month" walks
       from January straight into March. The shift is anchored to day 1 for exactly this. */
    expect(shiftMonthKey("2026-01", 1)).toBe("2026-02");
    expect(shiftMonthKey("2026-03", -1)).toBe("2026-02");
  });
});

describe("daysInMonth", () => {
  it("counts the short months and the leap year", () => {
    expect(daysInMonth("2026-02")).toBe(28);
    expect(daysInMonth("2028-02")).toBe(29);
    expect(daysInMonth("2026-09")).toBe(30);
    expect(daysInMonth("2026-12")).toBe(31);
  });
});

describe("monthState", () => {
  const today = on(2026, 9, 7);

  it("reads past, running and ahead against the reader's clock", () => {
    expect(monthState("2026-08", today)).toBe("past");
    expect(monthState("2026-09", today)).toBe("current");
    expect(monthState("2026-10", today)).toBe("future");
  });

  it("crosses the year boundary the same way", () => {
    expect(monthState("2025-12", today)).toBe("past");
    expect(monthState("2027-01", today)).toBe("future");
  });

  it("calls the first and the last day of the month the running month", () => {
    expect(monthState("2026-09", on(2026, 9, 1))).toBe("current");
    expect(monthState("2026-09", on(2026, 9, 30))).toBe("current");
  });

  it("refuses a key it cannot parse instead of answering about another month", () => {
    expect(() => monthState("2026-9", on(2026, 9, 7))).toThrow(/YYYY-MM/);
    expect(() => monthState("2026-13", on(2026, 9, 7))).toThrow(/YYYY-MM/);
    expect(() => monthState("", on(2026, 9, 7))).toThrow(/YYYY-MM/);
  });
});

describe("monthStanding", () => {
  const today = on(2026, 9, 7);

  it("gives the running month its day and its length", () => {
    expect(monthStanding("2026-09", today, { spent: 2137 })).toEqual({
      state: "current",
      day: 7,
      days: 30,
      fresh: false,
    });
  });

  it("calls day one with nothing spent a new month, and day one with spending not", () => {
    const dayOne = on(2026, 9, 1);
    expect(monthStanding("2026-09", dayOne, { spent: 0 }).state === "current").toBe(true);
    expect((monthStanding("2026-09", dayOne, { spent: 0 }) as { fresh: boolean }).fresh).toBe(true);
    expect((monthStanding("2026-09", dayOne, { spent: 42 }) as { fresh: boolean }).fresh).toBe(
      false,
    );
  });

  it("treats a rounding crumb as nothing spent", () => {
    /* Amounts are floats (ADR-0003), so a month that spent nothing can still hold a fraction of a
       cent. Half a cent is the threshold the designer set for the same reason elsewhere: below it,
       there is nothing a reader would call something. */
    const dayOne = on(2026, 9, 1);
    expect((monthStanding("2026-09", dayOne, { spent: 0.004 }) as { fresh: boolean }).fresh).toBe(
      true,
    );
    expect((monthStanding("2026-09", dayOne, { spent: 0.02 }) as { fresh: boolean }).fresh).toBe(
      false,
    );
  });

  it("gives a past month its state and nothing else", () => {
    /* IT USED TO CARRY THE DAY IT WAS CLOSED, and this assertion used to be about that. Rollover
       came from the close rather than from the turn of the month, so "a month that has gone by"
       and "a month that was closed" were different facts and the kicker had to name the date.
       Since B2 the balance runs on its own and nothing closes: they are one fact, and it needs no
       second field. Her §2 gives it one word — *voorbij*. */
    expect(monthStanding("2026-08", today)).toEqual({ state: "past" });
  });

  it("tells a month ahead nothing about days, because it has had none", () => {
    expect(monthStanding("2026-10", today, { spent: 99 })).toEqual({ state: "future" });
  });
});
