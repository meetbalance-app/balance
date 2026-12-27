/**
 * A CATEGORY UNDER A TICK IS NAMED AS IN THE TABLE (#1782).
 *
 * The budget preset's bar "The difference" draws one bar per category, and the tick under each
 * printed the stored name — `Groceries` on a Dutch sheet whose table and donut beside it read
 * `Boodschappen` — because `axisTickLabel` is handed the tick's value and passes a name through.
 * The row that value came from carries the category's id (`_with_category_id`), and
 * `categoryNames.<id>` is the one place that knows the reader's word for it (#912, #1683).
 *
 * Recharts is stubbed as in `report-print-time-axis.test.tsx` — jsdom gives a
 * `ResponsiveContainer` no size — and the stubbed axis prints its formatter's answer for each row
 * the chart was handed, which is the text a tick carries.
 */
import type { ReactNode } from "react";
import { waitFor } from "@testing-library/react";
import { beforeAll, describe, expect, it, vi } from "vitest";

import nl from "@/lib/i18n/messages/nl.json";
import type { ReportResolvedWidget, ReportTemplateWidget } from "@/lib/types";
import { renderWithI18n } from "@/test/render";

import { GeneratedWidgetVisualization } from "./report-print-document";

vi.mock("recharts", async (importOriginal) => {
  const React = await import("react");
  const actual = (await importOriginal()) as Record<string, unknown>;
  const Rows = React.createContext<Array<Record<string, unknown>>>([]);
  const passthrough = (name: string) => {
    const Comp = ({ children }: { children?: ReactNode }) =>
      React.createElement("div", { "data-chart": name }, children);
    Comp.displayName = name;
    return Comp;
  };
  const chart = (name: string) => {
    const Comp = ({
      children,
      data,
    }: {
      children?: ReactNode;
      data?: Array<Record<string, unknown>>;
    }) =>
      React.createElement(
        Rows.Provider,
        { value: data ?? [] },
        React.createElement("div", { "data-chart": name }, children),
      );
    Comp.displayName = name;
    return Comp;
  };
  const axis = (name: string) => {
    const Comp = ({
      dataKey,
      tickFormatter,
    }: {
      dataKey?: string;
      tickFormatter?: (value: unknown) => string;
    }) => {
      const rows = React.useContext(Rows);
      return React.createElement(
        "div",
        { "data-chart": name },
        rows.map((row, index) =>
          React.createElement(
            "span",
            { key: index, "data-tick": "" },
            tickFormatter ? tickFormatter(row[dataKey ?? ""]) : String(row[dataKey ?? ""] ?? ""),
          ),
        ),
      );
    };
    Comp.displayName = name;
    return Comp;
  };
  return {
    ...actual,
    ResponsiveContainer: passthrough("ResponsiveContainer"),
    BarChart: chart("BarChart"),
    LineChart: chart("LineChart"),
    AreaChart: chart("AreaChart"),
    RadarChart: chart("RadarChart"),
    XAxis: axis("XAxis"),
    PolarAngleAxis: axis("PolarAngleAxis"),
    YAxis: passthrough("YAxis"),
    PolarGrid: passthrough("PolarGrid"),
    Bar: passthrough("Bar"),
    Line: passthrough("Line"),
    Area: passthrough("Area"),
    Radar: passthrough("Radar"),
    Cell: passthrough("Cell"),
    LabelList: passthrough("LabelList"),
  };
});

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const PERIOD = { fromDate: "2026-08-01", toDate: "2026-08-31" };

function draw(
  type: ReportTemplateWidget["type"],
  datasource: { key: string; dimensions: string[]; metrics: string[] },
  dataset: Array<Record<string, unknown>>,
) {
  const widget: ReportTemplateWidget = {
    id: "b1",
    type,
    datasource: { ...datasource, filters: {} },
    style: { title: "The difference" },
  };
  const resolved: ReportResolvedWidget = {
    widget_id: widget.id,
    widget_type: widget.type,
    datasource_key: datasource.key,
    dataset,
    question: {
      datasource_key: datasource.key,
      dimensions: datasource.dimensions,
      metrics: datasource.metrics,
      filters: {},
      from_date: PERIOD.fromDate,
      to_date: PERIOD.toDate,
    },
  };
  const { container } = renderWithI18n(
    <GeneratedWidgetVisualization
      widget={widget}
      resolved={resolved}
      period={PERIOD}
      surface="paper"
    />,
  );
  return () =>
    Array.from(container.querySelectorAll("[data-tick]"), (tick) => tick.textContent ?? "");
}

const BUDGET = {
  key: "budget_vs_actual_envelope",
  dimensions: ["category"],
  metrics: ["variance"],
};
const BUDGET_ROWS = [
  { category: "Groceries", category_id: "cat_groceries", variance: 120 },
  { category: "Uncategorized", category_id: "cat_uncategorized", variance: -40 },
  { category: "Vioolles", category_id: "c_9f2a", variance: 15 },
];

describe("a category on a report axis", () => {
  it("prints the reader's word for a curated category under its bar", async () => {
    window.localStorage.setItem("balance.locale", "nl");
    const ticks = draw("bar", BUDGET, BUDGET_ROWS);
    await waitFor(() => expect(ticks()).toContain(nl.categoryNames.cat_groceries));
    expect(ticks()).toEqual([
      nl.categoryNames.cat_groceries,
      nl.categoryNames.cat_uncategorized,
      // The reader's own category has no key and stands as it came.
      "Vioolles",
    ]);
  });

  it("does the same on the radar's ring", async () => {
    window.localStorage.setItem("balance.locale", "nl");
    const ticks = draw("radar", BUDGET, BUDGET_ROWS);
    await waitFor(() => expect(ticks()).toContain(nl.categoryNames.cat_groceries));
  });

  it("leaves a month to the axis's own spelling — its short name, not the table's `aug 2026`", async () => {
    window.localStorage.setItem("balance.locale", "nl");
    const ticks = draw(
      "bar",
      { key: "income_vs_expense_trend", dimensions: ["month"], metrics: ["net"] },
      [
        { month: "2026-07", net: 10 },
        { month: "2026-08", net: 20 },
      ],
    );
    await waitFor(() => expect(ticks()).toHaveLength(2));
    expect(ticks().join(" ")).not.toMatch(/2026/);
  });
});
