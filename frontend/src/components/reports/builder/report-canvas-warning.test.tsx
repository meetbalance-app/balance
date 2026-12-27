/**
 * A refused block says why, in the chart's place, and only that block does (#788 rule 6).
 *
 * The backend half is `test_report_tier3_wire.py::test_a_datasource_with_no_scope_refuses_one_block_and_not_the_report`:
 * a datasource with no scope assignment comes back as an empty dataset plus one warning ending in
 * `(widget_id=…)`, and the report beside it keeps its figures. This is the canvas half. The warning
 * reaches the canvas through `warningsByWidget` and takes the chart's place (`data-canvas-warning`,
 * her ruling of 28 August) — and it has to come BEFORE the dataset is read, because a stale dataset
 * with rows in it is the dangerous case: the block would draw an old answer under a new refusal.
 *
 * The warning below is the planner's own sentence, copied from `report_planner.py`.
 */
import { beforeAll, describe, expect, it, vi } from "vitest";

import { renderWithI18n } from "@/test/render";
import type { ReportResolvedWidget, ReportTemplateConfig } from "@/lib/types";

import { LayoutGridCanvas } from "./layout-grid-canvas";
import { warningsByWidget } from "./widget-warnings";

beforeAll(() => {
  globalThis.ResizeObserver = class {
    observe() {}
    unobserve() {}
    disconnect() {}
  } as unknown as typeof ResizeObserver;
});

const PERIOD = { fromDate: "2026-01-01", toDate: "2026-01-31" };

const CONFIG: ReportTemplateConfig = {
  layout: [
    { widgetId: "w1", x: 0, y: 0, w: 6, h: 5 },
    { widgetId: "w2", x: 6, y: 0, w: 6, h: 5 },
  ],
  widgets: [
    {
      id: "w1",
      type: "table",
      datasource: {
        key: "transactions_by_category",
        dimensions: ["category"],
        metrics: ["amount"],
      },
      style: { title: "Where it went" },
    },
    {
      id: "w2",
      type: "table",
      datasource: {
        key: "transactions_by_category",
        dimensions: ["category"],
        metrics: ["amount"],
      },
      style: { title: "Refused" },
    },
  ],
} as unknown as ReportTemplateConfig;

const NO_SCOPE =
  "Datasource 'transactions_by_category' has no scope assignment; returning empty dataset for now. (widget_id=w2)";

function answerFor(widgetId: string, rows: number): ReportResolvedWidget {
  return {
    widget_id: widgetId,
    widget_type: "table",
    datasource_key: "transactions_by_category",
    total_rows: rows,
    question: {
      datasource_key: "transactions_by_category",
      dimensions: ["category"],
      metrics: ["amount"],
      filters: {},
      from_date: PERIOD.fromDate,
      to_date: PERIOD.toDate,
    },
    dataset: Array.from({ length: rows }, (_, i) => ({
      category: `Category ${i + 1}`,
      amount: 100 + i,
    })),
  } as unknown as ReportResolvedWidget;
}

function canvas(resolved: ReportResolvedWidget[], warnings: string[]) {
  return renderWithI18n(
    <LayoutGridCanvas
      config={CONFIG}
      resolvedWidgets={resolved}
      period={PERIOD}
      selectedWidgetId={null}
      onSelect={vi.fn()}
      onReorder={vi.fn()}
      onDelete={vi.fn()}
      warningsByWidgetId={warningsByWidget(warnings)}
    />,
  );
}

describe("a block the planner refused", () => {
  it("draws the reason in the chart's place, on that block only", () => {
    const { unmount } = canvas([answerFor("w1", 3), answerFor("w2", 0)], [NO_SCOPE]);
    const refused = document.querySelector('[data-canvas-warning="w2"]');
    expect(refused, "the refused block drew no reason").not.toBeNull();
    expect(refused?.textContent).toContain("no scope assignment");
    expect(refused?.textContent).not.toContain("widget_id");
    expect(document.querySelector('[data-canvas-warning="w1"]')).toBeNull();
    // The neighbour keeps its answer: one refusal is not the report's.
    expect(document.querySelector('[data-widget-id="w1"]')?.textContent).toContain("Category 1");
    unmount();
  });

  it("puts the reason before a stale dataset, so an old answer is never drawn under it", () => {
    const { unmount } = canvas([answerFor("w1", 3), answerFor("w2", 3)], [NO_SCOPE]);
    const refused = document.querySelector('[data-widget-id="w2"]');
    expect(refused, "the canvas must expose which block is which").not.toBeNull();
    expect(refused?.querySelector("[data-canvas-warning]")).not.toBeNull();
    expect(refused?.textContent).not.toContain("Category 1");
    unmount();
  });
});
