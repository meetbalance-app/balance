/**
 * The bound a line names in the running month (#1568, her answer of 26 September 2026): the day as
 * the message wants it, and no bound where the base month counts whole.
 */
import { afterEach, describe, expect, it } from "vitest";

import { setActiveLocale } from "@/lib/i18n/runtime";

import { boundDay } from "./same-days";

afterEach(() => setActiveLocale("en"));

describe("boundDay", () => {
  it.each([
    [1, "1st"],
    [2, "2nd"],
    [3, "3rd"],
    [4, "4th"],
    [11, "11th"],
    [12, "12th"],
    [13, "13th"],
    [15, "15th"],
    [21, "21st"],
    [22, "22nd"],
    [23, "23rd"],
    [30, "30th"],
  ] as const)("marks day %i as %s in English", (day, expected) => {
    expect(boundDay(day, "2026-08")).toBe(expected);
  });

  it("hands every other language the bare day, for the mark its own message writes", () => {
    setActiveLocale("nl");
    expect(boundDay(15, "2026-08")).toBe("15");
    setActiveLocale("de");
    expect(boundDay(15, "2026-08")).toBe("15");
  });

  it("names no bound in a past month, nor where the base month counts whole", () => {
    expect(boundDay(null, "2026-08")).toBeNull();
    expect(boundDay(undefined, "2026-08")).toBeNull();
    // By the 30th all of September is counted, and by the 29th all of February 2026.
    expect(boundDay(30, "2025-09")).toBeNull();
    expect(boundDay(29, "2026-02")).toBeNull();
    expect(boundDay(29, "2025-08")).toBe("29th");
    expect(boundDay(28, "2028-02")).toBe("28th");
  });
});
