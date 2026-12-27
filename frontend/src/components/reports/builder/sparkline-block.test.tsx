/**
 * Her sparkline on the sheet (§30 and `Balance - sparkline.dc.html`, 12 September 2026).
 *
 * WHAT IS ASSERTED IS HER DRAWING, read as a list: the amount of now, the line with no fill and a
 * non-scaling stroke, one dot, the zero hairline only when the series crosses zero, and two lines
 * of words under the line. And the empty state keeps the range in time and drops the amount.
 */
import { describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";

import { SparklineBlock } from "./sparkline-block";

const balance = [
  { month: "2025-10", net_worth: 380 },
  { month: "2026-03", net_worth: 1200 },
  { month: "2026-09", net_worth: 2140 },
];

const netPerMonth = [
  { month: "2026-07", net: -410 },
  { month: "2026-08", net: 640 },
  { month: "2026-09", net: -96.2 },
];

describe("SparklineBlock, drawn", () => {
  it("prints the amount of now, one line, one dot and two lines of words", () => {
    const { container } = renderWithI18n(
      <SparklineBlock rows={balance} dimensionKey="month" metricKey="net_worth" />,
    );
    expect(container.querySelector("[data-sparkline]")?.getAttribute("data-sparkline")).toBe(
      "drawn",
    );
    expect(container.querySelector("[data-sparkline-now]")?.textContent).toMatch(/2[.,]140[.,]00/);

    const line = container.querySelector("[data-sparkline-line]");
    expect(line?.getAttribute("fill")).toBe("none");
    expect(line?.getAttribute("vector-effect")).toBe("non-scaling-stroke");
    expect(line?.getAttribute("stroke-width")).toBe("1.6");
    expect(line?.getAttribute("points")?.split(" ")).toHaveLength(3);

    expect(container.querySelectorAll("[data-sparkline-dot]")).toHaveLength(1);
    expect(container.querySelector("[data-sparkline-zero]")).toBeNull();

    const range = container.querySelector("[data-sparkline-range]");
    expect(range?.textContent).toContain("’25");
    expect(range?.textContent).toContain("’26");
    expect(range?.textContent).toMatch(/380[.,]00/);
    expect(range?.textContent).toMatch(/2[.,]140[.,]00/);
  });

  it("draws the zero hairline only when the series goes through zero", () => {
    const { container } = renderWithI18n(
      <SparklineBlock rows={netPerMonth} dimensionKey="month" metricKey="net" />,
    );
    const zero = container.querySelector("[data-sparkline-zero]");
    expect(zero).not.toBeNull();
    expect(zero?.getAttribute("vector-effect")).toBe("non-scaling-stroke");
    expect(container.querySelector("[data-sparkline-now]")?.textContent).toContain("−");
  });

  it("carries its amounts in tabular figures", () => {
    const { container } = renderWithI18n(
      <SparklineBlock rows={balance} dimensionKey="month" metricKey="net_worth" />,
    );
    for (const selector of ["[data-sparkline-now]", "[data-sparkline-range]"]) {
      expect(container.querySelector(selector)?.className).toContain("tabular-nums");
    }
  });
});

describe("SparklineBlock, empty", () => {
  it("keeps the range in time and drops the amount and the line", () => {
    const { container } = renderWithI18n(
      <SparklineBlock
        rows={[]}
        dimensionKey="month"
        metricKey="net_worth"
        emptyReason="no_rows"
        window={{ fromDate: "2025-10-01", toDate: "2026-09-12" }}
      />,
    );
    expect(container.querySelector("[data-sparkline]")?.getAttribute("data-sparkline")).toBe(
      "empty",
    );
    expect(container.querySelector("[data-sparkline-now]")).toBeNull();
    expect(container.querySelector("[data-sparkline-line]")).toBeNull();
    expect(container.querySelector("[data-sparkline-dot]")).toBeNull();
    expect(container.querySelector("[data-sparkline-range]")?.textContent).toContain(" – ");
  });

  it("says why, in the planner's word, not the period's", () => {
    const { container } = renderWithI18n(
      <SparklineBlock
        rows={[]}
        dimensionKey="month"
        metricKey="net_worth"
        emptyReason="source_unavailable"
      />,
    );
    expect(container.textContent).toMatch(/not connected|niet gekoppeld/i);
    expect(container.querySelector("[data-sparkline-range]")).toBeNull();
  });
});
