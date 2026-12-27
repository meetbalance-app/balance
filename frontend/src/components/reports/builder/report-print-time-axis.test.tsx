/**
 * HER RULE 70 ON THE SHEET (#1269, her answer of 21 September 2026): "Is de x-as een datum, dan is
 * de vorm een lijn." A bar block whose axis is a loose date draws as a line on a TIME axis, with
 * the line broken over a hole; grouped by month it is a bar again, on the category axis it always
 * had. Recharts is stubbed to passthroughs — jsdom gives a `ResponsiveContainer` no size and the
 * real chart draws nothing inside it — so the chart chosen and the props the axis is handed are
 * what is measured here, not geometry (the same shape as `report-print-bar-values.test.tsx`).
 */
import type { ReactNode } from "react";
import { beforeAll, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateWidget } from "@/lib/types";

import { GeneratedWidgetVisualization } from "./report-print-document";

vi.mock("recharts", async (importOriginal) => {
  const React = await import("react");
  const actual = (await importOriginal()) as Record<string, unknown>;
  const passthrough = (name: string) => {
    const Comp = ({ children }: { children?: ReactNode }) =>
      React.createElement("div", { "data-chart": name }, children);
    Comp.displayName = name;
    return Comp;
  };
  /* The chart writes how many rows it was handed: a break over a hole is one row more than the
     planner sent. */
  const chart = (name: string) => {
    const Comp = ({ children, data }: { children?: ReactNode; data?: unknown[] }) =>
      React.createElement("div", { "data-chart": name, "data-rows": data?.length ?? 0 }, children);
    Comp.displayName = name;
    return Comp;
  };
  const XAxis = ({ dataKey, scale, type }: { dataKey?: string; scale?: string; type?: string }) =>
    React.createElement("div", {
      "data-chart": "XAxis",
      "data-key": dataKey ?? "",
      "data-scale": scale ?? "",
      "data-type": type ?? "",
    });
  XAxis.displayName = "XAxis";
  return {
    ...actual,
    ResponsiveContainer: passthrough("ResponsiveContainer"),
    BarChart: chart("BarChart"),
    LineChart: chart("LineChart"),
    AreaChart: chart("AreaChart"),
    XAxis,
    YAxis: passthrough("YAxis"),
    Bar: passthrough("Bar"),
    Line: passthrough("Line"),
    Area: passthrough("Area"),
  };
});

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

/* THE CONTRACT WHILE THE RENDERER WAS OUT. `report-print-document.tsx` is on the frontend money
   list and its hunks reached the maintainer as an apply script; until it ran, the three cases that
   need the new axis were strict expected failures under `it.fails`. It has run, and the alias is
   `it`: all four cases, the bucket axis as it always was among them, are ordinary tests now. */
const untilApplyscript1269 = it;

const PERIOD = { fromDate: "2026-09-01", toDate: "2026-09-30" };

function widgetOn(type: ReportTemplateWidget["type"], dimension: string): ReportTemplateWidget {
  return {
    id: "b1",
    type,
    datasource: {
      key: "income_vs_expense_trend",
      dimensions: [dimension],
      metrics: ["income", "expense"],
      filters: {},
    },
    style: { title: "Block" },
  };
}

/* Three consecutive days and then a seventeen-day hole: the series' own cadence is one day, so
   the hole is a hole and `withMeasuredGaps` puts exactly one break in it. */
const DAYS = ["2026-09-01", "2026-09-02", "2026-09-03", "2026-09-20"];

function answered(widget: ReportTemplateWidget, dimension: string): ReportResolvedWidget {
  const keys = dimension === "date" ? DAYS : ["2026-06", "2026-07", "2026-08", "2026-09"];
  return {
    widget_id: widget.id,
    widget_type: widget.type,
    datasource_key: widget.datasource!.key,
    dataset: keys.map((key, index) => ({
      [dimension]: key,
      income: 100 + index,
      expense: 60 + index,
    })),
    question: {
      datasource_key: widget.datasource!.key,
      dimensions: widget.datasource!.dimensions ?? [],
      metrics: widget.datasource!.metrics ?? [],
      filters: {},
      from_date: PERIOD.fromDate,
      to_date: PERIOD.toDate,
    },
  };
}

function draw(type: ReportTemplateWidget["type"], dimension: string) {
  const widget = widgetOn(type, dimension);
  const { container } = renderWithI18n(
    <GeneratedWidgetVisualization
      widget={widget}
      resolved={answered(widget, dimension)}
      period={PERIOD}
      surface="paper"
    />,
  );
  return container;
}

describe("a date on a report axis", () => {
  untilApplyscript1269(
    "draws a bar block as a line on a time axis when its axis is a loose date",
    () => {
      const container = draw("bar", "date");
      expect(container.querySelector('[data-chart="BarChart"]')).toBeNull();
      const line = container.querySelector('[data-chart="LineChart"]');
      expect(line, "the line the bar gave way to").not.toBeNull();
      // One series per metric — nothing was lost in the move.
      expect(container.querySelectorAll('[data-chart="Line"]')).toHaveLength(2);
      const axis = container.querySelector('[data-chart="XAxis"]');
      expect(axis?.getAttribute("data-key")).toBe("ts");
      expect(axis?.getAttribute("data-scale")).toBe("time");
      expect(axis?.getAttribute("data-type")).toBe("number");
    },
  );

  untilApplyscript1269("breaks the line over a hole instead of drawing across it", () => {
    const container = draw("line", "date");
    const line = container.querySelector('[data-chart="LineChart"]');
    // Four measured days and one break inside the seventeen-day hole.
    expect(Number(line?.getAttribute("data-rows"))).toBe(DAYS.length + 1);
  });

  untilApplyscript1269("draws a stacked bar as a line too", () => {
    const container = draw("stacked_bar", "date");
    expect(container.querySelector('[data-chart="BarChart"]')).toBeNull();
    expect(container.querySelector('[data-chart="LineChart"]')).not.toBeNull();
  });

  it("gives the bar back the moment the reader groups by month, on the category axis", () => {
    const container = draw("bar", "month");
    expect(container.querySelector('[data-chart="LineChart"]')).toBeNull();
    const bar = container.querySelector('[data-chart="BarChart"]');
    expect(bar).not.toBeNull();
    // A bucket axis is handed the planner's rows, no more.
    expect(Number(bar?.getAttribute("data-rows"))).toBe(4);
    const axis = container.querySelector('[data-chart="XAxis"]');
    expect(axis?.getAttribute("data-key")).toBe("month");
    expect(axis?.getAttribute("data-scale")).toBe("");
  });
});
