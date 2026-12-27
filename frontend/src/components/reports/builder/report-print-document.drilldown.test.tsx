/**
 * A figure offers a click only where the server will answer one.
 *
 * THE DEFECT. Which figures are drillable was decided twice and the two decisions disagreed: the
 * backend gates its endpoint on the DATASOURCE, the renderer offered the click per WIDGET TYPE.
 * So the shipped "Investment positions" preset — a `table` on `investment_value_history` — drew a
 * pointer cursor over every row and answered a click with a 422 the reader sees as a red box.
 *
 * The dataset now says so itself. This asserts the renderer obeys that stamp instead of its own
 * branch table, in both directions: the negative alone would also pass on a row that never
 * rendered, which is the shape of assertion this repo has been caught by before.
 */
import { beforeAll, describe, expect, it, vi } from "vitest";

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

/** Exactly the combination `template-presets.ts` ships as "Investment positions". */
const CONFIG: ReportTemplateConfig = {
  layout: [{ widgetId: "w1", x: 0, y: 0, w: 6, h: 4 }],
  widgets: [
    {
      id: "w1",
      type: "table",
      datasource: {
        key: "investment_value_history",
        dimensions: ["investment"],
        metrics: ["value"],
        filters: {},
      },
      style: { title: "Investment positions" },
    },
  ],
};

function resolved(drilldownSupported: boolean): ReportResolvedWidget[] {
  return [
    {
      widget_id: "w1",
      widget_type: "table",
      datasource_key: "investment_value_history",
      dataset: [{ investment: "Wereldindex", value: 12500 }],
      drilldown_supported: drilldownSupported,
    },
  ];
}

function renderDoc(widgets: ReportResolvedWidget[], onDrilldown: () => void) {
  return renderWithI18n(
    <ReportPrintDocument
      config={CONFIG}
      resolvedWidgets={widgets}
      templateName="Net worth"
      templateDescription="Where it stands"
      fromDate="2026-01-01"
      toDate="2026-01-31"
      generatedAt="2026-02-15T10:00:00"
      onDrilldown={onDrilldown}
    />,
  );
}

function theRow(container: HTMLElement): HTMLElement {
  const row = container.querySelector<HTMLElement>(".report-print-widget tbody tr");
  // ASSERT WE ARRIVED. "the handler was not called" is also true of a row that never drew.
  if (!row) throw new Error("no table row rendered — nothing was clicked");
  return row;
}

describe("the renderer offers a click only where the dataset says it can be answered", () => {
  it("offers none on a datasource the endpoint refuses", () => {
    const onDrilldown = vi.fn();
    const { container, unmount } = renderDoc(resolved(false), onDrilldown);
    theRow(container).click();
    expect(
      onDrilldown,
      "a click the server answers with a 422 must not be offered",
    ).not.toHaveBeenCalled();
    expect(theRow(container).className).not.toContain("cursor-pointer");
    unmount();
  });

  it("offers one where it can", () => {
    const onDrilldown = vi.fn();
    const { container, unmount } = renderDoc(resolved(true), onDrilldown);
    theRow(container).click();
    expect(onDrilldown).toHaveBeenCalledTimes(1);
    unmount();
  });
});
