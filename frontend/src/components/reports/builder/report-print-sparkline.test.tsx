/**
 * Her sparkline on the PRINTED page — the half of §30 the guarded document had to learn.
 *
 * Two claims about the sheet that leaves the house: a sparkline widget is drawn by
 * `SparklineBlock` (its amount, its line, its two lines of words) and not by the generic chart
 * path; and its own window — which deviates from the report's by design — is NOT printed beside
 * the title, because the block prints that range itself under the line.
 */
import { beforeAll, describe, expect, it } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";

import { ReportPrintDocument } from "./report-print-document";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const CONFIG: ReportTemplateConfig = {
  layout: [{ widgetId: "s1", x: 0, y: 0, w: 3, h: 2 }],
  widgets: [
    {
      id: "s1",
      type: "sparkline",
      datasource: {
        key: "net_worth_history",
        dimensions: ["month"],
        metrics: ["net_worth"],
        filters: { lookback: 12 },
      },
      style: { title: "Saldoverloop" },
    },
  ],
};

function answered(dataset: Record<string, unknown>[]): ReportResolvedWidget[] {
  return [
    {
      widget_id: "s1",
      widget_type: "sparkline",
      datasource_key: "net_worth_history",
      dataset,
      question: {
        datasource_key: "net_worth_history",
        dimensions: ["month"],
        metrics: ["net_worth"],
        filters: { lookback: 12 },
        from_date: "2026-09-01",
        to_date: "2026-09-12",
        read_from_date: "2025-10-01",
        read_to_date: "2026-09-12",
        scope: null,
      },
    } as unknown as ReportResolvedWidget,
  ];
}

function paper(resolvedWidgets: ReportResolvedWidget[]) {
  return renderWithI18n(
    <ReportPrintDocument
      config={CONFIG}
      resolvedWidgets={resolvedWidgets}
      templateName="Vermogen"
      templateDescription=""
      fromDate="2026-09-01"
      toDate="2026-09-12"
      generatedAt="2026-09-12T12:00:00Z"
    />,
  );
}

describe("a sparkline on the printed page", () => {
  it("is drawn by her block, not by the generic chart", () => {
    const { container } = paper(
      answered([
        { month: "2025-10", net_worth: 380 },
        { month: "2026-04", net_worth: 1500 },
        { month: "2026-09", net_worth: 2140 },
      ]),
    );
    expect(container.querySelector("[data-sparkline='drawn']")).not.toBeNull();
    expect(container.querySelector("[data-sparkline-now]")?.textContent).toMatch(/2[.,]140[.,]00/);
    expect(container.querySelector("[data-sparkline-line]")).not.toBeNull();
  });

  it("does not print its window beside the title — the block carries it under the line", () => {
    const { container } = paper(
      answered([
        { month: "2025-10", net_worth: 380 },
        { month: "2026-09", net_worth: 2140 },
      ]),
    );
    expect(container.querySelector("[data-block-span]")).toBeNull();
    expect(container.querySelector("[data-sparkline-range]")?.textContent).toContain("’25");
  });

  it("keeps the window it looked at when the period held nothing", () => {
    const { container } = paper(answered([]));
    expect(container.querySelector("[data-sparkline='empty']")).not.toBeNull();
    expect(container.querySelector("[data-sparkline-range]")?.textContent).toContain(" – ");
  });
});
