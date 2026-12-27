/**
 * Her rule 70 (#1269, 21 September 2026): a date is a point, a bar claims a box. The bar leaves
 * on a loose date and comes back the moment the axis carries buckets again.
 */
import { describe, expect, it } from "vitest";

import { drawnForm, isLooseDateAxis } from "./loose-date-axis";

describe("a loose date on the axis", () => {
  it("is the day grain and nothing else", () => {
    expect(isLooseDateAxis("date")).toBe(true);
    for (const bucket of ["month", "week", "year", "quarter", "category", "account", "label"]) {
      expect(isLooseDateAxis(bucket), bucket).toBe(false);
    }
  });

  it("turns a bar and a stacked bar into a line", () => {
    expect(drawnForm("bar", "date")).toBe("line");
    expect(drawnForm("stacked_bar", "date")).toBe("line");
  });

  it("gives the bar back the moment the reader groups", () => {
    for (const bucket of ["month", "week", "year", "category"]) {
      expect(drawnForm("bar", bucket), bucket).toBe("bar");
      expect(drawnForm("stacked_bar", bucket), bucket).toBe("bar");
    }
  });

  it("leaves a line and an area as they are, on any axis", () => {
    expect(drawnForm("line", "date")).toBe("line");
    expect(drawnForm("line", "month")).toBe("line");
    expect(drawnForm("area", "date")).toBe("area");
    expect(drawnForm("area", "month")).toBe("area");
  });
});
