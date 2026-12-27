/**
 * The arithmetic under her sparkline (§30) — the four things the drawing asks of the rows.
 */
import { describe, expect, it } from "vitest";

import {
  SPARKLINE_BOX,
  shortPeriodLabel,
  shortPeriodRange,
  sparklinePolyline,
  sparklineSeries,
  sparklineY,
} from "./sparkline-series";

const rows = [
  { month: "2026-03", net: -410 },
  { month: "2026-01", net: 120 },
  { month: "2026-02", net: 640 },
];

describe("sparklineSeries", () => {
  it("orders the points by period, whatever order the server sent", () => {
    const series = sparklineSeries(rows, "month", "net");
    expect(series.points.map((p) => p.key)).toEqual(["2026-01", "2026-02", "2026-03"]);
    expect(series.last).toEqual({ key: "2026-03", value: -410 });
  });

  it("finds the range and whether the line goes through zero", () => {
    const series = sparklineSeries(rows, "month", "net");
    expect(series.min).toBe(-410);
    expect(series.max).toBe(640);
    expect(series.crossesZero).toBe(true);
  });

  it("does not draw a hairline for a series that never goes below zero", () => {
    const series = sparklineSeries(
      [
        { month: "2026-01", net_worth: 380 },
        { month: "2026-02", net_worth: 2140 },
      ],
      "month",
      "net_worth",
    );
    expect(series.crossesZero).toBe(false);
  });

  it("leaves out a row whose value cannot be read rather than drawing a zero", () => {
    const series = sparklineSeries(
      [
        { month: "2026-01", net: 10 },
        { month: "2026-02", net: null },
        { month: "2026-03", net: "NaN" },
        { month: "2026-04", net: "25" },
      ],
      "month",
      "net",
    );
    expect(series.points.map((p) => p.value)).toEqual([10, 25]);
  });

  it("is empty for no rows and for a metric the rows do not carry", () => {
    expect(sparklineSeries([], "month", "net").points).toEqual([]);
    expect(sparklineSeries(rows, "month", "expense").last).toBeNull();
  });
});

describe("the line in her box", () => {
  it("puts the highest value at the top pad and the lowest at the bottom pad", () => {
    const { height, pad } = SPARKLINE_BOX;
    expect(sparklineY(640, -410, 640)).toBe(pad);
    expect(sparklineY(-410, -410, 640)).toBe(height - pad);
  });

  it("draws a flat series through the middle instead of dividing by zero", () => {
    expect(sparklineY(5, 5, 5)).toBe(SPARKLINE_BOX.height / 2);
  });

  it("spreads the points over the full width, first at 0 and last at 120", () => {
    const series = sparklineSeries(rows, "month", "net");
    const points = sparklinePolyline(series).split(" ");
    expect(points).toHaveLength(3);
    expect(points[0]!.startsWith("0,")).toBe(true);
    expect(points[2]!.startsWith("120,")).toBe(true);
  });

  it("draws nothing for a single point — one value is not a trend", () => {
    const series = sparklineSeries([{ month: "2026-01", net: 1 }], "month", "net");
    expect(sparklinePolyline(series)).toBe("");
  });
});

describe("the two axis lines in words", () => {
  it("reads a month as her `okt ’25` and a week's Monday as a day", () => {
    expect(shortPeriodLabel("2025-10")).toMatch(/^\S+ ’25$/);
    expect(shortPeriodLabel("2026-08-31")).toMatch(/^31 \S+ ’26$/);
    expect(shortPeriodLabel("2026-Q3")).toBe("2026-Q3");
  });

  it("joins the two ends with a spaced en dash and collapses a range of one", () => {
    expect(shortPeriodRange("2025-10", "2026-09")).toContain(" – ");
    expect(shortPeriodRange("2026-09", "2026-09")).toBe(shortPeriodLabel("2026-09"));
  });
});
