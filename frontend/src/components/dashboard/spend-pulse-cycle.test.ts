import { describe, expect, it } from "vitest";

import { WEEKDAY_MIN_TURNS, busiestWeekday } from "./spend-pulse-cycle";

/**
 * "The busiest day: Friday" on a ledger three days old.
 *
 * Measured on a day-one instance (30 August 2026): one account, six transactions over a Friday, a
 * Saturday and a Sunday. The window then holds ONE of each weekday, every weekday average is that
 * single day, and the largest of them was printed as a habit. The denominator was repaired in
 * #753 — the window now stops at the first transaction rather than running the whole month — so
 * the arithmetic is honest and the SENTENCE is not.
 */
describe("naming a busiest weekday", () => {
  const week = (...pairs: Array<[number, number]>) => ({
    sums: pairs.map(([s]) => s),
    counts: pairs.map(([, n]) => n),
  });

  it("says nothing on a window that holds one of each weekday", () => {
    /* THE DAY-ONE CASE. Three days of data: Friday, Saturday, Sunday carry a turn each and the
       other four carry none. */
    const { sums, counts } = week([0, 0], [0, 0], [0, 0], [0, 0], [66, 1], [45, 1], [46, 1]);

    expect(busiestWeekday(sums, counts)).toBeNull();
  });

  it("says nothing while ONE weekday is still short, even if the winner is not", () => {
    /* THE FLOOR IS ON THE WEAKEST WEEKDAY. A ten-day window gives some weekdays two turns and
       others one; naming the busiest then compares a mean of two against a mean of one, and the
       one has no error bar at all. */
    const { sums, counts } = week([20, 2], [30, 2], [40, 2], [50, 2], [132, 2], [45, 2], [46, 1]);

    expect(busiestWeekday(sums, counts)).toBeNull();
  });

  it("names it once every weekday has come round twice", () => {
    const { sums, counts } = week([20, 2], [30, 2], [40, 2], [50, 2], [132, 2], [45, 2], [46, 2]);

    expect(busiestWeekday(sums, counts)).toEqual({ index: 4, average: 66 });
  });

  it("compares means and not totals", () => {
    /* THE MISTAKE THAT LOOKS RIGHT. Monday has the larger TOTAL and four turns to spread it over;
       Friday has the larger average over two. The card's sentence is about a day, so it is the
       mean that decides — and a version summing instead would answer Monday here. */
    const { sums, counts } = week([200, 4], [60, 2], [60, 2], [60, 2], [140, 2], [60, 2], [60, 2]);

    expect(busiestWeekday(sums, counts)?.index).toBe(4);
    expect(busiestWeekday(sums, counts)?.average).toBe(70);
  });

  it("says nothing about a window with no spending in it", () => {
    /* Answering "Monday" because it sorts first would be an answer where the card has none. */
    const { sums, counts } = week([0, 3], [0, 3], [0, 3], [0, 3], [0, 3], [0, 3], [0, 3]);

    expect(busiestWeekday(sums, counts)).toBeNull();
  });

  it("refuses an accumulator that is not a week", () => {
    expect(busiestWeekday([1, 2, 3], [1, 2, 3])).toBeNull();
  });

  it("holds the floor at the first count where the cycle has repeated", () => {
    /* Stated rather than derived: 2 is a decision about what "a habit" means, and a change to it
       is a change to what the card claims. */
    expect(WEEKDAY_MIN_TURNS).toBe(2);
  });
});
