/**
 * HER "WAARDEN BIJ DE STAVEN" STAND ON HER FLOOR.
 *
 * The value label on a bar is the one size on the sheet written as a JSX prop rather than as a
 * tick object, and the paper gate read past that form (readers' D1): the labels stood at 10 under
 * a green run, 7.5pt on paper against her 8pt floor (§27.2). The gate now reads the form; this
 * reads the prop the drawer actually hands recharts, against the gate's own floor, so the two
 * cannot drift apart on the number. Recharts is stubbed to passthroughs because jsdom gives a
 * `ResponsiveContainer` no size and the real chart draws nothing inside it — a prop is measured
 * here, not geometry.
 */
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateWidget } from "@/lib/types";

import { PAPER_FLOOR } from "../../../../scripts/check-paper-min-size.mjs";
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
  const LabelList = ({ fontSize }: { fontSize?: number }) =>
    React.createElement("div", { "data-chart": "LabelList", "data-font-size": fontSize });
  LabelList.displayName = "LabelList";
  return {
    ...actual,
    ResponsiveContainer: passthrough("ResponsiveContainer"),
    BarChart: passthrough("BarChart"),
    XAxis: passthrough("XAxis"),
    YAxis: passthrough("YAxis"),
    Bar: passthrough("Bar"),
    LabelList,
  };
});

const PERIOD = { fromDate: "2026-01-01", toDate: "2026-03-31" };

const WIDGET: ReportTemplateWidget = {
  id: "b1",
  type: "bar",
  datasource: {
    key: "cashflow_by_category",
    dimensions: ["month"],
    metrics: ["income", "expense"],
    filters: {},
  },
  style: { title: "Block", barValues: true },
};

/** An answer that ANSWERS: its question is the block's own, over the period, else it is stale. */
const RESOLVED: ReportResolvedWidget = {
  widget_id: WIDGET.id,
  widget_type: WIDGET.type,
  datasource_key: WIDGET.datasource!.key,
  dataset: [
    { month: "2026-01", income: 100, expense: 60 },
    { month: "2026-02", income: 120, expense: 70 },
  ],
  question: {
    datasource_key: WIDGET.datasource!.key,
    dimensions: WIDGET.datasource!.dimensions ?? [],
    metrics: WIDGET.datasource!.metrics ?? [],
    filters: {},
    from_date: PERIOD.fromDate,
    to_date: PERIOD.toDate,
  },
};

describe("the values beside the bars", () => {
  it("are set at or above the paper floor, one label per series", () => {
    const { container } = renderWithI18n(
      <GeneratedWidgetVisualization
        widget={WIDGET}
        resolved={RESOLVED}
        period={PERIOD}
        surface="paper"
      />,
    );
    const labels = Array.from(container.querySelectorAll('[data-chart="LabelList"]'));
    // An empty scan would be green for the wrong reason ("lege vervanging leest als gedaan").
    expect(labels, "one value label per drawn series").toHaveLength(2);
    for (const label of labels) {
      expect(Number(label.getAttribute("data-font-size"))).toBeGreaterThanOrEqual(PAPER_FLOOR);
    }
  });
});
