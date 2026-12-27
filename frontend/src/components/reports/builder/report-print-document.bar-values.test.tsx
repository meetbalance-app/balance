import { describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import { renderWithI18n } from "@/test/render";
import { NOT_MEASURED } from "@/lib/utils";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";
import { ReportPrintDocument } from "./report-print-document";

/* THE FORMATTER THE BAR LABEL IS HANDED, MEASURED DIRECTLY (rule 26, #788).

   jsdom lays nothing out, so `ResponsiveContainer` measures 0x0 and recharts draws no bar and
   no label: the value label formatter is unreachable through a real render. And a real recharts
   never draws a rectangle for a bar it could not measure (`computeBarRectangles` drops a
   zero-height rect), so a screen test would be green before the fix as well as after. What CAN
   be measured is the contract the print document hands `LabelList`: a value that is not a number
   answers the em-dash, never a formatted zero. So the bar pieces are pass-throughs here and
   `LabelList` records the formatter it was given. */
const { formatters } = vi.hoisted(() => ({
  formatters: [] as Array<(value: unknown) => unknown>,
}));

vi.mock("recharts", async (importOriginal) => {
  const actual = await importOriginal<typeof import("recharts")>();
  const React = await import("react");
  const passthrough = (name: string) => {
    const Comp = ({ children }: { children?: ReactNode }) =>
      React.createElement("div", { "data-chart": name }, children);
    Comp.displayName = name;
    return Comp;
  };
  const LabelList = ({ formatter }: { formatter?: (value: unknown) => unknown }) => {
    if (formatter) formatters.push(formatter);
    return null;
  };
  return {
    ...actual,
    ResponsiveContainer: passthrough("ResponsiveContainer"),
    BarChart: passthrough("BarChart"),
    Bar: passthrough("Bar"),
    XAxis: passthrough("XAxis"),
    YAxis: passthrough("YAxis"),
    LabelList,
  };
});

const CONFIG: ReportTemplateConfig = {
  layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 4 }],
  widgets: [
    {
      id: "w1",
      type: "bar",
      datasource: {
        key: "cashflow_by_category",
        dimensions: ["category"],
        metrics: ["amount"],
        filters: {},
      },
      style: { title: "Amount by category", barValues: true },
    },
  ],
};

/* One measured row and one hole: the column stays a metric because one row holds a number. */
const RESOLVED: ReportResolvedWidget[] = [
  {
    widget_id: "w1",
    widget_type: "bar",
    datasource_key: "cashflow_by_category",
    dataset: [
      { category: "Groceries", amount: 780 },
      { category: "Transport", amount: null },
    ],
  },
];

function labelFormatter() {
  formatters.length = 0;
  renderWithI18n(
    <ReportPrintDocument
      config={CONFIG}
      resolvedWidgets={RESOLVED}
      templateName="Board pack"
      templateDescription=""
      fromDate="2026-01-01"
      toDate="2026-01-31"
      generatedAt="2026-02-15T10:00:00"
    />,
  );
  const formatter = formatters.at(-1);
  if (!formatter) {
    throw new Error("the bar drew no value labels: `barValues` did not reach LabelList");
  }
  return formatter;
}

describe("bar value labels (rule 26, #788)", () => {
  it("formats a measured value through the column's formatter", () => {
    expect(labelFormatter()(780)).toContain("780.00");
  });

  it("draws the em-dash, never a zero, for a value that was not measured", () => {
    const formatter = labelFormatter();
    for (const absent of [null, undefined, Number.NaN, "n/a"]) {
      expect(formatter(absent)).toBe(NOT_MEASURED);
    }
  });
});
